"""Exercise the optional result check on actual native Linux compilers."""
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import hosts, build


def run(command, *args, status=0):
    p = subprocess.run([*command, *args], capture_output=True, timeout=30)
    assert p.returncode == status, p
    return p


def check(compiler, *args, ok=True):
    p = run(compiler, "check", *args, status=0 if ok else 2)
    assert not p.stderr and p.stdout.count(b"\n") == 1, p
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is ok, report
    assert bool(report["diagnostics"]) != ok, report
    return report


def located(issue, path, byte, base=0):
    before = path.read_bytes()[:byte]
    assert issue["code"] == "discarded-result" and "_discard_REASON" in issue["message"], issue
    assert issue["file"] == str(path) and issue["byte"] == byte, issue
    assert issue["combinedByte"] == base + byte, issue
    assert issue["line"] == before.count(b"\n") + 1, issue
    assert issue["column"] == byte - before.rfind(b"\n"), issue


HEADER = """\
record Pair(p:u64,q:u64);
enum Action { A(u64), B(u64) }
fn use(r:result)->unit{match r{ok(v){}err(e){}}}
fn valid(r:result)->bool{match r{ok(v){true}err(e){false}}}
fn fetch()->result{err(3)}
fn service(x:u64,b:bool)->result<u64,Pair>{if b{ok(x)}else{err(Pair(x,1))}}
fn relay<T,E>(r:result<T,E>)->result<T,E>{r}
"""


def groups(compiler, path, cases):
    # One independent body per case. Mark each expected binding with @.
    # Stay below the checker's 32-diagnostic ceiling in collection mode.
    for start in range(0, len(cases), 32):
        expected = []
        text = HEADER
        for case in cases[start:start + 32]:
            if "@" in case:
                expected.append(len(text.encode()) + case.encode().index(b"@"))
            text += case.replace("@", "") + "\n"
        path.write_text(text + "fn main()->unit{}")
        check(compiler, "--json", path)
        result = check(compiler, "--json", "--all", "--must-use", path, ok=not expected)
        rows = result["diagnostics"]
        assert len(rows) == len(expected), (rows, expected, text)
        for row, offset in zip(rows, expected):
            located(row, path, offset)


