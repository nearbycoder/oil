"""Finite Oil workloads and their concrete output traces, independent of the checker."""
from dataclasses import dataclass
from itertools import product


# B starts a fresh instance of ticket. R records the read, either in a
# helper taking ticket or immediately adjacent to a direct reference.
HELPERS = """\
enum Route{Sale(bool),Void(bool),Retry(bool)}
record Order(id:u64,total:u64);
enum Failure{Denied(u64),Missing(u64)}
fn load(live:bool)->result<Order,Failure>{if live{ok(Order(7,83))}else{err(Failure.Missing(7))}}
fn total(item:result<Order,Failure>)->result<u64,Failure>{let order=try item;ok(order.total)}
fn submit<T>(item:result<T,Failure>)->result<T,Failure>{let x=try item;ok(x)}
fn permit(paid:bool)->result<bool,Failure>{if paid{ok(true)}else{err(Failure.Denied(13))}}
fn code(f:Failure)->u64{match f{Failure.Denied(n){n}Failure.Missing(id){id}}}
fn saw<T,E>(v:result<T,E>)->bool needs{stdout}{write("R");match v{ok(x){true}err(e){false}}}
fn touch<T,E>(v:result<T,E>)->unit needs{stdout}{let seen=saw(v);}
fn forward<T,E>(v:result<T,E>)->result<T,E> needs{stdout}{write("R");v}
fn relay<T,E>(v:result<T,E>)->result<T,E>{v}
fn amount<A,E>(v:result<A,E>,n:u64)->result<u64,E>{let x=try v;ok(n)}
fn charge<E>(paid:bool,reason:E)->result<u64,E>{if paid{ok(2)}else{err(reason)}}
fn start(b:bool)->result<bool,u64>{if b{ok(true)}else{err(41)}}
fn issue(b:bool)->result<bytes,bool>{if b{ok("pass")}else{err(false)}}
fn invert(b:bool)->bool{!b}
fn quote(n:u64,live:bool)->result<u64,bytes>{if live{ok(n)}else{err("seed")}}
fn advance(i:u64)->result<bool,bytes>{if i==0{ok(true)}else{err("later")}}
fn pair<A,B,E>(a:result<A,E>,b:result<B,E>)->result<u64,E>{match a{ok(x){}err(e){}};let y=try b;ok(3)}
fn requirePass<T,E>(v:result<T,E>)->unit needs{native}{match v{ok(x){}err(e){process_exit(23)}}}
fn stop()->unit needs{native}{process_exit(23)}
fn maybeStop(cancel:bool)->unit needs{native}{if cancel{stop()}}
fn faultCode()->u64 needs{native}{fault_status("stop",5,23)}
fn stopService(n:u64,b:bool)->result needs{native}{stop();ok(n)}
fn choose(n:u64,b:bool)->result{if b{ok(n)}else{err(n)}}
fn show(v:result)->unit needs{stdout}{match v{ok(n){write("=");print(n)}err(e){write("!");print(e)}}}
"""

BITS = (False, True)
BIND = 'write("B");'


@dataclass(frozen=True)
class Case:
    # A single marked declaration can fail, possibly on a later visit.
    source: str
    samples: tuple  # (Oil argument list, expected trace) for each invocation
    status: int = 0
    stderr: str = ""


def case(params, body, samples, variables="", returns="result", **kwargs):
    source = f"fn probe{variables}({params})->{returns} needs{{stdout,native}}{{{body}}}"
    assert source.count("@ticket") == 1 and source.count(BIND) == 1
    return Case(source, tuple(samples), **kwargs)


def boolean(b):
    return "true" if b else "false"


def actions(bits):
    return tuple("touch(ticket);" if read else "" for read in bits)


