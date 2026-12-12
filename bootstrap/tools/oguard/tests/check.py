"""Run checked programs through the actual Oil executables, including both CPU targets when available."""
from itertools import product
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys


directory, host, other, emulator, *sources = sys.argv[1:]
scratch = Path(directory).resolve()
tool = Path("tools/oguard")
driver = tool / "oguard"
seed = [Path(f"seeds/oil-linux-{host}")]
machines = [(host, [], seed)]
if emulator:
    machines.append((other, [emulator], [emulator, Path(f"seeds/oil-linux-{other}")]))


def run(command, data=b"", status=0):
    proc = subprocess.run(command, input=data, capture_output=True, timeout=20)
    assert proc.returncode == status, (command, proc.returncode, proc.stdout[:1200], proc.stderr[:500])
    return proc.stdout


def checked(paths, count, *, stdin=False):
    data = [Path(p).read_bytes() for p in paths]
    assert not stdin or len(data) == 1
    outputs = []
    for cpu, prefix, compiler in machines:
        report = json.loads(run([*compiler, "check", "--json", "--detail", *paths]))
        assert report["ok"] and not report["diagnostics"], paths
        command = [*prefix, scratch / cpu]
        outputs.append(run(command if stdin else [*command, *paths], data[0] if stdin else b"", int(count > 0)))
    assert outputs[0] == outputs[-1], paths
    report = json.loads(outputs[0])
    assert report["schema"] == "oil.guard.v1" and report["ok"] and report["passed"] == (count == 0)
    rows = report["diagnostics"]
    assert len(rows) == report["count"] == count, (paths, len(rows), rows[:5])
    assert report["tracked"] >= count
    base = 0
    assert len(report["files"]) == len(data)
    for path, source, info in zip(paths, data, report["files"]):
        assert info == {"path": None if stdin else str(path), "bytes": len(source), "start": base}
        base += len(source) + 1

    def text_at(loc):
        source = data[loc["file"]]
        pos, end = loc["byte"], loc["endByte"]
        assert 0 <= pos < end <= len(source)
        assert report["files"][loc["file"]]["start"] + pos == loc["combinedByte"]
        assert loc["line"] == source.count(b"\n", 0, pos) + 1
        assert loc["column"] == pos - source.rfind(b"\n", 0, pos)
        return source[pos:end].decode()

    previous = -1
    for row in rows:
        assert row["code"] == "unhandled-result" and text_at(row) == row["binding"]
        assert row["kind"] in {"local", "parameter", "accumulator"}
        assert previous < row["combinedByte"]
        previous = row["combinedByte"]
        assert text_at(row["owner"]).isidentifier()
        if row["firstUse"] is not None:
            assert text_at(row["firstUse"]) == row["binding"]
        kind = row["exit"]["kind"]
        assert kind in {"scope-end", "try", "process_exit", "break", "continue"}
        assert text_at(row["exit"]) == ("}" if kind == "scope-end" else kind)
    return report


def fixture(name, source, count):
    path = scratch / f"{name}.oil"
    path.write_text(source)
    return checked([path], count)


def examples():
    for name, expected, output in [
        ("conditional", [("status", "scope-end")], b"saved\n"),
        ("early", [("second", "try")], b"1\n"),
        ("handled", [], b"failed\nsaved\n"),
    ]:
        path = tool / "examples" / f"{name}.oil"
        report = checked([path], len(expected))
        assert [(d["binding"], d["exit"]["kind"]) for d in report["diagnostics"]] == expected
        assert all(d["firstUse"] for d in report["diagnostics"])
        for flags in ([], ["--must-use"]):
            assert json.loads(run([scratch / "olint", *flags, path]))["count"] == 0
        assert json.loads(run([driver, "--json", "--", path], status=int(bool(expected)))) == report
        for cpu, prefix, _ in machines:
            exe = scratch / f"{name}-{cpu}"
            run([*seed, "build", path, "-o", exe, "--target", f"linux-{cpu}"])
            assert run([*prefix, exe]) == output
    print("Three checked examples, lint comparison and runtime receipts passed")