def bindings(compiler, path):
    cases = [
        "fn p(@_discard_param:result)->unit{}",
        "fn q<T,E>(@r:result<T,E>)->unit{}",
        "fn lost(p:result)->result{fold i in range(1) with @_discard_state=p{ok(i)}}",
        "fn unused(p:result)->result{fold i in range(0) with state=p{ok(i)}}",
        "fn early(a:result,@b:result)->result{let n=try a;b}",
        "fn clean(a:result,b:result)->result{use(b);let n=try a;ok(n)}",
        "fn bypass(@p:result)->result{let x=try (err(1));p}",
        "fn known(p:result)->result{let s=ok(1);let x=try s;p}",
        "fn alias<T,E>(p:result<T,E>)->unit{let @a=relay((p));}",
        "fn generic()->unit{let a:result<bool,bytes>=ok(true);let @copy=relay(a);}",
        "fn scalar()->unit{let _=some(true);let z:option<bytes>=none;let v=Pair(1,2);}",
        "fn typed()->unit{let @r:result<Pair,Action>=err(Action.B(2));}",
        "fn tag()->unit{let @x:result<slice,bool>=ok(packed_slice(0,1));}",
        "fn read(p:result)->unit{let _discard_9=p;let _discard_A=fetch();}",
        "fn report()->unit needs{stderr}{let @log=write_error(\"retry\");}",
        "fn save()->unit needs{native}{let @failed=slice_put(packed_slice(0,1),0,256);}",
        "fn local()->unit{let @x=if true{ok(1)}else{err(2)};}",
        "fn arms()->unit{let @x=match fetch(){ok(n){ok(n)}err(e){err(e)}};}",
        "fn plan()->unit{let d=defer(service,1);let @r=run(and_then(d,service),true);}",
        "fn callback()->unit{let @service=ok(2);let _discard_trial=run(defer(service,0),true);}",
        "fn function()->unit{let @fetch=ok(0);let _discard_demo=fetch();}",
        "fn label()->unit{let @p=fetch();let v=Pair(p:1,q:2);let n=v.p;}",
        "fn changing(n:u64[1..=3],p:result)->unit{for i in range(n){use(p)}}",
        "fn range0(p:result)->unit{for i in range(0){let dropped=fetch();};use(p)}",
        "fn skip(@p:result)->unit needs{native}{let x=fault(\"bad\",0);use(p)}",
        "fn exit(@p:result)->unit needs{native}{let x=fault_status(\"bad\",0,2);use(p)}",
    ]
    for i, name in enumerate(["_", "_r", "ignored", "_discard", "_discard_", "_discard__why"]):
        cases.append(f"fn name{i}()->unit{{let @{name}=err(0);}}")
    # Mark a parameter by putting @ at the beginning of its body below.
    for i, body in enumerate([
        "if b{use(p)}else{use(p)}",
        "@if b{use(p)}",
        "if b{use(p)};use(p)",
        "@if false{use(p)}",
        "if true{use(p)}",
        "@if b{process_exit(0)};use(p)",
        "use(p);process_exit(0);let unreachable=fetch();",
        "if b{let x=p;use(x)}else{let @x=p;}",
        "let @alias=((p));if b{use(alias)}",
        "@let r=if b{p}else{fetch()};use(r)",
        # fetch always returns err. A call with either outcome still
        # needs a read in the ok arm too.
        "match fetch(){err(e){use(p)}ok(v){}}",
        "@match fetch(){err(e){}ok(v){use(p)}}",
        "@match service(1,b){err(e){use(p)}ok(v){}}",
        "match err(2){err(e){use(p)}ok(v){}}",
        "@match some(2){none{use(p)}some(v){}}",
        "match some(2){none{}some(v){use(p)}}",
        "@match a{Action.A(x){use(p)}Action.B(y){}}",
        "match a{Action.A(x) if valid(p){}Action.B(y){use(p)}Action.A(z){}}",
        "@match a{Action.A(x) if b&&valid(p){}Action.B(y){use(p)}Action.A(z){}}",
        "match a{Action.A(x) if b&&valid(p){}Action.B(y){use(p)}Action.A(z){use(p)}}",
        "@match a{Action.A(x) if b{use(p)}Action.B(y) if valid(p){}Action.A(z){}Action.B(w){}}",
        "match a{Action.A(x) if true{use(p)}Action.B(y){use(p)}Action.A(z){}}",
        "@for i in range(1){match a{Action.A(x) if if b{continue;false}else{true}{use(p)}"
        "Action.A(z){use(p)}Action.B(y){use(p)}}}",
        "@let r=if b{let n1=try fetch();use(p);ok(n1)}else{p};use(r)",
        "let r=if b{let n1=try fetch();ok(n1)}else{err(1)};use(r);use(p)",
        "let r=if b{let @q=p;let n1=try fetch();use(q);ok(n1)}else{p};use(r)",
        "match (if b{use(p);ok(1)}else{err(1)}){ok(n1){}err(e){use(p)}}",
        "@if b&&valid(p){}",
        "if b&&valid(p){}else{use(p)}",
        "if !(b||valid(p)){}else{use(p)}",
        "@if b||valid(p)&&n==0{}",
        "@if false&&valid(p){}",
        "if false||valid(p){}",
        "@for i in range(n){use(p)}",
        "for i in range(2){use(p)}",
        "@for i in range(1){if b{break};use(p)}",
        "@for i in range(1){if b{continue};use(p)}",
        "for i in range(n){let @r=fetch();if b{break};use(r)};use(p)",
        "for i in range(1){let r=fetch();while b{break};use(r);use(p)}",
        "while b{let @r=fetch();if n==0{continue};use(r);break};use(p)",
        "@while b{use(p)}",
        "while valid(p){break}",
        "while true{if b{use(p);break}else{continue}}",
        "@while true{if b{break};use(p)}",
        "let r=fold i in range(n) with @acc=p{if b{acc}else{err(i)}};use(r)",
        "let r=fold i in range(n) with @acc=p{let v=try fetch();acc};use(r)",
        "let r=fold i in range(n) with acc=p{let v=try acc;ok(v)};use(r)",
        "let @r=fold i in range(n) with acc=p{acc};",
        "let break=use(p);break",
    ]):
        prefix = "@" if body.startswith("@") else ""
        cases.append(f"fn flow{i}({prefix}p:result,b:bool,n:u64,a:Action)->unit needs{{native}}"
                     f"{{{body.lstrip('@')}}}")
    groups(compiler, path, cases)