def chains():
    # Retype the success through a generic call. A callee's err reaches
    # the caller's try, which may skip both later work and a new binding.
    for source, positions, variables in [
        ("parameter", (0,), "<T,E>"), ("copy", (0,), "<T,E>"),
        ("run", (0, 1, 2), "<E>"), ("nested", (0, 1, 2), ""),
    ]:
        param = {"parameter": "@ticket:result<T,bool>", "copy": "input:result<T,bool>"}.get(
            source, "live:bool")
        error = "E" if variables else "u64"
        params = f"{param},gate:result<bool,{error}>,paid:bool,reason:{error}"
        binding = {"parameter": "", "copy": "let @ticket=relay(input);",
                   "run": "let @ticket=run(defer(quote,9),live);",
                   "nested": "let @ticket=amount(relay(issue(live)),9);"}[source] + BIND
        for pos in positions:
            for bits in product(BITS, repeat=3 - pos):
                slots = [""] * pos + list(actions(bits))
                slots[pos] = binding + slots[pos]
                a, b, c = slots
                body = (a + "let x=try amount(relay(gate),10);" + b +
                        "let y=try relay(charge(paid,reason));" + c + "ok(wrap_add(x,y))")
                samples = []
                for live, gate, paid in product(BITS, repeat=3):
                    first = f"issue({boolean(live)})" if source in ("parameter", "copy") else boolean(live)
                    args = f"{first},start({boolean(gate)}),{boolean(paid)},67"
                    last, result = (0, "!41") if not gate else (1, "!67") if not paid else (2, "=12")
                    trace = "B" + "R" * sum(bits[:last - pos + 1]) if last >= pos else ""
                    samples.append((args, trace + result))
                yield case(params, body, samples, variables, f"result<u64,{error}>")


def handoffs():
    # Keep the concrete enum on the hidden side of a generic call. An
    # earlier denial bypasses the selected read and the Missing error.
    give = [
        "let v:result<u64,Failure>=ok(90);v",
        'write("R");ticket',
        'let copy=ticket;write("R");copy',
        'write("R");let n=try ticket;let v:result<u64,Failure>=ok(n);v',
    ]
    for left, right, success, failure in product(range(len(give)), range(len(give)), BITS, BITS):
        yes, no = ('write("R");match ticket{ok(x){}err(y){}};' if read else ""
                   for read in (success, failure))
        body = ("let @ticket=submit(total(item));" + BIND +
                f"match (if fast{{let allowed=try permit(paid);{give[left]}}}else{{{give[right]}}})"
                f"{{ok(amount){{{yes}ok(amount)}}err(reason){{{no}err(code(reason))}}}}")
        samples = []
        for live, fast, paid in product(BITS, repeat=3):
            args = f"load({boolean(live)}),{boolean(fast)},{boolean(paid)}"
            if fast and not paid:
                read, result = False, "!13"
            else:
                read = (left if fast else right) != 0
                result = ("=83" if live else "!7") if read else "=90"
            other = success if result.startswith("=") else failure
            samples.append((args, "B" + "R" * (read + other) + result))
        yield case("item:result<Order,Failure>,fast:bool,paid:bool", body, samples)


def guards():
    # A failed guard resumes only its own variant. A failed try returns
    # from the selected arm to the *outer* match, even via the wildcard.
    for op, bits in product(("&&", "||"), product(BITS, repeat=6)):
        a, b, c, d, ok, err = actions(bits)
        body = ('let @ticket=relay(issue(live));' + BIND +
                'match (match route{'
                f'Route.Sale(x) if x{op}saw(ticket){{write("a");{a}ok(1)}}'
                f'Route.Void(y) if y{{write("b");{b}err(2)}}'
                f'Route.Sale(z) if retry{{write("c");{c}let v=try start(open);ok(3)}}'
                f'_{{write("d");{d}let w=try start(open);ok(4)}}'
                f'}}){{ok(n){{{ok}ok(n)}}err(e){{{err}err(e)}}}}')
        samples = []
        for tag, payload, live, retry, opened in product(("Sale", "Void", "Retry"), BITS, BITS, BITS, BITS):
            args = f"Route.{tag}({boolean(payload)}),{boolean(live)},{boolean(retry)},{boolean(opened)}"
            inspected = tag == "Sale" and (payload if op == "&&" else not payload)
            first = (payload and live) if op == "&&" else (payload or live)
            if tag == "Sale" and first:
                arm, result = 0, "=1"
            elif tag == "Void" and payload:
                arm, result = 1, "!2"
            else:
                arm = 2 if tag == "Sale" and retry else 3
                result = f"={arm + 1}" if opened else "!41"
            trace = "B" + "R" * inspected + "abcd"[arm] + "R" * bits[arm]
            samples.append((args, trace + "R" * bits[4 if result[0] == "=" else 5] + result))
        yield case("route:Route,live:bool,retry:bool,open:bool", body, samples)