def branches():
    # Independently enumerate both decisions. Each arm can fall through or
    # exit, with or without a use. A later read cannot rescue an earlier exit.
    actions = ["", "use(r)", "process_exit(0)", "use(r); process_exit(0)"]
    source = ["fn use(p:result)->unit{match p{ok(v){}err(e){}}}"]
    wanted = []
    for index, steps in enumerate(product(range(4), repeat=4)):
        name = f"r{index}"
        a, b, c, d = [actions[s].replace("(r)", f"({name})") for s in steps]
        source.append(f"fn case{index}({name}:result,x:bool,y:bool)->unit needs{{native}}{{"
                      f"if x{{{a}}}else{{{b}}};if y{{{c}}}else{{{d}}}}}")
        missing = False
        for first, second in product(steps[:2], steps[2:]):
            handled = False
            for step in (first, second):
                handled |= step in (1, 3)
                if step in (2, 3):
                    break
            missing |= not handled
        if missing:
            wanted.append(name)
    report = fixture("branches", "\n".join([*source, "fn main()->unit{}"]), len(wanted))
    assert [r["binding"] for r in report["diagnostics"]] == wanted
    print(f"256 branch programs matched explicit path enumeration ({len(wanted)} findings)")


def flow():
    header = """
record Pair(p:u64, q:u64);
enum Action { Skip(u64), Show(u64), Stop(u64) }
fn use(r:result)->unit{match r{ok(n){}err(e){}}}
fn valid(r:result)->bool{match r{ok(n){true}err(e){false}}}
fn later()->result{err(3)}
fn service(x:u64,b:bool)->result{if b{ok(x)}else{err(x)}}
fn again(x:u64,b:bool)->result{ok(x)}
"""
    # Expected tuples are (name, exit token, has a reachable use).
    end = ("p", "scope-end", True)
    exit_early = ("p", "process_exit", True)
    cases = [
        ("if b{use(p)}else{use(p)}", []),
        ("if b{use(p)};use(p)", []),
        ("if b{use(p);process_exit(1)};use(p)", []),
        ("if b{process_exit(1)};use(p)", [exit_early]),
        ("if b{process_exit(1)}else{process_exit(2)};use(p)", [("p", "process_exit", False)]),
        ("process_exit(1);let unseen=later();use(p)", [("p", "process_exit", False)]),
        ("if false{use(p)}", [("p", "scope-end", False)]),
        ("if true{use(p)}", []),
        ("if b{let r=later();if n==0{use(r)}};use(p)", [("r", "scope-end", True)]),
        ("if b{let r=later();use(r)}else{let r=later();};use(p)", [("r", "scope-end", False)]),
        ("let copy=((p));if b{use(copy)}", [("copy", "scope-end", True)]),
        ("let _discard_test=p;let _discard_why=later();", []),
        ("let ignored=p;let _discard_=later();let _discard__bad=later();",
         [(x, "scope-end", False) for x in ("ignored", "_discard_", "_discard__bad")]),
        ("match later(){err(e){use(p)}ok(v){}}", [end]),
        ("match later(){ok(v){use(p)}err(e){process_exit(1)}}", [exit_early]),
        ("match (if b{p}else{later()}){ok(v){}err(e){}}", [end]),
        ("match a{Action.Skip(x){}Action.Show(y){use(p)}Action.Stop(z){use(p)}}", [end]),
        ("match a{Action.Skip(x){use(p)}Action.Show(y){use(p)}Action.Stop(z){use(p)}}", []),
        ("let r=match later(){err(e){err(e)}ok(v){ok(v)}};use(p);", [("r", "scope-end", False)]),
        ("let r=if b{p}else{err(1)};use(r)", [end]),
        ("let r=if b{let z=try later();use(p);ok(z)}else{use(p);ok(1)};use(r)", [end]),
        ("let r=if b{let z=try later();ok(z)}else{err(1)};use(r);use(p)", []),
        ("let r=if b{let inner=p;let z=try later();use(inner);ok(z)}else{p};use(r)",
         [("inner", "try", True)]),
        ("let r=if b{let x=try ok(1);use(p);ok(x)}else{p};use(r)", []),
        ("let r=if b{let x=try err(1);use(p);ok(x)}else{p};use(r)", [end]),
        ("let r=if b{let x=try p;ok(x)}else{p};use(r)", []),
        ("if b&&valid(p){}", [end]),
        ("if b&&valid(p){}else{use(p)}", []),
        ("if !(b||valid(p)){}else{use(p)}", []),
        ("if b||valid(p)&&n==0{}", [end]),
        ("if false||valid(p){}", []),
        ("if false&&valid(p){}", [("p", "scope-end", False)]),
        ("for i in range(n){use(p)}", [end]),
        ("for i in range(2){use(p)}", []),
        ("for i in range(0){let unseen=later();use(p)}", [("p", "scope-end", False)]),
        ("for i in range(1){if b{break};use(p)}", [end]),
        ("for i in range(n){if b{continue};use(p)};use(p)", []),
        ("while b{use(p)}", [end]),
        ("while valid(p){break}", []),
        ("while true{if b{use(p);break}else{continue}}", []),
        ("while true{if b{break};use(p)}", [end]),
        ("for i in range(n){let r=later();if b{break};use(r)};use(p)", [("r", "break", True)]),
        ("while b{let r=later();if n==0{continue};use(r);break};use(p)", [("r", "continue", True)]),
        ("for i in range(n){let r=later();while b{break};use(r)};use(p)", []),
        ("let r=fold i in range(n) with acc=p{if b{acc}else{err(i)}};use(r)",
         [("acc", "scope-end", True)]),
        ("let r=fold i in range(n) with acc=p{let v=try acc;ok(v)};use(r)", []),
        ("let r=fold i in range(n) with acc=p{let v=try later();acc};use(r)", [("acc", "try", True)]),
        ("let r=run(and_then(defer(service,1),again),b);use(p);if b{use(r)}", [("r", "scope-end", True)]),
        ("let r:result<bool,bytes>=err(\"failed\");use(p);", [("r", "scope-end", False)]),
        ("let value=Pair(p:1,q:2);let x=value.p;", [("p", "scope-end", False)]),
        ("let break=use(p);break", []),
        ("let continue=b&&false;let r=p;if continue{}", [("r", "scope-end", False)]),
        ("let r=slice_put(packed_slice(0,1),0,256);if b{use(r)};use(p)", [("r", "scope-end", True)]),
    ]
    source = [header]
    expected = []
    for i, (body, rows) in enumerate(cases):
        source.append(f"fn case{i}(p:result,b:bool,n:u64,a:Action)->unit needs{{native}}{{{body}}}")
        expected.extend((f"case{i}", *row) for row in rows)
    program = "\n".join([*source, "fn main()->unit{}"])
    report = fixture("flow", program, len(expected))
    actual = []
    for row in report["diagnostics"]:
        owner = row["owner"]
        actual.append((program[owner["byte"]:owner["endByte"]], row["binding"], row["exit"]["kind"],
                       row["firstUse"] is not None))
        if row["binding"] == "acc":
            assert row["kind"] == "accumulator"
    assert actual == expected, (set(expected) - set(actual), set(actual) - set(expected))
    assert report["discards"] == 2
    print(f"{len(cases)} focused flow cases passed")