def local_outcomes(compiler, tmp, host, targets):
    source = tmp / "outcomes.oil"
    # These succeed only when the local or empty fold keeps its known tag.
    examples = [
        "fn a(r:result)->unit{let b=true;if b{let _discard_x=r;}}",
        "fn b(r:result)->unit{let o=some(1);match o{some(v){let _discard_x=r;}none{}}}",
        "fn c(r:result)->unit{match (fold i in range(0) with s=ok(1){s})"
        "{ok(v){let _discard_x=r;}err(e){}}}",
    ]
    for i, case in enumerate(examples):
        source.write_text(case + "\nfn main()->unit{}\n")
        assert check(compiler, "--must-use", "--json", source) == check(compiler, "--json", source)
        for target in targets:
            image = tmp / f"{host}-{target}-outcome-{i}"
            build(compiler, source, image, target)
            checked = image.with_suffix(".checked")
            run(compiler, "build", "--must-use", source, "-o", checked, "--target", target)
            assert image.read_bytes() == checked.read_bytes()

    # Enumerate both possible inputs and every subset of outcomes that
    # read r. A mixed initializer must keep both alternatives reachable.
    cases = []
    for kind, constructors in [
        ("bool", ("false", "true")), ("option<u64>", ("none", "some(1)")),
        ("result", ("err(1)", "ok(1)")),
    ]:
        for a, b, fold, yes, no in itertools.product(range(2), repeat=5):
            value = f"if flag{{{constructors[a]}}}else{{{constructors[b]}}}"
            if fold:
                value = f"fold i in range(0) with state={value}{{state}}"
            prefix = f"let v:{kind}={value};let copy=v;"
            then = "use(r)" if yes else ""
            other = "use(r)" if no else ""
            if kind == "bool":
                body = f"if copy{{{then}}}else{{{other}}}"
            elif kind == "result":
                body = f"match copy{{ok(x){{{then}}}err(e){{{other}}}}}"
            else:
                body = f"match copy{{some(x){{{then}}}none{{{other}}}}}"
            missing = any(not (yes if outcome else no) for outcome in (a, b))
            cases.append(f"fn outcome{len(cases)}({'@' if missing else ''}r:result,flag:bool)"
                         f"->unit{{{prefix}{body}}}")
    groups(compiler, source, cases)
    groups(compiler, source, [
        # A slot reused by a parameter, match payload or mutable accumulator
        # must not inherit the outcome of a dead local.
        "fn prior()->unit{let a=0;let b=true;}",
        "fn param(@r:result,b:bool)->unit{if b{use(r)}}",
        "fn payload(@r:result,o:option<bool>)->unit{if true{let known=true;};"
        "match o{some(b){if b{use(r)}}none{use(r)}}}",
        "fn reused(@r:result,b:bool)->unit{if true{let a=0;let c=0;let known=true;};"
        "let x=fold i in range(1) with state=b{if state{use(r)};false};}",
        "fn opaque(@r:result,f:fn()->bool)->unit{let b=f();if b{use(r)}}",
        "fn unknown(@r:result,o:option<u64>)->unit{let a=o;match a{some(x){use(r)}none{}}}",
        "fn extracted(@r:result)->result{let x:result<bool,u64>=ok(false);"
        "let b=try x;if b{use(r)};ok(0)}",
        # The initializer runs even for an empty range. A possible visit
        # can replace its tag, while an unreachable body cannot consume r.
        "fn zero(r:result,n:u64[0..=0])->unit{let b=fold i in range(n) with s=true{false};"
        "if b{use(r)}}",
        "fn skip(@r:result)->unit{let b=fold i in range(0) with s=true{use(r);false};"
        "if !b{use(r)}}",
        "fn mixed(@r:result,n:u64)->unit{let a=fold i in range(n) with s=ok(1){use(s);err(i)};"
        "match a{ok(x){use(r)}err(e){}}}",
        "fn visit(@r:result)->unit{let b=fold i in range(1) with s=true{false};if b{use(r)}}",
        "fn split(r:result,b:bool)->unit{match (fold i in range(0) with s="
        "if b{use(r);ok(1)}else{err(1)}{s}){ok(n){}err(e){use(r)}}}",
        "fn fallback(r:result,t:Action)->unit{let b=false;match t{"
        "Action.A(n) if b {} _{use(r)}}}",
        "fn missed(@r:result,t:Action)->unit{let b=true;match t{"
        "Action.A(n) if b {} _{use(r)}}}",
    ])