def payloads():
    # A disagreement loses the payload but retains the tag. The wildcard
    # must stay unreachable even when both Sale arms are possible.
    param = "@ticket:result<bytes,bool>"
    for left, right, yes, no in product(BITS, repeat=4):
        a, b = actions((yes, no))
        body = (BIND + f"let route=if pick{{Route.Sale({boolean(left)})}}else{{Route.Sale({boolean(right)})}};"
                f"let copy=route;match copy{{Route.Sale(x) if x{{{a}}} Route.Sale(y){{{b}}} _{{}}}};ok(1)")
        samples = [(f"issue(true),{boolean(pick)}", "B" + "R" * (yes if value else no) + "=1")
                   for pick, value in [(True, left), (False, right)]]
        yield case(param + ",pick:bool", body, samples)

    # Reusing a match slot must clear the previous true payload.
    yield case(param + ",b:bool", BIND + "match Route.Sale(true){Route.Sale(x){} _{}};"
               "match Route.Sale(b){Route.Sale(y) if y{touch(ticket)} _{}};ok(1)",
               [("issue(true),true", "BR=1"), ("issue(true),false", "B=1")])

    # A callback's result is opaque. Its argument can read ticket, unless
    # short circuiting skips the call altogether.
    for flag, trace in [("f(true)", "B=1"), ("!f(false)", "B=1"), ("f(saw(ticket))", "BR=1"),
                        ("false&&f(saw(ticket))", "B=1")]:
        body = BIND + f"match Route.Sale({flag}){{Route.Sale(x) if x{{touch(ticket)}} _{{}}}};ok(1)"
        yield case(param + ",f:fn(bool)->bool", body, [("issue(true),invert", trace)])


def folds():
    # The second visit is the first one where advance fails. A read only
    # after try discharges the first instance, but misses the second.
    for limit, bits in product(("0", "2", "n"), product(BITS, repeat=4)):
        a, b, c, d = actions(bits)
        body = (f'let done=fold i in range({limit}) with @ticket=quote(7,live){{' + BIND +
                f'{a}for j in range(2){{if skip{{write("s");{b}continue}};write("t");{c}break}};'
                f'let fresh=try advance(i);{d}ok(8)}};'
                'match done{ok(v){ok(v)}err(e){err(len(e))}}')
        samples = []
        for n, live, skip in product(range(3) if limit == "n" else (int(limit),), BITS, BITS):
            args = f"{boolean(live)},{boolean(skip)}" + (f",{n}" if limit == "n" else "")
            trace = ""
            result = "=7" if live else "!4"
            for i in range(n):
                trace += "B" + "R" * bits[0]
                trace += ("s" + "R" * bits[1]) * 2 if skip else "t" + "R" * bits[2]
                if i == 0:
                    trace += "R" * bits[3]
                    result = "=8"
                else:
                    result = "!5"
            samples.append((args, trace + result))
        params = "live:bool,skip:bool" + (",n:u64[0..=2]" if limit == "n" else "")
        yield case(params, body, samples)