def current_flow():
    declarations = """
const Width:u64 = 3;
const Count:u64[1..=Width*8] = ((2 + Width * 2) / 2 - 3) % 2;
const Empty:u64 = (18446744073709551615 & Count ^ Count | 0);
record Pair<T>(p:T, q:T);
enum Event { A(bool), B(u64) }
fn use(r:result)->unit{match r{ok(v){}err(e){}}}
fn valid(r:result)->bool{match r{ok(v){true}err(e){false}}}
fn fetch(x:u64)->result{err(x)}
fn indirect(fetch:fn(u64)->u64, process_exit:fn(u64)->unit, after:result)->unit{
    let ordinary = fetch(1);
    process_exit(ordinary);
    let missed = err(2);
    use(after)
}
fn forward(f:fn(u64)->u64, g:fn(u64)->unit)->unit{indirect(f,g,fetch(2))}
fn read<T>(pair:Pair<T>, input:result<u64,bytes>)->result<u64,bytes>{input}
"""
    # Each case has its own parameter p. A guard's false paths affect
    # only later arms for the same variant, even when other tags intervene.
    pending = ("p", "scope-end", True)
    unused = ("p", "scope-end", False)
    cases = [
        ("for i in range(Count){use(p)}", []),
        ("for i in range(Empty){let dead=fetch(i);use(p)}", [unused]),
        ("let x:Pair<u64>=Pair(p:Count,q:Empty);let y=Pair(p:0,..x);", [unused]),
        ('let x:result<u64,bytes>=err("bad");let lost=read(Pair(1,2),x);use(p)',
         [("lost", "scope-end", False)]),
        ("match a{Event.A(x) if valid(p){} Event.B(y){use(p)} Event.A(z){}}", []),
        ("match a{Event.A(x) if valid(p){} Event.B(y){} Event.A(z){}}", [pending]),
        ("match a{Event.A(x) if x&&valid(p){} Event.B(y){use(p)} Event.A(z){}}", [pending]),
        ("match a{Event.A(x) if x||valid(p){use(p)} Event.B(y){use(p)} Event.A(z){}}", []),
        ("match a{Event.A(x) if true{use(p)} Event.A(z){let dead=fetch(2);} Event.B(y){use(p)}}", []),
        ("match a{Event.A(x) if false{use(p)} Event.B(y){} Event.A(z){}}", [unused]),
        ("let event=Event.A(true);match event{Event.A(x) if valid(p){} Event.B(y){} Event.A(z){}}", []),
        ("match Event.B(1){Event.A(x) if valid(p){} Event.B(y){} Event.A(z){}}", [unused]),
        ("match a{Event.A(x) if x{use(p)} Event.B(y){use(p)} Event.A(z) if valid(p){} Event.A(w){}}", []),
        ("match a{Event.A(x) if if x{process_exit(2);false}else{false}{} Event.A(z){use(p)} Event.B(y){use(p)}}",
         [("p", "process_exit", True)]),
        ("for i in range(1){let r=p;match a{Event.A(x) if if x{continue;false}else{false}{} "
         "Event.A(z){use(r)} Event.B(y){use(r)}}}", [("r", "continue", True)]),
        ("let r=match a{Event.A(x) if x{p} Event.B(y){p} Event.A(z){p}};", [("r", "scope-end", False)]),
        ("match o{none{}some(n){use(p)}}", [pending]),
        ("match o{some(n){use(p)}none{use(p)}}", []),
        ("let v:option<u64>=none;let w=v;match w{some(n){let dead=fetch(n);}none{use(p)}}", []),
        ("let v=some(1);match v{some(n){use(p)}none{let dead=fetch(1);}}", []),
        ("let none=o;match none{some(n){}none{use(p)}}", [pending]),
        ("let none=p;match o{some(n){}none{}}", [("none", "scope-end", False)]),
        ("let some=p;match some(1){some(n){}none{}}", [("some", "scope-end", False)]),
        ("let r=match o{none{err(2)}some(n){ok(n)}};use(p)", [("r", "scope-end", False)]),
        ("match a{Event.A(x) if match o{some(n){valid(p)}none{valid(p)}}{} "
         "Event.B(y){use(p)} Event.A(z){}}", []),
    ]
    source = [declarations]
    expected = [("indirect", "missed", "scope-end", False)]
    for index, (body, findings) in enumerate(cases):
        name = f"current{index}"
        source.append(f"fn {name}(p:result,a:Event,o:option<u64>)->unit needs{{native}}{{{body}}}")
        expected.extend((name, *finding) for finding in findings)
    program = "\n".join([*source, "fn main()->unit{}"])
    report = fixture("current-flow", program, len(expected))
    actual = [(program[row["owner"]["byte"]:row["owner"]["endByte"]], row["binding"],
               row["exit"]["kind"], row["firstUse"] is not None) for row in report["diagnostics"]]
    assert actual == expected, (set(expected) - set(actual), set(actual) - set(expected))
    stdin = checked([scratch / "current-flow.oil"], len(expected), stdin=True)
    assert json.loads(run([driver], program.encode(), 1)) == stdin
    print(f"{len(cases)} current syntax cases and callback shadowing passed")