def direct_tags(compiler, tmp, host, targets):
    path = tmp / "tags.oil"
    head = ("enum Event{A(bool),B(bool)} fn f(r:result)->unit{"
            "match Event.A(true){Event.A(x){let _discard_x=r;}")
    tail = "}} fn main()->unit{}"
    alias = ("fn alias(r:result)->unit{let a=Event.A(false);let b:Event=a;"
             "match b{Event.A(x) if x{} Event.B(z){} Event.A(y){if !y{let _discard_x=r;}}}}")
    path.write_text(head + "Event.B(y){}" + tail + alias)
    assert check(compiler, "--must-use", "--json", path) == check(compiler, "--json", path)
    for target in targets:
        image = tmp / f"{host}-{target}-tag"
        side = image.with_suffix(".map")
        run(compiler, "build", "--map", side, path, "-o", image, "--target", target)
        original = image.read_bytes(), side.read_bytes()
        image, side = image.with_suffix(".checked"), image.with_suffix(".checked.map")
        run(compiler, "build", "--must-use", "--strict-borrows", "--map", side,
            path, "-o", image, "--target", target)
        assert original == (image.read_bytes(), side.read_bytes())

    # Impossible arms are still required, type checked and effect checked.
    for arm, message in [
        ("", "missing match arm"),
        ("Event.B(y){true}", "match branches have different types"),
        ("Event.B(y) if 1{} _{}", "expected bool"),
        ("Event.B(y){print(1)}", "missing effect"),
    ]:
        path.write_text(head + arm + tail)
        report = check(compiler, "--json", path, ok=False)
        assert report["diagnostics"][0]["message"] == message, report
        assert check(compiler, "--must-use", "--json", path, ok=False) == report

    # Enumerate the possible input tags and guard outcomes independently.
    # Try every subset of arms that reads r, and both forms of fallback.
    cases = []
    subjects = [("Action.A(1)", "A"), ("((Action.B(1)))", "B"), ("event", "AB"),
                ("(if pick{Action.A(1)}else{Action.B(1)})", "AB")]
    guards = [("true", [True]), ("false", [False]), ("flag", [True, False])]
    for (subject, tags), (guard, outcomes), wildcard, mask in itertools.product(
            subjects, guards, range(2), range(8)):
        yes, other, no = ("use(r)" if mask & bit else "" for bit in (1, 2, 4))
        missing = any(not (other if t == "B" else yes if g else no)
                      for t, g in itertools.product(tags, outcomes))
        fallback = "_" if wildcard else "Action.A(z)"
        cases.append(f"fn tag{len(cases)}({'@' if missing else ''}r:result,event:Action,"
                     f"pick:bool,flag:bool)->unit{{match {subject}{{Action.A(x) if {guard}{{{yes}}}"
                     f"Action.B(y){{{other}}}{fallback}{{{no}}}}}}}")
    groups(compiler, path, cases)
    groups(compiler, path, [
        "fn guard(r:result)->unit{match Action.A(1){Action.A(x) if valid(r){} _{}}}",
        "fn skip(@r:result)->unit{match Action.B(1){Action.A(x) if valid(r){} _{}}}",
        "fn unseen(r:result)->unit{match Action.B(1){Action.A(x){} _{use(r)}}}",
        "fn covered(@r:result)->unit{match Action.A(1){Action.A(x){} _{use(r)}}}",
        "fn after(r:result)->unit{match Action.A(1){Action.A(x) if false{} "
        "Action.B(y) if true{} Action.A(z) if valid(r){} _{}}}",
        "fn dead(@r:result)->unit{if false{match Action.A(1){Action.A(x){use(r)} _{}}}}",
        "fn nested(r:result)->unit{match Action.A(1){Action.A(x) if false{} "
        "Action.B(y){match Action.B(2){Action.A(z){} _{}}} _{use(r)}}}",
        "fn stale(@r:result,t:Action)->unit{match Action.A(1){Action.A(n){} _{}};"
        "match t{Action.A(x){use(r)} _{}}}",
        "fn flip(a:Action)->Action{Action.B(1)}",
        "fn opaque(@r:result)->unit{match flip(Action.A(1)){Action.A(x){use(r)} _{}}}",
        "fn mixed(@r:result,t:Action)->unit{match (match t{Action.A(n){Action.A(n)} "
        "_{Action.B(1)}}){Action.B(x){use(r)} _{}}}",
    ])


def enum_aliases(compiler, path):
    # Check all assignments of tags to two arms and every subset of final
    # arms reading r. The expected tags come from reachable paths only.
    cases = []
    for a, b, mask in itertools.product("AB", "AB", range(4)):
        left, right = f"Action.{a}(1)", f"Action.{b}(2)"
        initializers = [
            ("if pick{left}else{right}", a + b),
            ("if true{left}else{right}", a),
            ("if false{left}else{right}", b),
            ("match t{Action.A(x){left} _{right}}", a + b),
            ("match fixed{Action.A(x) if false{right} Action.B(y){right} _{left}}", a),
            ("match some(1){some(n){left}none{right}}", a),
            ("match service(1,pick){ok(n){left}err(e){right}}", a + b),
            ("fold i in range(0) with s=left{right}", a),
        ]
        for value, tags in initializers:
            first = "use(r)" if mask & 1 else ""
            second = "use(r)" if mask & 2 else ""
            missing = any(not (first if tag == "A" else second) for tag in tags)
            cases.append(f"fn alias{len(cases)}({'@' if missing else ''}r:result,pick:bool,t:Action)"
                         f"->unit{{let fixed=Action.A(0);let left={left};let right={right};"
                         f"let v:Action={value};let copy=((v));match copy{{"
                         f"Action.A(x) if false{{use(r)}} Action.B(y){{{second}}} _{{{first}}}}}}}")
    groups(compiler, path, cases)
    groups(compiler, path, [
        "fn direct(r:result)->unit{let a=Action.A(1);let b:Action=((a));"
        "match b{Action.A(x){use(r)} _{}}}",
        "fn guard(r:result)->unit{let a=Action.B(1);let b=a;"
        "match b{Action.A(x){} Action.B(y) if valid(r){} _{}}}",
        "fn nested(r:result,t:Action,b:bool)->unit{let a=Action.A(1);"
        "let v=if b{match t{Action.B(n){a} _{Action.A(2)}}}else{a};"
        "match v{Action.A(n){use(r)} _{}}}",
        "fn exit(r:result,b:bool)->unit needs{native}{let a=if b{use(r);process_exit(0);"
        "Action.B(1)}else{Action.A(2)};match a{Action.A(n){use(r)} _{}}}",
        # Calls, payloads and changing fold states are opaque. Adjacent
        # known constructors must not leak through an unknown expression.
        "fn flip(t:Action)->Action{Action.B(1)}",
        "fn call(@r:result)->unit{let a=flip(Action.A(1));match a{Action.A(n){use(r)} _{}}}",
        "fn unknown(@r:result,t:Action)->unit{let a=Action.A(1);let b=t;"
        "match b{Action.A(n){use(r)} _{}}}",
        "fn reuse(@r:result,t:Action)->unit{let pair:result<Action,u64>=ok(t);"
        "if true{let known=Action.B(1);};match pair{ok(a){let copy=a;"
        "match copy{Action.B(n){use(r)} _{}}}err(e){use(r)}}}",
        "fn extract(@r:result,t:Action)->result{let p:result<Action,u64>=ok(t);"
        "let a=Action.A(1);let v=try p;match v{Action.A(n){use(r)} _{}};ok(1)}",
        "fn changing(@r:result,n:u64)->unit{let a=fold i in range(n) with s=Action.A(1)"
        "{Action.B(i)};match a{Action.B(x){use(r)} _{}}}",
    ])