def loops():
    # A jump from the guard skips the wildcard and the rest of this visit.
    # Each while condition re-reads the counter after continue.
    headers = ["for i in range(2){",
               "let init=put_cell(0,0);while cell(0)<2{let i=cell(0);let next=put_cell(0,wrap_add(i,1));"]
    for header, jump, bits in product(headers, ("continue", "break"), product(BITS, repeat=4)):
        a, b, c, d = actions(bits)
        body = (header + 'let @ticket=issue(live);' + BIND +
                'match route{'
                f'Route.Sale(x) if if x{{write("j");{a}{jump};false}}else{{i==1}}'
                f'{{write("b");{b}break}}'
                f'_{{write("w");{c}}}}};{d}}};ok(9)')
        samples = []
        for tag, payload, live in product(("Sale", "Void", "Retry"), BITS, BITS):
            args = f"Route.{tag}({boolean(payload)}),{boolean(live)}"
            trace = ""
            for i in range(2):
                trace += "B"
                if tag == "Sale" and payload:
                    trace += "j" + "R" * bits[0]
                    if jump == "break":
                        break
                elif tag == "Sale" and i == 1:
                    trace += "b" + "R" * bits[1]
                    break
                else:
                    trace += "w" + "R" * (bits[2] + bits[3])
            samples.append((args, trace + "=9"))
        yield case("route:Route,live:bool", body, samples)


def reachability():
    # Toggle only the path to the action. A dead read cannot discharge
    # a live ticket, and a dead binding cannot create an obligation.
    for active, bind_inside in product(BITS, repeat=2):
        flag = boolean(active)
        count = int(active)
        create = "let @ticket=relay(issue(live));" + BIND
        action = create if bind_inside else "touch(ticket);"
        prefix = "" if bind_inside else create
        result = ("B" if active else "") if bind_inside else "B" + "R" * active
        gate = "ok(true)" if active else "err(43)"
        for fragment in [
            f"if {flag}&&if true{{{action}true}}else{{false}}{{}};",
            f"for i in range({count}){{{action}}};",
            f"while {flag}{{{action}break}};",
            f"let x=fold i in range({count}) with acc=ok(7){{{action}acc}};match x{{ok(v){{}}err(e){{}}}};",
            f"let r=Route.Sale(true);match r{{Route.Sale(x) if !{flag}{{}} _{{{action}}}}};",
            f"for i in range(1){{if !{flag}{{continue}};{action}}};",
            f"while true{{if !{flag}{{break}};{action}break}};",
            f"let check:result<bool,u64>={gate};let value=try check;{action}",
        ]:
            tail = "!43" if "try check" in fragment and not active else "=7"
            yield case("live:bool", prefix + fragment + "ok(7)", [(boolean(b), result + tail) for b in BITS])


def exits():
    # Left-to-right argument evaluation can read a result even when the
    # callee is never entered. A binding after the exit never comes alive.
    stops = ('process_exit(23)', 'let n=fault_status("stop",5,23)', 'stop()', 'let n=faultCode()')
    for stop, before, binding in product(stops, BITS, ("parameter", "return")):
        arg = f'if true{{write("x");{stop};start(false)}}else{{start(true)}}'
        value = "forward(ticket)" if binding == "parameter" else "start(true)"
        args = f"{value},{arg}" if before else f"{arg},{value}"
        if binding == "parameter":
            params, sample = "@ticket:result<bool,u64>", "start(false)"
            body = BIND + f"pair({args})"
            trace = "B" + "R" * before
        else:
            params = sample = trace = ""
            body = f"let @ticket=pair({args});" + BIND + "ok(0)"
        yield case(params, body, [(sample, trace + "x")], status=23,
                   stderr="stop 5\n" if "fault" in stop else "")