def constant_ranges():
    # Reuse the compiler suite's independent Python arithmetic oracle.
    # Each XOR must be zero. A wrong value makes a dropped result reachable.
    program, output = run_path("tests/const/verify.py")["arithmetic"]()
    limits = [program.split("fn main", 1)[0]]
    loops = []
    for i, expected in enumerate(output.decode().splitlines()):
        limits.append(f"const Empty{i}:u64=R{i}^{expected};")
        loops.append(f"for j in range(Empty{i}){{let lost=ok(j);}};")
    limits.append("const One:u64=" + "(" * 512 + "1" + ")" * 512 + ";")
    loops.append("for k in range(One){let live=ok(k);}")
    report = fixture("constants", "\n".join([*limits, "fn main()->unit{", *loops, "}"]), 1)
    assert report["tracked"] == 1 and report["diagnostics"][0]["binding"] == "live"
    print(f"{len(loops) - 1} constant arithmetic cases and maximum grouping depth passed")


def bundles():
    # The producer is in a later file. Labels, string contents, function
    # identifiers and a callback of the same name are not binding uses.
    first = scratch / 'forward "input" ü.oil'
    second = scratch / "producer.oil"
    first.write_text("""fn f(b:bool)->unit needs{stdout}{
    let value = fetch(); // value
    print("é value"); if b { consume(value) }
}
fn main()->unit needs{stdout}{f(false)}
""")
    second.write_text("""fn fetch()->result<bool,bytes>{err("offline")}
fn consume(r:result<bool,bytes>)->unit{match r{ok(x){}err(e){}}}
fn incomplete(_discard_param:result)->unit{}
""")
    report = checked([first, second], 2)
    assert [(r["file"], r["binding"]) for r in report["diagnostics"]] == [(0, "value"), (1, "_discard_param")]
    assert json.loads(run([driver, first, second], status=1)) == report
    program = """fn service(n:u64,b:bool)->result{ok(n)}
fn again(n:u64,b:bool)->result{ok(n)}
fn main()->unit{
    let service=ok(1);let again=err(2);
    let _discard_plan=run(and_then(defer(service,0),again),true);
    let _discard_direct=service(1,false);
}"""
    report = fixture("callbacks", program, 2)
    assert [r["binding"] for r in report["diagnostics"]] == ["service", "again"]
    assert all(r["firstUse"] is None for r in report["diagnostics"])
    stdin = checked([scratch / "callbacks.oil"], 2, stdin=True)
    assert json.loads(run([driver], program.encode(), 1)) == stdin

    # Reader, type and invocation failures never masquerade as clean reports.
    for args, data, code in [
        (["--must-use"], b"", "unknown_option"),
        ([scratch / "missing.oil"], b"", "open"),
        ([], b" " * 2097153, "source_limit"),
    ]:
        error = json.loads(run([driver, *args], data, 2))
        assert not error["ok"] and error["error"]["code"] == code
    for data in (b"fn main()->unit{let x:result=1;}", b"fn main()->unit{",
                 b"use producer;fn main()->unit{}", b"fn main()->unit{}\x00"):
        error = json.loads(run([driver], data, 2))
        assert error["schema"] == "oil.check.v1" and not error["ok"] and error["diagnostics"]
    second.write_text("fn fetch()->result{wrong()}")
    error = json.loads(run([driver, first, second], status=2))
    assert not error["ok"] and error["diagnostics"][0]["file"] == "1", error
    assert json.loads(run([driver, "--help"]))["usage"].startswith("oguard ")
    print("Cross-file spans, labels, callbacks, stdin and checked driver errors passed")