def branches(compiler, path):
    # Compare joins and early exits against explicit path enumeration.
    actions = ["", "use(r)", "process_exit(0)", "use(r);process_exit(0)"]
    cases = []
    for i, steps in enumerate(itertools.product(range(4), repeat=4)):
        missing = any(first == 2 or (first == 0 and second in (0, 2))
                      for first, second in itertools.product(steps[:2], steps[2:]))
        a, b, c, d = (actions[s] for s in steps)
        cases.append(f"fn case{i}({'@' if missing else ''}r:result,x:bool,y:bool)->unit needs{{native}}"
                     f"{{if x{{{a}}}else{{{b}}};if y{{{c}}}else{{{d}}}}}")
    groups(compiler, path, cases)


def exit_summaries(compiler, path):
    # The first call forces a restart outside collection mode. The unused
    # caller must still be checked, including when omitted from the image.
    path.write_text("""\
fn submit(ticket:result)->unit needs{native}{stop();match ticket{ok(v){}err(e){}}}
fn stop()->unit needs{native}{later()}
fn later()->unit needs{native}{process_exit(23)}
fn main()->unit{}
""")
    check(compiler, "--json", path)
    for flags in [(), ("--strict-borrows",)]:
        for mode in [(), ("--detail",), ("--all",)]:
            row, = check(compiler, "--json", *mode, "--must-use", *flags, path, ok=False)["diagnostics"]
            located(row, path, path.read_bytes().index(b"ticket"))
        image = path.with_suffix(".unreachable")
        run(compiler, "build", "--reachable", "--must-use", *flags, path, "-o", image, status=2)
        assert not image.exists()

    # Deliberately reverse the generic handler in result-paths and use
    # familiar names for a returning function and a pure callback.
    groups(compiler, path, [
        "fn stop()->unit needs{native}{}",
        "fn harmless(r:result)->unit needs{native}{stop();use(r)}",
        "fn shadow(r:result,process_exit:fn(u64)->unit)->unit{process_exit(1);use(r)}",
        "fn requirePass<T,E>(v:result<T,E>)->unit needs{native}{"
        "match v{err(e){}ok(x){process_exit(9)}}}",
        "fn issue(b:bool)->result<bool,bytes>{if b{err(\"no\")}else{ok(true)}}",
        "fn safe(r:result)->unit needs{native}{requirePass(issue(true));use(r)}",
        "fn bad(@r:result)->unit needs{native}{requirePass(issue(false));use(r)}",
        "fn inverted(@r:result)->unit needs{native}{let v=ok(1);requirePass(v);use(r)}",
        "fn allowed(r:result)->unit needs{native}{let v=err(1);requirePass(v);use(r)}",
        "fn signedOff(@r:result,b:bool)->unit needs{native}{requirePass(issue(b));use(r)}",
        "fn after()->unit needs{native}{requirePass(issue(false));let dead=fetch();}",
        "fn possible(b:bool)->unit needs{native}{requirePass(issue(b));let @live=fetch();}",
        "fn skip()->unit needs{native}{if false{process_exit(1)};for i in range(0){process_exit(2)}}",
        "fn stays(r:result)->unit needs{native}{skip();use(r)}",
        "fn fail()->u64 needs{native}{fault(\"stop\",0)}",
        "fn unused(@r:result)->unit needs{native}{let ignored=fail();use(r)}",
        "fn both(b:bool)->unit needs{native}{if b{process_exit(4)}else{let x=fail();}}",
        "fn never(b:bool)->unit needs{native}{both(b);let dead=fetch();}",
        "fn bail(v:option<u64>)->unit needs{native}{match v{some(x){}none{process_exit(2)}}}",
        "fn optionGood(r:result)->unit needs{native}{bail(some(1));use(r)}",
        "fn optionBad(@r:result)->unit needs{native}{bail(none);use(r)}",
    ])

    # The selected argument's two paths survive nested calls. A later
    # argument may read the binding or exit before the outer call.
    params = ",".join(f"x{i}:u64" for i in range(15))
    groups(compiler, path, [
        "fn finish(n:u64,b:bool,t:bool)->unit needs{native}{if b{process_exit(n)}}",
        "fn prior(r:result)->unit needs{native}{finish(1,true,valid(r))}",
        "fn nested(@r:result)->unit needs{native}{finish(1,true,valid(err(2)));use(r)}",
        "fn other(r:result)->unit needs{native}{finish(1,false,valid(ok(2)));use(r)}",
        "fn split(r:result,b:bool)->unit needs{native}{"
        "finish(1,if b{use(r);true}else{false},false);use(r)}",
        "fn rejected(@r:result,b:bool)->unit needs{native}{"
        "finish(1,if b{true}else{use(r);false},false);use(r)}",
        "fn via(b:bool)->unit needs{native}{finish(1,!b,false)}",
        "fn live(r:result)->unit needs{native}{via(true);use(r)}",
        "fn dead(@r:result)->unit needs{native}{via(false);use(r)}",
        "fn resultExit(p:result)->result needs{native}{let x=try p;process_exit(x);ok(x)}",
        "fn attempt(r:result)->unit needs{native}{use(resultExit(err(1)));use(r)}",
        "fn abandoned(@r:result)->unit needs{native}{use(resultExit(ok(1)));use(r)}",
        f"fn wide({params},b:bool)->unit needs{{native}}{{if b{{process_exit(1)}}}}",
        "fn last(@r:result)->unit needs{native}{wide(" + "0," * 15 + "true);use(r)}",
        "fn calm(r:result)->unit needs{native}{wide(" + "0," * 15 + "false);use(r)}",
    ])

    # A conditional handler can terminate only on its selected tag.
    # Its bypass must still reach any subsequent binding.
    groups(compiler, path, [
        "fn good(n:u64,s:u64)->result{ok(s)}",
        "fn bad(n:u64,s:u64)->result{err(n)}",
        "fn stop(n:u64,s:u64)->result needs{native}{process_exit(s);ok(n)}",
        "fn pass(r:result)->unit needs{native}{use(run(recover(defer(good,1),stop),2));use(r)}",
        "fn fail(r:result)->unit needs{native}{use(run(and_then(defer(bad,1),stop),2));use(r)}",
        "fn choose(n:u64,b:bool)->result{if b{ok(n)}else{err(n)}}",
        "fn halt(n:u64,b:bool)->result needs{native}{process_exit(n);ok(n)}",
        "fn bypass(b:bool)->unit needs{native}{use(run(recover(defer(choose,1),halt),b));let @x=ok(1);}",
    ])