def callees():
    # Both formerly isolated probes must agree, including the positive
    # neighbors in controls(). Stopping calls are run one per process.
    param = "@ticket:result<bytes,bool>"
    yield case(param, BIND + "let known:result<bool,u64>=ok(true);let x=try relay(relay(known));"
               "touch(ticket);ok(1)", [(f"issue({boolean(b)})", "BR=1") for b in BITS])
    for call in [
        "requirePass(issue(false))",
        "stop()",
        "maybeStop(true)",
        "let _discard_attempt=run(defer(stopService,7),true)",
        "let _discard_attempt=run(and_then(defer(choose,7),stopService),true)",
        "let _discard_attempt=run(recover(defer(choose,7),stopService),false)",
    ]:
        for read in BITS:
            before, after = actions((read, not read))
            yield case(param, BIND + before + call + ";" + after + "ok(1)",
                       [("issue(false)", "B" + "R" * read)], status=23)

    # Unknown input can reach either exit. A fresh binding after the
    # call still needs a read when the helper returns normally.
    yield case(param + ",cancel:bool", BIND + "maybeStop(cancel);touch(ticket);ok(1)",
               [("issue(false),true", "B")], status=23)
    yield case(param + ",f:fn(bool)->bool", BIND + "match Route.Sale(f(if true{stop();false}else{true})){"
               "Route.Sale(x) if x{touch(ticket)} _{touch(ticket)}};ok(1)",
               [("issue(true),invert", "B")], status=23)
    yield case("cancel:bool", "maybeStop(cancel);let @ticket=issue(false);" + BIND + "ok(1)",
               [("false", "B=1")])
    yield case("", 'write("x");maybeStop(true);let @ticket=issue(false);' + BIND + "ok(1)",
               [("", "x")], status=23)
    for dead in ["maybeStop(false)", "if false{stop()}", "let plan=defer(stopService,7)"]:
        yield case(param, BIND + dead + ";touch(ticket);ok(1)", [("issue(false)", "BR=1")])


def controls():
    # Keep the original five discrepancies alongside their negative controls.
    param = "@ticket:result<bytes,bool>"
    for body, trace in [
        ("let known:result<bool,u64>=ok(true);let x=try known;touch(ticket);", "BR=1"),
        ("let known:result<bool,u64>=err(42);let x=try relay(known);touch(ticket);", "B!42"),
        ("match Route.Sale(true){Route.Sale(x) if true{touch(ticket)} _{}};", "BR=1"),
        ("match Route.Sale(true){Route.Sale(x) if x{touch(ticket)} _{}};", "BR=1"),
        ("match Route.Sale(false){Route.Sale(x) if x{touch(ticket)} _{}};", "B=1"),
        ("let paid=fold i in range(0) with b=true{b};if paid{touch(ticket)};", "BR=1"),
        ("let paid=fold i in range(2) with b=false{b};if paid{touch(ticket)};", "B=1"),
        ("for i in range(2){if i==1{touch(ticket)}else{touch(ticket)}};", "BRR=1"),
        ("for i in range(1){if i==1{touch(ticket)}};", "B=1"),
        ("let paid=fold i in range(2) with b=true{b};if paid{touch(ticket)};", "BR=1"),
        ("for i in range(2){if i==1{touch(ticket)}};", "BR=1"),
        # Check the two proofs on the same path. A changing accumulator or
        # an early break can still remove the only read.
        ("for i in range(2){if i==1{let paid=fold j in range(2) with b=true{b};"
         "if paid{touch(ticket)}}};", "BR=1"),
        ("for i in range(2){if i==1{let paid=fold j in range(1) with b=true{!b};"
         "if paid{touch(ticket)}}};", "B=1"),
        ("let paid=fold i in range(2) with b=true{b};"
         "if paid{for j in range(2){if j==1{touch(ticket)}}};", "BR=1"),
        ("let paid=fold i in range(2) with b=false{b};"
         "for j in range(2){if !paid{break};if j==1{touch(ticket)}};", "B=1"),
    ]:
        yield case(param, BIND + body + "ok(1)", [(f"issue({boolean(b)})", trace) for b in BITS])
    for read in BITS:
        before, after = actions((read, not read))
        yield case(param, BIND + before + "process_exit(23);" + after + "ok(1)",
                   [("issue(false)", "B" + "R" * read)], status=23)
    yield case(param, BIND + "requirePass(issue(true));touch(ticket);ok(1)",
               [("issue(false)", "BR=1")])
    yield case(param, BIND + "requirePass(issue(false));ok(1)",
               [("issue(false)", "B")], status=23)


FAMILIES = (chains, handoffs, guards, payloads, folds, loops, reachability, exits, callees, controls)