def limits():
    bindings = "".join(f"let r{i}=ok({i});" for i in range(32))
    report = fixture("live", f"fn main()->unit{{{bindings}}}", 32)
    assert report["tracked"] == 32 and report["diagnostics"][-1]["binding"] == "r31"
    nested = "(" * 200 + "err(42)" + ")" * 200
    fixture("depth", f"fn main()->unit{{let r={nested};}}", 1)
    fixture("output", "\n".join(f"fn f{i}(unused:result)->unit{{}}" for i in range(400)) + "\nfn main()->unit{}", 400)
    # Deliberately malformed worker inputs test bounded rejection independently
    # of the driver's stricter compiler limits.
    for data, code in [
        (b"fn f()->unit{let p=" + b"(" * 2100 + b"ok(1)" + b")" * 2100 + b";}", "guard_depth_limit"),
        (b"fn f()->unit{" + b"let x=ok(1);" * 64 + b"}", "guard_binding_limit"),
        (b"fn f()->unit{(}", "mismatched_delimiter"),
        (b"fn f()->unit{let lost=new_builtin();}", "guard_unknown_call"),
        (b"const A:u64=B;", "guard_unknown_constant"),
        (b"fn f()->unit{match x{Unknown.A(n){}}}", "guard_unknown_enum"),
        (b"fn f()->unit{match x{other(n){}}}", "guard_unknown_pattern"),
        (b"fn f()->unit{match x{none if true{}}}", "guard_expected_variant"),
        (b";" * 524289, "token_limit"),
    ]:
        for cpu, prefix, _ in machines:
            error = json.loads(run([*prefix, scratch / cpu], data, 2))
            assert error["schema"] == "oil.index.v1" and error["error"]["code"] == code, error
    print("Live bindings, nesting, large JSON and reader limits passed")


def corpus():
    expected = {
        "tests/try/bindings.oil": [("quote", "scope-end")],
        "tests/typed/pass/borrow.oil": [("state", "try")],
        "tests/parametric/pass/forwarding.oil": [("b", "try")],
        "tests/parametric/pass/nested.oil": [("b", "scope-end")],
    }
    files = [Path(p) for p in ("oil.oil", "result-fold.oil", "bounds.oil", "tests/try/bindings.oil",
                               "tests/services/plan.oil")]
    for root in ("tests/typed/pass", "tests/parametric/pass", "tests/loop-control",
                 "tests/generic-records/pass", "tests/match-guards/pass", "tests/option/pass", "tests/callbacks"):
        files.extend(sorted(Path(root).glob("*.oil")))
    for path in files:
        wanted = expected.get(str(path), [])
        report = checked([path], len(wanted))
        assert [(r["binding"], r["exit"]["kind"]) for r in report["diagnostics"]] == wanted
    checked(sources, 0)
    print(f"{len(files) + 1} compiler, tool and fixture bundles passed on {len(machines)} CPU target(s)")


if __name__ == "__main__":
    examples()
    branches()
    flow()
    current_flow()
    constant_ranges()
    bundles()
    limits()
    corpus()