def slots(compiler, path):
    # A result can begin at slot 62 (bit 63) even when there are 32 live
    # results. No payload, tag or anonymous parameter slot is a binding.
    init = "".join(f"let v{i}=fetch();" for i in range(32))
    reads = "".join(f"use(v{i});" for i in range(31))
    full = init + reads
    args = ",".join(f"r{i}:result" for i in range(16))
    copies = "".join(f"let c{i}=r{i};" for i in range(16))
    calls = "".join(f"use(c{i});" for i in range(16))
    # Last possible guard-table entry: eight variants, 63 live slots.
    tags = range(8)
    variants = "enum Last{" + ",".join(f"V{i}(u64)" for i in tags) + "}"
    first = "".join(f"Last.V{i}(x) if valid(r){{}}" for i in tags)
    last = "".join(f"Last.V{i}(x){{}}" for i in reversed(tags))
    padding = "".join(f"let pad{i}=0;" for i in range(59))
    guarded = "fn high(r:result,t:Last)->unit{" + padding + "match t{" + first + last + "}}"
    # Keep type declarations in the prefix of the source.
    direct = ("fn direct(r:result)->unit{" + padding + "let a=1;let b=2;"
              "match Last.V7(1){Last.V7(x) if valid(r){} _{}}}")
    lone = ("fn lone(r:result)->unit{" + padding + "let a=1;let b=2;let c=3;"
            "match Last.V7(1){_{use(r)}}}")
    alias = ("fn alias(r:result)->unit{" + padding + "let t=Last.V7(1);"
             "match t{Last.V7(x) if valid(r){} _{}}}")
    path.write_text(variants + HEADER + guarded + direct + lone + alias + "fn main()->unit{}")
    check(compiler, "--must-use", "--json", path)
    groups(compiler, path, [
        "fn all()->unit{" + full + "if true{use(v31)}}",
        "fn last()->unit{" + full.replace("let v31", "let @v31") + "}",
        "fn copied(" + args + ")->unit{" + copies + calls + "}",
        "fn deep(@p:result)->unit{" + "if true{" * 240 + "if false{use(p)}" + "}" * 240 + "}",
    ])


def diagnostics(compiler, tmp, targets):
    path = tmp / 'main "λ".oil'
    extra = tmp / "extra.oil"
    # A later declaration forces a restart after the first nested scope.
    extra.write_text('fn later()->result<bool,bytes>{err("offline")}')
    prefix = '// λ\r\nfn main()->unit{if true{let '
    path.write_text(prefix + 'ignored=ok(1);};let _discard_more=later();}')
    check(compiler, "--json", path, extra)
    result = check(compiler, "--must-use", "--json", path, extra, ok=False)
    issue, = result["diagnostics"]
    located(issue, path, len(prefix.encode()))
    for args in [
        ("--json", "--must-use", path, extra),
        ("--json", "--must-use", "--all", path, extra),
        ("--json", "--detail", "--must-use", path, extra),
        ("--must-use", path, extra, "--json", "--all"),
        (path, extra, "--must-use", "--json"),
        (path, extra, "--json", "--must-use", "--detail"),
        (path, extra, "--json", "--detail", "--must-use"),
    ]:
        assert check(compiler, *args, ok=False) == result
    plain = run(compiler, "check", "--must-use", path, extra, status=2)
    assert not plain.stdout and b"discarded result" in plain.stderr, plain
    missing, = check(compiler, "--json", "--must-use", ok=False)["diagnostics"]
    assert missing["message"].startswith("usage"), missing
    duplicate, = check(compiler, "--must-use", "--json", "--must-use", path, ok=False)["diagnostics"]
    assert duplicate["message"] == "duplicate --must-use", duplicate
    exe, side = tmp / "invalid", tmp / "invalid.map"
    for target in targets:
        p = run(compiler, "build", "--must-use", "--map", side, path, extra,
                "-o", exe, "--target", target, status=2)
        assert not p.stdout and p.stderr == plain.stderr and not exe.exists() and not side.exists(), p

    extra.write_text('// λ\nfn consume()->unit{let bad=later();}\n' + extra.read_text())
    for files in [(path, extra), (path,)]:
        prefix = "use extra;" if len(files) == 1 else ""
        path.write_text(prefix + "fn main()->unit{consume()}")
        issue, = check(compiler, "--must-use", "--json", *files, ok=False)["diagnostics"]
        located(issue, extra, extra.read_bytes().index(b"bad"), path.stat().st_size + 1)

    # Calls still receive detailed type diagnostics. Type errors in a body
    # take precedence over unread names, including in collection mode.
    path.write_text("fn f(r:result)->unit{let x=bad;}fn main()->unit{f(ok(1))}"
                    "fn independent()->unit{let ignored=fetch();}fn fetch()->result{ok(1)}")
    rows = check(compiler, "--json", "--all", "--must-use", path, ok=False)["diagnostics"]
    assert [row["code"] for row in rows] == ["name", "discarded-result"], rows
    path.write_text("fn f(x:u64)->unit{}fn main()->unit{f(true)}")
    issue, = check(compiler, "--must-use", "--json", "--detail", path, ok=False)["diagnostics"]
    assert issue["code"] == "call.type" and issue["actualType"] == "bool", issue

    # Bare non-unit expressions already fail. Only result statements gain
    # the new diagnostic and expression-start location.
    for expr in ["(fetch())", "err(1)", "service(1,true)", "if true{ok(1)}else{err(2)}",
                 "match fetch(){err(e){err(e)}ok(v){ok(v)}}", "fold i in range(2) with a=ok(0){a}",
                 "run(defer(service,0),true)", "relay(fetch())", "some(1)", "42"]:
        head = HEADER + "fn main()->unit{"
        path.write_text(head + expr + ";}")
        old, = check(compiler, "--json", path, ok=False)["diagnostics"]
        assert old["message"] == "unused expression", old
        new, = check(compiler, "--json", "--must-use", path, ok=False)["diagnostics"]
        if expr in ("some(1)", "42"):
            assert old == new
        else:
            located(new, path, len(head))
            p = run(compiler, "build", "--must-use", path, "-o", exe, status=2)
            assert not exe.exists() and b"discarded result" in p.stderr, p


def combined(compiler, path):
    # The borrow checker and must-use checker keep independent masks
    # through branches, guarded matches, callback returns and early try.
    path.write_text("""\
record Row<T>(value:T, n:u8);
enum Event{ Data(slice), End(u64) }
fn use(r:result)->u64{match r{ok(n){n}err(e){e}}}
fn missing(r:result,event:Event,row:Row<slice>)->unit{
    match event {
        Event.Data(data) if slice_len(data)>0 {let a=use(r);}
        Event.End(n) {if row.n>0 {let b=use(r);let q=24/row.n;}}
        Event.Data(data) {let c=use(r);}
    }
}
fn alias(s:slice,t:slice,b:bool,r:result,f:fn(slice)->slice)->result needs{native}{
    let chosen=if b{f(s)}else{t};
    borrow v=chosen;
    let n=try r;
    slice_put(s,0,n)
}
fn early(p:result<slice,u64>,second:result)->result{
    let status=try p;
    ok(use(second))
}
fn outer(s:slice,r:result)->result needs{native}{
    borrow loan=s;
    let a=if true{let n=try r;ok(n)}else{err(1)};
    slice_put(s,0,use(a))
}
fn mask(status:result,b:bool)->unit{
    let v=match some(true){some(flag){if b{use(status)}else{0}}none{use(status)}};
}
fn source(a:Event,s:slice,t:slice)->result needs{native}{
    let payload=match a{
        Event.Data(data) if slice_len(data)>0{s}
        Event.End(n){t}
        Event.Data(data){t}
    };
    borrow loan=payload;
    slice_put(s,0,0)
}
fn main()->unit{}
""")
    check(compiler, "--json", path)
    must = check(compiler, "--json", "--all", "--must-use", path, ok=False)
    strict = check(compiler, "--json", "--all", "--strict-borrows", path, ok=False)
    assert [i["code"] for i in must["diagnostics"]] == ["discarded-result"] * 3, must
    assert [i["message"] for i in strict["diagnostics"]] == [
        "cannot write to slice while borrowed"] * 3, strict
    expected = sorted(must["diagnostics"] + strict["diagnostics"], key=lambda i: i["byte"])
    for args in [
        ("--must-use", "--strict-borrows", "--json", "--all", path),
        ("--json", "--strict-borrows", "--all", "--must-use", path),
        (path, "--strict-borrows", "--json", "--must-use", "--all"),
    ]:
        assert check(compiler, *args, ok=False)["diagnostics"] == expected


def corpus(compiler):
    # Existing oguard examples and compiler suites. The opt-in failures
    # below all compile normally, even when a later read is skipped.
    examples = BOOT / "tools/oguard/examples"
    skipped = {
        examples / "conditional.oil": b"status",
        examples / "early.oil": b"second:",
        HERE.parent / "try/bindings.oil": b"quote: result",
        HERE.parent / "typed/pass/borrow.oil": b"state: result",
        HERE.parent / "parametric/pass/forwarding.oil": b"b: result<Next",
        HERE.parent / "parametric/pass/nested.oil": b"b: result<C",
    }
    paths = [BOOT / "oil.oil", BOOT / "result-fold.oil", HERE.parent / "try/bindings.oil",
             *examples.glob("*.oil")]
    for group in ("typed/pass", "parametric/pass", "typed-effects", "loop-control",
                  "option/pass", "match-guards/pass"):
        paths.extend((HERE.parent / group).glob("*.oil"))
    for path in paths:
        original = check(compiler, "--json", path)
        report = check(compiler, "--must-use", "--json", path, ok=path not in skipped)
        if path in skipped:
            issue, = report["diagnostics"]
            located(issue, path, path.read_bytes().index(skipped[path]))
        else:
            assert original == report, path


def compare_images(compiler, tmp, host, targets, images):
    src = BOOT / "tools/oguard/examples/handled.oil"
    for target in targets:
        groups = [((), ()), (("--must-use",), ()), ((), ("--must-use",)),
                  (("--must-use",), ("--strict-borrows",)), ((), ("--strict-borrows", "--must-use"))]
        for i, (before, after) in enumerate(groups):
            image = tmp / f"{host}-{target}-{i}"
            side = image.with_suffix(".map")
            args = [*before, "--map", side, *after]
            p = run(compiler, "build", *args, src, "-o", image, "--target", target)
            assert not p.stdout and not p.stderr, p
            data = image.read_bytes(), side.read_bytes()
            assert images.setdefault(target, data) == data, (host, target, args)
            if target == host and i == 1:
                assert run([*compiler[:-1], image]).stdout == b"failed\nsaved\n"


if __name__ == "__main__":
    if len(sys.argv) > 2 or not sys.platform.startswith("linux"):
        raise SystemExit("usage on Linux: verify.sh [COMPILERS_DIRECTORY]")
    runners, targets = hosts()
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        if len(sys.argv) == 2:
            compilers = Path(sys.argv[1])
        else:
            compilers = tmp
            native = next(host for host, runner in runners.items() if not runner)
            for target in targets:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil",
                      compilers / f"oil-{target}", target)
        images = {}
        for host, runner in runners.items():
            compiler = [*runner, compilers / f"oil-{host}"]
            bindings(compiler, tmp / "cases.oil")
            local_outcomes(compiler, tmp, host, targets)
            direct_tags(compiler, tmp, host, targets)
            enum_aliases(compiler, tmp / "aliases.oil")
            branches(compiler, tmp / "cases.oil")
            exit_summaries(compiler, tmp / "exits.oil")
            slots(compiler, tmp / "cases.oil")
            diagnostics(compiler, tmp, targets)
            combined(compiler, tmp / "combined.oil")
            corpus(compiler)
            compare_images(compiler, tmp, host, targets, images)
            print(f"{host} passed must-use diagnostics, call exits, 256 branch combinations, 96 local outcomes, slot limits, "
                  "192 enum outcomes, 128 alias cases, corpus and byte-identical builds with maps")
