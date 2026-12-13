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
rebuilt = [(cpu, prefix, [*prefix, scratch / f"current-{cpu}"]) for cpu, prefix, _ in machines]
current_driver = ["env", f"OIL={scratch}/current-{host}", driver]


def run(command, data=b"", status=0):
    proc = subprocess.run(command, input=data, capture_output=True, timeout=20)
    assert proc.returncode == status, (command, proc.returncode, proc.stdout[:1200], proc.stderr[:500])
    return proc.stdout


def checked(paths, count, *, stdin=False, targets=machines):
    data = [Path(p).read_bytes() for p in paths]
    assert not stdin or len(data) == 1
    outputs = []
    for cpu, prefix, compiler in targets:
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
        if kind == "call":
            assert text_at(row["exit"]) == row["exit"]["callee"]
        else:
            assert kind in {"scope-end", "try", "process_exit", "fault", "fault_status", "break", "continue"}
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
        ("match later(){err(e){use(p)}ok(v){}}", []),
        ("match later(){ok(v){use(p)}err(e){process_exit(1)}}", [("p", "process_exit", False)]),
        ("match (if b{p}else{later()}){ok(v){}err(e){}}", [end]),
        ("match a{Action.Skip(x){}Action.Show(y){use(p)}Action.Stop(z){use(p)}}", [end]),
        ("match a{Action.Skip(x){use(p)}Action.Show(y){use(p)}Action.Stop(z){use(p)}}", []),
        ("let r=match later(){err(e){err(e)}ok(v){ok(v)}};use(p);", [("r", "scope-end", False)]),
        ("let r=if b{p}else{err(1)};use(r)", [end]),
        ("let r=if b{let z=try later();use(p);ok(z)}else{use(p);ok(1)};use(r)", [end]),
        ("let r=if b{let z=try later();ok(z)}else{err(1)};use(r);use(p)", []),
        ("let r=if b{let inner=p;let z=try later();use(inner);ok(z)}else{p};use(r)",
         [("inner", "try", False)]),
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
        ('for i,v in bytes("ok"){if i==v{continue};use(p)};use(p)', []),
        ('for v in [1,2]{let r=later();if b{break};use(r)};use(p)', [("r", "break", True)]),
        ('for v in ""{use(p)}', [end]),
        ('let range=[1,2];for x in range{if x==2{break}};use(p)', []),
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
        ("let r=fold i in range(n) with acc=p{let v=try later();acc};use(r)", [("acc", "try", False)]),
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


def compare_native(name, source, expected, native=None, *, targets=machines):
    """Check binding bytes on each host, including deliberate differences."""
    path = scratch / f"{name}.oil"
    path.write_text(source)
    report = checked([path], len(expected), targets=targets)
    actual = [row["byte"] for row in report["diagnostics"]]
    assert actual == expected, (name, actual, expected)
    if native is None:
        native = expected
    for _, _, compiler in rebuilt:
        output = run([*compiler, "check", "--json", "--all", "--must-use", path], status=2 if native else 0)
        rows = json.loads(output)["diagnostics"]
        assert all(row["code"] == "discarded-result" for row in rows), rows
        assert [row["byte"] for row in rows] == native, (name, rows, native)
    return report


def marked_cases(name, header, cases, *, targets=machines):
    # @ marks an expected binding. Stay within the compiler's 32-report limit.
    assert len(cases) <= 32
    source = header
    offsets = []
    for case in cases:
        if "@" in case:
            offsets.append(len(source) + case.index("@"))
        source += case.replace("@", "") + "\n"
    return compare_native(name, source + "fn main()->unit{}", offsets, targets=targets)


def traced_paths(paths, suite, families):
    # Each B starts a fresh ticket. A read (R) in another iteration
    # cannot discharge this one. Use the execution suite's programs with
    # and without trace writes, checking every binding offset in each.
    total = drops = 0
    runs = [[], []]
    for family in families:
        probes = list(family())
        total += len(probes)
        size = 1 if any(c.status for c in probes) else 32
        for start in range(0, len(probes), size):
            batch = probes[start:start + size]
            marked = paths["program"](batch)
            missing = [any("R" not in visit for _, trace in c.samples for visit in trace.split("B")[1:])
                       for c in batch]
            drops += sum(missing)
            name = f"{suite}-{family.__name__}-{start}"
            for index, text in enumerate((marked, paths["untraced"](marked))):
                label = name if index == 0 else name + "-plain"
                places = paths["locations"](text, label)
                expected = [loc["byte"] for loc, drop in zip(places, missing, strict=True) if drop]
                source = text.replace("@", "")
                report = compare_native(label, source, expected)
                for row in report["diagnostics"]:
                    if row["exit"].get("callee") == "run":
                        assert row["exit"]["byte"] == source.index("run(", row["byte"])
                        runs[index].append(row["firstUse"] is not None)
    assert runs[0] == runs[1], runs
    print(f"{total} {suite} bodies matched --must-use with and without tracing, {drops} drops")
    return runs[0]


def result_paths():
    paths = run_path("tests/result-paths/verify.py")
    runs = traced_paths(paths, "result-paths", paths["FAMILIES"])
    # stopService never returns. The two conditional steps can be
    # bypassed because the compiler treats choose's service as unknown.
    assert runs == [False, True, True], runs

    folds = run_path("tests/fold-truth/folds.py")
    traced_paths(paths, "fold-truth", [folds[name] for name in ("matrix", "transfers", "exits")])

    indices = run_path("tests/index-reads/verify.py")
    cases = list(indices["cases"]())
    drops = 0
    for i, (marked, _, _) in enumerate(cases):
        expected = [marked.index("@")] if "@" in marked else []
        compare_native(f"index-{i}", marked.replace("@", ""), expected)
        drops += len(expected)
    print(f"{len(cases)} index-reads programs matched --must-use, {drops} drops")


def loop_evidence():
    header = """const Last:u64=1;
const Count:u64=Last+1;
fn use(r:result)->unit{match r{ok(v){}err(e){}}}
"""
    cases = [
        "fn alias(p:result,n:u8[Count..=3])->unit{let size=n;let copy=size;"
        "for i in range(copy){if Last==i{use(p)}}}",
        "fn bounded(p:result,n:u8[Last..=Last])->unit{let size=n;"
        "if !(fold i in range(size) with b=true{!b}){use(p)}}",
        "fn falseSeed(@p:result)->unit{let x=fold i in range(Count) with b=false{b};if x{use(p)}}",
        "fn flipped(@p:result)->unit{for i in range(Count){if i==Last{"
        "let x=fold j in range(Last) with b=true{!b};if x{use(p)}}}}",
        "fn skipped(@p:result)->unit{let x=fold i in range(Count) with b=false{b};"
        "for j in range(Count){if !x{break};if j==Last{use(p)}}}",
        "fn possible(@p:result,n:u8[1..=Count])->unit{for i in range(n){if i==Last{use(p)}}}",
        "fn fresh(p:result)->unit{for i in range(Count){let @copy=p;if i==Last{use(copy)}}}",
        "fn early(@p:result)->unit needs{native}{for i in range(Count){"
        "if i==Last{use(p)};if i==0{process_exit(23)}}}",
    ]
    rows = marked_cases("loop-evidence", header, cases)["diagnostics"]
    assert [(row["exit"]["kind"], row["firstUse"] is not None) for row in rows] == [
        ("scope-end", False), ("scope-end", False), ("scope-end", False),
        ("scope-end", True), ("scope-end", True), ("process_exit", True)]


def call_summaries():
    header = """
fn use(r:result)->unit{match r{ok(n){}err(e){}}}
fn valid(r:result)->bool{match r{ok(n){true}err(e){false}}}
fn check(code:u64,b:bool,last:bool)->unit needs{native}{if b{process_exit(code)}}
fn bail(v:option<u64>)->unit needs{native}{match v{some(n){}none{process_exit(9)}}}
fn wrap(v:option<u64>)->option<u64>{v}
fn reverse(b:bool)->unit needs{native}{check(1,!b,true)}
fn stop(r:result)->result needs{native}{let n=try r;process_exit(n);ok(n)}
fn abort()->bool needs{native}{let x=fault("bad",0);true}
"""
    cases = [
        "fn prior(r:result)->unit needs{native}{check(1,true,valid(r))}",
        "fn later(@r:result)->unit needs{native}{check(1,true,valid(ok(1)));use(r)}",
        "fn split(r:result,b:bool)->unit needs{native}{check(1,if b{use(r);true}else{false},false);use(r)}",
        "fn missed(@r:result,b:bool)->unit needs{native}{check(1,if b{true}else{use(r);false},false);use(r)}",
        "fn nested(@r:result)->unit needs{native}{check(1,true,abort());use(r)}",
        "fn skipped(r:result)->unit needs{native}{check(1,false,false&&abort());use(r)}",
        "fn positive(r:result)->result needs{native}{reverse(true);r}",
        "fn negative(@r:result)->result needs{native}{reverse(false);r}",
        "fn someValue(r:result)->result needs{native}{bail(wrap(some(7)));r}",
        "fn noValue(@r:result)->result needs{native}{bail(wrap(none));r}",
        "fn failed(r:result)->result needs{native}{use(stop(err(7)));r}",
        "fn passed(@r:result)->result needs{native}{use(stop(ok(7)));r}",
        # No path from the helper reaches the binding in this initializer.
        "fn dead()->unit needs{native}{let unused=stop(ok(3));}",
        "fn live(x:result)->unit needs{native}{let @unused=stop(x);}",
        # Contextual names must not create fictitious call cycles.
        "fn body()->unit{if (true){};while (false){};for i in range(1){}}",
        "fn if()->unit{body()}",
        "fn while()->unit{body()}",
        "fn range()->unit{body()}",
        "fn propagate()->result{let n=try (err(1));ok(n)}",
        "fn try()->result{propagate()}",
    ]
    report = marked_cases("call-arguments", header, cases)
    assert [(row["exit"].get("callee"), bool(row["firstUse"])) for row in report["diagnostics"]] == [
        ("check", False), ("check", True), ("abort", False), ("reverse", False),
        ("bail", False), ("stop", False), (None, False)]
    print("Argument order, nested calls, reachable bindings and contextual names matched --must-use")


def compare_locations(compiler, paths, rows):
    out = run([*compiler, "check", "--json", "--all", "--must-use", *paths], status=2 if rows else 0)
    for issue, row in zip(json.loads(out)["diagnostics"], rows, strict=True):
        assert issue["file"] == str(paths[row["file"]]) and issue["code"] == "discarded-result"
        assert all(issue[k] == row[k] for k in ("byte", "combinedByte", "line", "column")), (issue, row)


def native_arrays():
    # Check the public driver and compare locations with the very same
    # seed used to check the input, in addition to the rebuilt compiler.
    def compare_seed(path, report):
        rows = report["diagnostics"]
        assert json.loads(run([driver, path], status=int(bool(rows)))) == report
        for _, _, compiler in machines:
            compare_locations(compiler, [path], rows)

    for path in (Path("tests/native-arrays/window.oil"), Path("tests/array-with/copy.oil")):
        report = checked([path], 0)
        assert report["tracked"] == report["discards"] == 0
        compare_seed(path, report)

    header = """const N:u64=2;
fn read(r:result)->u64{match r{ok(v){v}err(e){e}}}
fn pick(a:[u64;N],b:[u64;N])->u64{a[0]}
fn gate(stop:bool)->u64 needs{native}{if stop{process_exit(23)};7}
"""
    # Neither the projected slot nor the overwritten slot determines
    # which operands execute. A possible exit still permits a later read.
    forms = [
        "[%s,%s,][0]",
        "pick([0,%s],[%s,0])",
        "array_with([%s,0],(N-2),%s,)[1]",
        "array_with([0,1],0,[%s,%s][0])[1]",
    ]
    steps = [
        ("read(ticket)", "gate(true)", None),
        ("gate(false)", "read(ticket)", None),
        ("gate(true)", "read(ticket)", ("gate", False)),
        ("gate(b)", "read(ticket)", ("gate", True)),
        ("0", "gate(true)", ("gate", False)),
        ("0", "1", ("scope-end", False)),
    ]
    cases, expected = [], []
    for form, (first, second, drop) in product(forms, steps):
        if drop:
            expected.append(drop)
        cases.append(f"fn order{len(cases)}({'@' if drop else ''}ticket:result,b:bool)->u64 needs{{native}}"
                     "{" + form % (first, second) + "}")
    report = marked_cases("array-order", header, cases)
    assert report["tracked"] == len(cases) + 1  # read's parameter
    assert [(r["exit"].get("callee", r["exit"]["kind"]), bool(r["firstUse"]))
            for r in report["diagnostics"]] == expected
    compare_seed(scratch / "array-order.oil", report)

    branches = [
        "fn choose(b:bool,@ticket:result)->u64{(if b{[0,read(ticket)]}else{[0,0]})[0]}",
        "fn used(ticket:result)->u64{[0,match ticket{ok(v){v}err(e){e}},][0]}",
        "fn local(b:bool)->u64{[if b{let @ticket=ok(0);1}else{0},0][1]}",
        "fn update(b:bool)->u64{array_with([0,0],0,match some(b){some(x){let @ticket=ok(2);1}none{0}})[1]}",
        "fn dead()->u64 needs{native}{[gate(true),if true{let ticket=ok(1);2}else{3}][0]}",
        "fn consumed(b:bool)->u64{array_with([1],0,if b{let ticket=ok(2);read(ticket)}else{0})[0]}",
        "fn discard()->u64{[if true{let _discard_ticket=ok(1);2}else{3}][0]}",
        "fn forward(@ticket:result)->u64 needs{native}{[row()[0],read(ticket)][0]}",
        "fn row()->[u64;N] needs{native}{[1,gate(true)]}",
        "fn skip(ticket:result)->u64 needs{native}{array_with(if false{row()}else{[1,0]},0,read(ticket))[1]}",
        "fn split(b:bool,@ticket:result)->u64 needs{native}{"
        "array_with(if b{row()}else{[1,0]},0,read(ticket))[1]}",
        "fn bind()->unit{let @ticket=issue([0,1]);}",
        "fn issue(row:[u64;N])->result{ok(row[0])}",
        "fn callback(array_with:fn(u64)->u64,ticket:result)->u64{[array_with(read(ticket))][0]}",
        "fn alias(@array_with:result)->u64{array_with([1],0,0)[0]}",
        "fn folded(ticket:result)->u64{let x=fold i in range(2) with a=[0]{array_with(a,0,read(ticket))};x[0]}",
        "fn empty(@ticket:result)->u64{let x=fold i in range(0) with a=[0]{array_with(a,0,read(ticket))};x[0]}",
    ]
    report = marked_cases("array-flow", header, branches)
    assert (report["tracked"], report["discards"]) == (14, 1)
    assert [(r["exit"].get("callee"), bool(r["firstUse"])) for r in report["diagnostics"]] == [
        (None, True), (None, False), (None, False), ("row", False),
        ("row", True), (None, False), (None, False), (None, False)]
    compare_seed(scratch / "array-flow.oil", report)

    # A forward declaration wins over the operation. Evaluate the second
    # argument as an ordinary expression and track the returned result.
    report = marked_cases("array-name", header, [
        "fn f(ticket:result)->unit{let @lost=array_with([0],read(ticket),1);}",
        "fn array_with(a:[u64;1],i:u64,v:u64)->result{ok(i)}",
    ])
    compare_seed(scratch / "array-name.oil", report)

    # Both analyses leave projected u64 bounds unknown. Some of these
    # loops always execute, others are empty despite a final operand of 1.
    limits = ["[1][0]", "[0,1][0]", "array_with([0],0,1)[0]", "array_with([0,0],1,1)[0]"]
    report = marked_cases("array-bounds", header, [
        f"fn bound{i}(@ticket:result)->unit{{for j in range({limit}){{let n=read(ticket);}}}}"
        for i, limit in enumerate(limits)
    ])
    assert all(r["firstUse"] for r in report["diagnostics"])
    compare_seed(scratch / "array-bounds.oil", report)
    print(f"Native array examples, {len(cases)} evaluation orders, branches, names and conservative bounds passed")


ARRAY_HEADER = """fn read(r:result)->u64{match r{ok(v){v}err(e){e}}}
fn use(r:result)->unit{match r{ok(v){}err(e){}}}
fn gate(stop:bool)->u64 needs{native}{if stop{process_exit(23)};0}
"""


def checked_reads():
    header = ARRAY_HEADER + "fn forward(r:result)->result{r}\n"
    cases = [
        "fn lost(i:u64)->unit{let @value:result<u64,u64>=array_get([1,2],i);}",
        "fn copy(i:u64)->unit{let r=array_get([1],i);let @alias=((r));}",
        "fn branch(i:u64,b:bool)->unit{let @r=array_get([1],i);if b{use(r)}}",
        "fn nested(a:[u64;2],i:u64)->result{array_get(a,read(array_get(a,i)),)}",
        "fn handled(i:u64)->u64{let r=array_get([1],i);read(r)}",
        "fn discard()->unit{let _discard_probe=array_get([1],18446744073709551615);}",
        "fn dead()->unit needs{native}{let r=array_get([1],gate(true));}",
        "fn live(b:bool)->unit needs{native}{let @r=array_get([1],gate(b));}",
        "fn init(i:u64)->result{fold j in range(2) with @acc=array_get([1],i){array_get([1],j)}}",
        "fn foldRead(i:u64)->result{fold j in range(2) with acc=array_get([1],i){array_get([j],read(acc))}}",
        "fn zero(i:u64)->unit{let @r=fold j in range(0) with acc=array_get([1],i){acc};}",
        # Even known hits and misses leave both outcomes possible.
        "fn hit(@p:result)->unit{match array_get([1],0){ok(n){use(p)}err(e){}}}",
        "fn miss(@p:result)->unit{let r=array_get([1],1);match r{ok(n){}err(e){use(p)}}}",
        "fn early(@p:result)->result{let n=try array_get([1],0);p}",
        "fn before(p:result)->result{let n=try array_get([1],read(p));ok(n)}",
        "fn bypass(p:result,b:bool)->result{let n=try if b{array_get([read(p)],0)}else{ok(1)};p}",
        "fn skipped(@p:result,b:bool)->result{let n=try if b{array_get([1],0)}else{ok(read(p))};p}",
        "fn known(p:result)->result{let r=if false{array_get([1],0)}else{ok(0)};let n=try r;p}",
        "fn mixed(@p:result,b:bool)->result{let r=if b{array_get([1],0)}else{ok(0)};let n=try r;p}",
        "fn index(@p:result,b:bool)->result{array_get([0],if b{read(p)}else{0})}",
        "fn local(@array_get:result)->result{array_get([1],0)}",
        "fn indirect(array_get:fn(u64)->u64,p:result)->unit{let x=array_get(read(p));}",
    ]
    report = marked_cases("get-bindings", header, cases, targets=rebuilt)
    assert report["discards"] == 1
    assert [(r["binding"], r["exit"]["kind"], bool(r["firstUse"])) for r in report["diagnostics"]] == [
        ("value", "scope-end", False), ("alias", "scope-end", False), ("r", "scope-end", True),
        ("r", "scope-end", False), ("acc", "scope-end", False), ("r", "scope-end", False),
        ("p", "scope-end", True), ("p", "scope-end", True), ("p", "try", True),
        ("p", "try", True), ("p", "try", True), ("p", "scope-end", True), ("array_get", "scope-end", False)]
    assert report["diagnostics"][4]["kind"] == "accumulator"
    assert json.loads(run([*current_driver, scratch / "get-bindings.oil"], status=1)) == report
    invalid = b"fn main()->unit{let r=array_get([1],true);}"
    error = json.loads(run(current_driver, invalid, 2))
    assert error["schema"] == "oil.check.v1" and not error["ok"]
    assert error["diagnostics"][0]["byte"] == invalid.index(b"true")

    # The indexed arm can reach either tag. The other arm reaches just
    # its constructor. A forwarding call must preserve these two masks.
    tags = []
    values = ("i", "read(p)")
    bodies = ("", "use(p)")
    for fallback, index, other_arm, ok, err in product(("ok", "err"), values, values, bodies, bodies):
        indexed_drop = index == "i" and not (ok and err)
        fallback_drop = other_arm == "i" and not (ok if fallback == "ok" else err)
        choice = f"if b{{array_get([1],{index})}}else{{{fallback}({other_arm})}}"
        tags.append(f"fn tag{len(tags)}({'@' if indexed_drop or fallback_drop else ''}p:result,b:bool,i:u64)->unit"
                    f"{{match forward({choice}){{ok(n){{{ok}}}err(e){{{err}}}}}}}")
    marked_cases("get-tags", header, tags, targets=rebuilt)
    print(f"{len(cases)} array_get bindings and {len(tags)} conditional tags matched --must-use")
    checked_array_orders("array_get", "array_get(array_with([0,{}],1,{}),{},)")
    checked_array_names("array_get", "array_get([0],i)")


def checked_updates():
    header = "const N:u64=1;\n" + ARRAY_HEADER + "fn forward(r:result<[u64;N],u64>)->result<[u64;1],u64>{r}\n"
    # A result is one obligation at any width. A matched or tried array
    # introduces none, including at the eight-word result limit.
    widths = [
        f"fn lost{n}(a:[u64;{n}],i:u64)->unit{{let @r:result<[u64;{n}],u64>=array_set(a,i,42);}}"
        for n in range(1, 8)
    ]
    report = marked_cases("set-widths", "", widths, targets=rebuilt)
    assert report["tracked"] == len(widths)
    cases = [
        "fn copy(i:u64)->unit{let r=array_set([1],i,2);let @alias=forward((r));}",
        "fn branch(i:u64,b:bool)->unit{let @r=array_set([1],i,2);if b{match r{ok(a){}err(e){}}}}",
        "fn unused(@r:result<[u64;N],u64>)->unit{}",
        "fn nested(i:u64)->result{let a=try forward(array_set([1],i,2));array_get(a,i)}",
        "fn full(r:result<[u64;7],u64>,a:[u64;8],i:u64)->result{let b=try r;array_get(a,wrap_add(b[0],i))}",
        "fn init(i:u64)->result<[u64;1],u64>{fold j in range(2) with @acc=array_set([1],i,2){array_set([j],i,3)}}",
        "fn step(i:u64)->result<[u64;1],u64>{fold j in range(2) with acc=array_set([1],i,2){"
        "let a=try acc;array_set(a,i,j)}}",
        # Literal indices leave both tags possible, but the replacement
        # always runs before either arm, even on a known miss.
        "fn hit(@p:result)->unit{match array_set([1],0,2){ok(a){use(p)}err(e){}}}",
        "fn miss(@p:result)->unit{match array_set([1],1,2){ok(a){}err(e){use(p)}}}",
        "fn before(p:result)->result{let a=try array_set([1],18446744073709551615,read(p));ok(a[0])}",
        "fn early(@p:result)->result{let a=try forward(array_set([1],0,2));p}",
        "fn covered(p:result,b:bool)->result{let a=try forward(if b{array_set([1],0,read(p))}else{ok([1])});p}",
        "fn skipped(@p:result,b:bool)->result{let a=try forward(if b{array_set([1],0,2)}else{ok([read(p)])});p}",
        "fn dead()->unit needs{native}{let r=array_set([1],1,gate(true));}",
        "fn live(b:bool)->unit needs{native}{let @r=array_set([1],1,gate(b));}",
        "fn local(@array_set:result)->unit{let _discard_probe=array_set([1],0,2);}",
        "fn indirect(array_set:fn(u64)->u64,p:result)->unit{let x=array_set(read(p));}",
    ]
    report = marked_cases("set-bindings", header, cases, targets=rebuilt)
    assert (report["tracked"], report["discards"]) == (19, 1)
    assert [(r["binding"], r["exit"]["kind"], bool(r["firstUse"])) for r in report["diagnostics"]] == [
        ("alias", "scope-end", False), ("r", "scope-end", True), ("r", "scope-end", False),
        ("acc", "scope-end", False), ("p", "scope-end", True), ("p", "scope-end", True),
        ("p", "try", True), ("p", "try", True), ("r", "scope-end", False), ("array_set", "scope-end", False)]
    assert report["diagnostics"][2]["kind"] == "parameter"
    assert report["diagnostics"][3]["kind"] == "accumulator"
    assert json.loads(run([*current_driver, scratch / "set-bindings.oil"], status=1)) == report
    print(f"{len(widths)} array_set widths and {len(cases)} result paths matched --must-use")
    checked_array_orders("array_set", "array_set([{},0],{},{},)")
    checked_array_names("array_set", "array_set([0],i,42)")
    # This ordinary three-argument helper accepts an eight-word receiver.
    marked_cases("set-scalar", ARRAY_HEADER, [
        "fn custom(p:result)->unit{let n=array_set([1,2,3,4,5,6,7,8],0,read(p));}",
        "fn array_set(a:[u64;8],i:u64,x:u64)->u64{x}",
    ], targets=rebuilt)


def checked_update_errors():
    # Pass compiler failures through the public driver. Even a replacement
    # at an out-of-bounds index requires the effects of its expression.
    invalid = [
        "fn main()->unit{let r=array_set(@[0,1,2,3,4,5,6,7],0,1);}",
        "fn main()->unit{let r=array_set([@false],0,1);}",
        "fn main()->unit{let r=array_set([0],@true,1);}",
        "fn main()->unit{let r=array_set([0],1,@false);}",
        "fn main()->unit{let r:result<[u64;2],u64>=array_set([0],0,1)@;}",
        "fn f(r:result<@[u64;8],u64>)->unit{}fn main()->unit{}",
        "fn f(r:result<@[u64;1],bool>)->unit{}fn main()->unit{}",
        "fn f(r:result<u64,@[u64;1]>)->unit{}fn main()->unit{}",
        "fn f(r:result<[u64;7],u64>,a:[u64;8],i:[u64;2])->unit@{}fn main()->unit{}",
        "fn main()->unit{let r=array_set([@cell(0)],1,0);}",
        "fn main()->unit{let r=array_set([0],@cell(0),1);}",
        "fn main()->unit{let r=array_set([0],1,@cell(0));}",
    ]
    for source in invalid:
        error = json.loads(run(current_driver, source.replace("@", "").encode(), 2))
        assert error["schema"] == "oil.check.v1" and not error["ok"]
        issue, = error["diagnostics"]
        assert issue["code"] == ("effect" if "cell(" in source else "check"), issue
        assert issue["file"] == "0" and issue["byte"] == source.index("@"), issue
    print(f"{len(invalid)} array_set type, width and effect rejections passed through the driver")


def checked_array_orders(op, expression):
    # The three expressions run in source order. A conditional
    # exit leaves a later read reachable. A definite exit suppresses it
    # and prevents the discard binding from coming into scope.
    orders = list(product(("0", "read(p)", "gate(b)", "gate(true)"), repeat=3))
    for start in range(0, len(orders), 32):
        batch, expected = [], []
        discards = 0
        for steps in orders[start:start + 32]:
            drop = next((s for s in steps if s != "0"), "0") != "read(p)"
            if drop:
                reachable = steps[:steps.index("gate(true)")] if "gate(true)" in steps else steps
                expected.append(("gate" if any(s.startswith("gate") for s in steps) else None,
                                 "read(p)" in reachable))
            discards += "gate(true)" not in steps
            batch.append(f"fn order{len(batch)}({'@' if drop else ''}p:result,b:bool)->unit needs{{native}}{{"
                         f"let _discard_test={expression.format(*steps)};}}")
        name = f"{op}-order-{start}"
        report = marked_cases(name, ARRAY_HEADER, batch, targets=rebuilt)
        assert report["discards"] == discards
        assert [(r["exit"].get("callee"), bool(r["firstUse"])) for r in report["diagnostics"]] == expected
        source = (scratch / f"{name}.oil").read_text()
        for row in report["diagnostics"]:
            if row["exit"]["kind"] == "call":
                assert row["exit"]["byte"] == source.index("gate(", row["byte"])
            if row["firstUse"]:
                assert row["firstUse"]["byte"] == source.index("read(p)", row["byte"]) + len("read(")
    print(f"{len(orders)} {op} evaluation orders matched --must-use")


def checked_array_names(op, expression):
    # A forward declaration can return a known tag. A pure callback
    # parameter shadows even that declaration.
    marked_cases(f"{op}-name", "", [
        f"fn hit(p:result)->result{{let n=try {op}(true);p}}",
        f"fn miss(@p:result)->result{{let n=try {op}(false);p}}",
        f"fn indirect({op}:fn(u64)->u64)->unit{{let n={op}(1);}}",
        f"fn {op}(b:bool)->result{{if b{{ok(1)}}else{{err(0)}}}}",
    ], targets=rebuilt)

    # Only the first file sees the scalar helper. The other must still
    # track the compiler operation, regardless of declaration order.
    local, lookup = scratch / f"{op}-private.oil", scratch / f"{op}-lookup.oil"
    local.write_text(f"fn custom(p:result)->result needs{{native}}{{let n={op}(true);p}}\n"
                     f"fn scalar()->unit needs{{native}}{{let n={op}(false);}}\n"
                     f"private fn {op}(stop:bool)->u64 needs{{native}}{{if stop{{process_exit(23)}};0}}\n")
    lookup.write_text(f"fn dropped(i:u64)->unit{{let lost={expression};}}\nfn main()->unit{{}}\n")
    for paths in ([local, lookup], [lookup, local]):
        report = checked(paths, 2, targets=rebuilt)
        assert report["tracked"] == 2
        rows = report["diagnostics"]
        assert [(paths[r["file"]], r["binding"], r["exit"].get("callee")) for r in rows] == [
            (path, "p", op) if path == local else (path, "lost", None) for path in paths]
        assert all(r["firstUse"] is None for r in rows)
        for _, _, compiler in rebuilt:
            compare_locations(compiler, paths, rows)
        assert json.loads(run([*current_driver, *paths], status=1)) == report
    print(f"{op} shadowing and private calls in both file orders passed")


def checked_array_trace(op, source, expected):
    trace = scratch / f"{op}-trace.oil"
    trace.write_text('fn mark(label:bytes,n:u64)->u64 needs{stdout}{write(label);n}\n' + source)
    report = checked([trace], 0, targets=rebuilt)
    assert report["tracked"] == 1 and json.loads(run([*current_driver, trace])) == report
    for cpu, prefix, compiler in rebuilt:
        image = scratch / f"{op}-trace-{cpu}"
        run([*compiler, "build", "--must-use", "--strict-borrows", trace, "-o", image, "--target", f"linux-{cpu}"])
        assert run([*prefix, image]) == expected
    print(f"{op} hit and miss traces passed")


def checked_array_traces():
    checked_array_trace("array_get", """fn probe(i:u64)->unit needs{stdout}{
    let r=array_get(array_with([mark("A",10),mark("B",20)],1,mark("R",42)),mark("I",i));
    match r{ok(n){write("K");write(n)}err(e){write("E");write(e)}}
}
fn main()->unit needs{stdout}{probe(1);probe(2)}
""", b"ABRIK42ABRIE2")
    checked_array_trace("array_set", """fn receiver(a:[u64;7])->[u64;7] needs{stdout}{write("A");a}
private fn update(a:[u64;7],i:u64)->result<[u64;7],u64> needs{stdout}{
    let next=try array_set(receiver(a),mark("I",i),mark("V",42));
    ok(next)
}
fn probe(i:u64)->unit needs{stdout}{
    let a=[1,2,3,4,5,6,7];
    let r=update(a,i);
    match r{ok(b){write("K");write(b[0]);write(b[6])}err(e){write("E");write(e)}};
    write("O");write(a[6])
}
fn main()->unit needs{stdout}{probe(6);probe(18446744073709551615)}
""", b"AIVK142O7AIVE18446744073709551615O7")


def option_paths(display, payload):
    # Read the ticket on every subset of the three paths. Only the last
    # combination covers all three. Exercise both orders of the inner arms.
    for some, none, error in product(("", "read(ticket)"), repeat=3):
        body = f"""match relay(source){{
        ok(x){{let alias=(x);match alias{{
            none{{write("N");{none}}}
            some(v){{write("S");write({display});{some}}}
        }}}}
        err(e){{write("E");write(e);{error}}}
    }};"""
        traces = [f"B{tag}{'R' if use else ''}=0" for tag, use in
                  (("S" + payload, some), ("N", none), ("E23", error))]
        yield body, traces, "scope-end", 0

    # Both successes continue, including ok(none). Only err skips a
    # later read, either by returning from this block or exiting in gate.
    for before, after in (("", "read(ticket);"), ("read(ticket);", "")):
        start = "BR" if before else "B"
        end = "R=0" if after else "=0"
        body = f"""{before}let x=try relay(source);
    match x{{some(v){{write("S");write({display})}}none{{write("N")}}}};
    {after}"""
        yield body, [start + "S" + payload + end, start + "N" + end, start + "!23"], "try", 0
        yield before + "gate(relay(source));" + after, ["BR=0", "BR=0", start + "X"], "call", 23


def option_bindings(item, pair, value, header):
    # A known outer tag survives copies and forwarding calls. As with
    # --must-use, extracting the option leaves its own tag unknown.
    cases = [
        "fn unused(@r:PAIR)->unit{}",
        "fn lost()->unit{let @local:PAIR=ok(none);}",
        "fn ignored(@option:result)->unit{let _discard_empty:PAIR=ok(none);}",
        "fn alias(r:PAIR)->unit{let @copy=relay((r));}",
        "fn empty(p:PAIR)->PAIR needs{native,stdout}{let a:PAIR=ok(none);let b=((a));gate(relay(b));p}",
        "fn stopped(@p:PAIR)->PAIR needs{native,stdout}{let a:PAIR=err(23);gate(relay(a));p}",
        "fn success(p:PAIR)->PAIR{let r:PAIR = ok(none);let x=try relay(r);p}",
        "fn failure(@p:PAIR)->PAIR{let r:PAIR=err(1);let x=try relay(r);p}",
        "fn nested(p:PAIR,r:PAIR)->PAIR{let part:PAIR=if true{let x=try relay(r);ok(x)}else{err(1)};"
        "match part{ok(a){p}err(e){p}}}",
        "fn someOnly(@p:PAIR)->PAIR{let r:PAIR=ok(some(VALUE));let x=try r;"
        "match x{some(v){p}none{err(1)}}}",
        "fn noneOnly(@p:PAIR)->PAIR{let r:PAIR=ok(none);match r{err(e){p}"
        "ok(x){match x{none{p}some(v){err(1)}}}}}",
    ]
    name = f"option-bindings-{item}"
    report = marked_cases(name, header, [s.replace("PAIR", pair).replace("VALUE", value) for s in cases],
                          targets=rebuilt)
    assert report["discards"] == 1
    assert [(r["binding"], r["exit"]["kind"], bool(r["firstUse"])) for r in report["diagnostics"]] == [
        ("r", "scope-end", False), ("local", "scope-end", False), ("option", "scope-end", False),
        ("copy", "scope-end", False), ("p", "call", False), ("p", "try", False),
        ("p", "scope-end", True), ("p", "scope-end", True)]
    assert json.loads(run([*current_driver, scratch / f"{name}.oil"], status=1)) == report


def checked_option_results():
    for item, value, display, payload in [
        ("u64", "18446744073709551615", "v", "18446744073709551615"),
        ("bool", "false", 'if v{"1"}else{"0"}', "0"),
        ("bytes", '"oil"', "v", "oil"),
    ]:
        pair = f"result<option<{item}>,u64>"
        header = """fn relay(r:PAIR)->PAIR{let x=try r;ok(x)}
fn read(r:PAIR)->unit needs{stdout}{match r{ok(x){}err(e){}};write("R")}
fn gate(r:PAIR)->unit needs{native,stdout}{match r{err(e){write("X");process_exit(e)}ok(x){}}}
fn show(r:result)->unit needs{stdout}{match r{ok(v){write("=");print(v)}err(e){write("!");print(e)}}}
""".replace("PAIR", pair)
        option_bindings(item, pair, value, header)
        for index, (body, expected, exit_kind, status) in enumerate(option_paths(display, payload)):
            path = scratch / f"option-{item}-{index}.oil"
            source = header + f"""fn probe(r:{pair})->result needs{{native,stdout}}{{
    let source:{pair}=relay(r);
    let ticket=((source));
    write("B");
    {body}
    ok(0)
}}
fn main()->unit needs{{native,stdout}}{{
    show(probe(ok(some({value}))));
    show(probe(ok(none)));
    show(probe(err(23)))
}}
"""
            path.write_text(source)
            # Run even the programs rejected by --must-use. Each B starts
            # a distinct binding and only read(ticket) can emit its R.
            for cpu, prefix, compiler in rebuilt:
                image = scratch / f"{path.stem}-{cpu}"
                run([*compiler, "build", "--strict-borrows", path, "-o", image, "--target", f"linux-{cpu}"])
                traces = run([*prefix, image], status=status).decode().splitlines()
                assert traces == expected, (path, traces, expected)
            drop = any("R" not in trace for trace in traces)
            report = checked([path], int(drop), targets=rebuilt)
            assert report["tracked"] == 7 and report["discards"] == 0
            rows = report["diagnostics"]
            if drop:
                row, = rows
                assert row["kind"] == "local" and row["byte"] == source.index("ticket=")
                assert row["exit"]["kind"] == exit_kind
                if exit_kind == "call":
                    assert row["exit"]["callee"] == "gate"
                if any("R" in trace for trace in traces):
                    assert row["firstUse"]["byte"] == source.index("ticket)")
                else:
                    assert row["firstUse"] is None
            else:
                assert json.loads(run([*current_driver, path])) == report
            for _, _, compiler in rebuilt:
                compare_locations(compiler, [path], rows)
    for invalid in [
        "fn f(r:result<@option<bool>,bool>)->unit{}",
        "fn f(r:result<u64,@option<u64>>)->unit{}",
        "fn f(r:result<option<@slice>,u64>)->unit{}",
        "fn f()->result<option<bool>,u64>{ok(@some(1))}",
        "fn f(r:result<option<bytes>,u64>)->result<u64,bool>{let x=@try r;ok(1)}",
        "fn f(r:result<option<u64>,u64>)->unit{match r{ok(x){match x{some(y){}@}}err(e){}}}",
    ]:
        source = invalid.replace("@", "") + "fn main()->unit{}"
        error = json.loads(run(current_driver, source.encode(), 2))
        assert error["schema"] == "oil.check.v1" and not error["ok"]
        issue, = error["diagnostics"]
        assert issue["file"] == "0" and issue["code"] == "check" and issue["byte"] == invalid.index("@"), issue
    print("Option results matched --must-use for all three payloads, including 36 compiled programs")


def option_array_bindings(item, value):
    # The outer result owns exactly one read, even at the maximum width.
    header = "const N:u64=1+2;\n" + ARRAY_HEADER + """
fn relay(x:result<[option<T>;N],u64>)->result<[option<T>;N],u64>{x}
fn passOption(x:option<T>)->option<T>{x}
"""
    cases = [
        f"fn get{n}(a:[option<T>;{n}],i:u64)->unit{{let @lost:result<option<T>,u64>=array_get(a,i);}}"
        for n in range(1, 5)
    ] + [
        f"fn set{n}(a:[option<T>;{n}],i:u64)->unit{{let @lost:result<[option<T>;{n}],u64>=array_set(a,i,none);}}"
        for n in range(1, 4)
    ] + [
        "fn lost(@p:result<[option<T>;N],u64>)->unit{}",
        "fn alias(i:u64)->unit{let r=array_set([some(VALUE),none,none],i,none);let @copy=relay((r));}",
        "fn clear(i:u64)->result<option<T>,u64>{let a:[option<T>;N]=[none,some(VALUE),none];"
        "let b=try relay(array_set(a,i,none));let x=try array_get(b,i);ok(x)}",
        "fn context()->result<[option<T>;N],u64>{ok([none,none,none])}",
        "fn discard()->unit{let _discard_read:result<option<T>,u64>=array_get([none],0);"
        "let _discard_write:result<[option<T>;1],u64>=array_set([none],1,none);}",
        "fn incomplete()->unit{let @_discard_=array_get([some(VALUE)],0);}",
        "fn before(@p:result)->result{let x=try array_get([some(VALUE)],0);p}",
        "fn after(@p:result)->result{let a=try array_set([some(VALUE)],0,none);p}",
        "fn skip(@p:result)->unit{match array_with([some(VALUE),none],N-2,none)[0]{some(x){use(p)}none{}}}",
        "fn foldSet(i:u64)->result<[option<T>;1],u64>{fold j in range(2) with @acc=array_set([some(VALUE)],i,none)"
        "{array_set([some(VALUE)],j,none)}}",
        "fn foldRead(i:u64)->result<option<T>,u64>{fold j in range(2) with acc=array_get([some(VALUE)],i)"
        "{let x=try acc;array_get([x],j)}}",
        # A split option must not inherit the boolean fold invariant. Even
        # a single nonempty visit loses the tag. An empty fold preserves it.
        "fn joined(@p:result,a:[option<T>;2])->unit{let seed=if true{some(VALUE)}else{a[0]};"
        "let x=fold i in range(1) with state=seed{state};match x{some(v){use(p)}none{}}}",
        "fn calls(@p:result)->unit{let x=fold i in range(2) with state=passOption(none){state};"
        "match x{none{use(p)}some(v){}}}",
        "fn slots(@p:result,a:[option<T>;2],b:bool)->unit{"
        "let x=fold i in range(1) with state=if b{a[0]}else{a[1]}{some(VALUE)};match x{some(v){use(p)}none{}}}",
        "fn empty(p:result,a:[option<T>;1])->unit{let seed=if true{some(VALUE)}else{a[0]};"
        "let x=fold i in range(0) with state=seed{state};match x{some(v){use(p)}none{}}}",
        # The body still establishes a boolean outcome when neither
        # branch of the initializer supplied one.
        "fn boolean(p:result,b:bool)->unit{let x=fold i in range(1) with state=if b{b}else{b}{true};"
        "if x{use(p)}}",
        # Pattern tags and operation names are not local reads.
        "fn tag(@none:result)->unit{match [some(VALUE)][0]{some(v){}none{}}}",
        "fn name(@array_get:result)->result<option<T>,u64>{array_get([some(VALUE)],0)}",
        "fn shadow(@array_set:result)->result<[option<T>;1],u64>{array_set([some(VALUE)],0,none)}",
    ]
    name = f"optional-arrays-{item}"
    option = f"option<{item}>"
    cases = [s.replace("option<T>", option).replace("VALUE", value) for s in cases]
    report = marked_cases(name, header.replace("option<T>", option), cases, targets=rebuilt)
    rows = report["diagnostics"]
    assert report["tracked"] == 27 and report["discards"] == 2
    assert [r["binding"] for r in rows if r["kind"] == "accumulator"] == ["acc"]
    assert [r["exit"]["kind"] for r in rows if r["firstUse"]] == ["try", "try"] + ["scope-end"] * 4
    assert json.loads(run([*current_driver, scratch / f"{name}.oil"], status=1)) == report


def option_array_traces(item, value, display, payload):
    # Each run visits an absent element, a present one with both guard
    # values, and an out-of-range index. Only seen(ticket) writes R.
    maximum = 2**64 - 1
    for early, short in product((True, False), repeat=2):
        condition = "flag&&seen(ticket)" if short else "seen(ticket)&&flag"
        guard = "match Event.Test(active){Event.Test(flag) if " + condition + "{} _{}};"
        source = """const N:u64=3;
enum Event{Test(bool),Skip(bool)}
fn mark(label:bytes,n:u64)->u64 needs{stdout}{write(label);n}
fn note(label:bytes,x:option<T>)->option<T> needs{stdout}{write(label);x}
fn show(x:option<T>)->unit needs{stdout}{match x{some(v){write("S");write(DISPLAY)}none{write("N")}}}
fn seen(r:result<option<T>,u64>)->bool needs{stdout}{
    write("R");match r{ok(x){show(x);true}err(e){write("E");write(e);false}}
}
fn probe(i:u64,active:bool)->result needs{stdout}{
    let a:[option<T>;N]=[none,some(VALUE),none];
    let b=array_with([note("A",a[0]),note("B",a[1]),note("C",a[2])],(N-1),note("W",some(VALUE)));
    let alias=b;
    let r:result<option<T>,u64>=array_get(alias,mark("G",i));
    let ticket=((r));
    BEFORE
    let change:result<[option<T>;N],u64>=array_set(alias,mark("I",i),note("V",none));
    let copy=try change;
    AFTER
    let x=try array_get(copy,i);
    show(x);show(b[N-1]);show(a[N-1]);ok(0)
}
fn report(r:result)->unit needs{stdout}{match r{ok(x){print(x)}err(e){write("!");print(e)}}}
fn main()->unit needs{stdout}{
    report(probe(0,true));report(probe(2,true));report(probe(2,false));report(probe(MAX,true));report(probe(MAX,false))
}
"""
        source = (source.replace("option<T>", f"option<{item}>").replace("VALUE", value)
                  .replace("DISPLAY", display).replace("MAX", str(maximum))
                  .replace("BEFORE", guard if early else "").replace("AFTER", "" if early else guard))
        path = scratch / f"optional-trace-{item}-{early}-{short}.oil"
        path.write_text(source)
        expected = []
        for i, active in ((0, True), (2, True), (2, False), (maximum, True), (maximum, False)):
            hit = i != maximum
            tag = ("N" if i == 0 else "S" + payload) if hit else f"E{i}"
            read = "R" + tag if (active or not short) and (early or hit) else ""
            result = "NS" + payload + "N0" if hit else f"!{i}"
            expected.append("ABCWG" + (read + "IV" if early else "IV" + read) + result)
        for cpu, prefix, compiler in rebuilt:
            image = scratch / f"{path.stem}-{cpu}"
            run([*compiler, "build", "--strict-borrows", path, "-o", image, "--target", f"linux-{cpu}"])
            traces = run([*prefix, image]).decode().splitlines()
            assert traces == expected, (path, traces, expected)
        drop = any("R" not in trace for trace in traces)
        report = checked([path], int(drop), targets=rebuilt)
        assert report["tracked"] == 5 and report["discards"] == 0
        rows = report["diagnostics"]
        if drop:
            row, = rows
            assert row["byte"] == source.index("ticket=") and row["firstUse"]["byte"] == source.index("ticket)")
            assert row["exit"]["kind"] == "try" and row["exit"]["byte"] == source.index("try change")
        for _, _, compiler in rebuilt:
            compare_locations(compiler, [path], rows)
        assert json.loads(run([*current_driver, path], status=int(drop))) == report


def option_array_names():
    # The private helpers permit an eight-word set and a runtime index
    # for array_with. In the other file only the native operations apply.
    local, entry = scratch / "optional-local.oil", scratch / "optional-main.oil"
    local.write_text(ARRAY_HEADER + """fn custom()->unit needs{stdout}{
    let a=[some(false),none,none,none];
    let p=ok(7);
    let b=array_set(a,4,array_get(a,3));
    let r=array_with(b,read(p),none);
    print(read(r));print(indirect(step,step,step))
}
private fn array_get(a:[option<bool>;4],i:u64)->option<bool>{a[0]}
private fn array_set(a:[option<bool>;4],i:u64,x:option<bool>)->[option<bool>;4]{a}
private fn array_with(a:[option<bool>;4],i:u64,x:option<bool>)->result{ok(i)}
fn step(i:u64)->u64{wrap_add(i,1)}
fn indirect(array_get:fn(u64)->u64,array_set:fn(u64)->u64,array_with:fn(u64)->u64)->u64{
    array_get(array_set(array_with(0)))
}
""")
    entry.write_text("""fn main()->unit needs{stdout}{
    custom();
    let a=[some(false),none,none,none];
    let r=array_get(array_with(a,3,some(true)),3);
    match r{ok(x){match x{some(b){if b{print(42)}}none{}}}err(e){print(e)}};
    let lost=array_set([some(false)],1,none);
}
""")
    for index, paths in enumerate(([local, entry], [entry, local])):
        report = checked(paths, 1, targets=rebuilt)
        assert report["tracked"] == 6 and report["discards"] == 0
        row, = report["diagnostics"]
        assert paths[row["file"]] == entry and row["binding"] == "lost" and row["firstUse"] is None
        assert json.loads(run([*current_driver, *paths], status=1)) == report
        for cpu, prefix, compiler in rebuilt:
            compare_locations(compiler, paths, [row])
            image = scratch / f"optional-names-{index}-{cpu}"
            run([*compiler, "build", "--strict-borrows", *paths, "-o", image, "--target", f"linux-{cpu}"])
            assert run([*prefix, image]) == b"7\n3\n42\n"


def option_array_errors():
    # The driver must forward these diagnostics before running the worker.
    for code, marked in [
        ("range", "fn f(a:[option<u64>;@5])->unit{}"),
        ("range", "fn f(a:[option<bytes>;@0])->unit{}"),
        ("range", "fn f()->unit{let a=array_with([some(0)],@1,none);}"),
        ("check", "fn f(a:result<@[option<bool>;4],u64>)->unit{}"),
        ("check", "fn f(a:result<u64,@[option<bool>;1]>)->unit{}"),
        ("check", "fn f(a:[option<@option<bool>>;2])->unit{}"),
        ("check", "fn f<T>(a:[option<@T>;2])->unit{}"),
        ("check", "fn f()->unit{let r=array_set(@[some(0),none,none,none],1,none);}"),
        ("check", "fn f()->unit{let r=array_get([@none],0);}"),
        ("check", "fn f()->unit{let r=array_set([some(0)],0,@some(false));}"),
        ("effect", "fn f()->unit{let r=array_set([some(0)],9,some(@cell(0)));}"),
    ]:
        source = marked.replace("@", "") + "fn main()->unit{}"
        error = json.loads(run(current_driver, source.encode(), 2))
        assert error["schema"] == "oil.check.v1" and not error["ok"]
        issue, = error["diagnostics"]
        assert issue["file"] == "0" and issue["code"] == code and issue["byte"] == marked.index("@"), issue


def checked_option_arrays():
    for item, value, display, payload in [
        ("u64", "0", "v", "0"), ("bool", "false", 'if v{"1"}else{"0"}', "0"), ("bytes", '""', "v", ""),
    ]:
        option_array_bindings(item, value)
        option_array_traces(item, value, display, payload)
    checked_array_orders("optional-get", "array_get(array_with([some({}),none],0,some({})),{})")
    checked_array_orders("optional-set", "array_set([some({}),none],{},some({}))")
    option_array_names()
    option_array_errors()
    print("Optional arrays matched --must-use on all payloads, including 12 guarded programs")


def deferred_handlers():
    # Include forward references at all three handler positions. The
    # input is evaluated at defer, both services before invoking stopTwo.
    header = """
fn use(r:result)->unit{match r{ok(n){}err(e){}}}
fn number(r:result)->u64{match r{ok(n){n}err(e){e}}}
fn abort()->u64 needs{native}{fault_status("exit",0,12)}
fn execute()->result needs{native}{run(defer(halt,0),true)}
fn good(n:u64,b:bool)->result{ok(n)}
fn bad(n:u64,b:bool)->result{err(n)}
fn choose(n:u64,b:bool)->result{if b{ok(n)}else{err(n)}}
"""
    cases = [
        "fn lazy(r:result)->result{let p=defer(halt,0);let q=recover(and_then(p,halt),halt);r}",
        "fn captured(r:result)->unit needs{native}{use(run(defer(halt,number(r)),true))}",
        "fn input(@r:result)->result needs{native}{let p=defer(good,abort());r}",
        "fn service(r:result)->unit needs{native}{use(run(defer(stopTwo,1),2,number(r)==3))}",
        "fn argument(@r:result)->result needs{native}{use(run(defer(stopTwo,1),abort(),number(r)==3));r}",
        "fn nested(@r:result)->result needs{native}{use(run(defer(good,1),number(run(defer(halt,2),true))==0));r}",
        "fn outside(@r:result)->result needs{native}{use(execute());r}",
        "fn bypass(r:result)->result needs{native}{use(run(and_then(defer(bad,0),halt),true));"
        "use(run(recover(defer(good,0),halt),false));r}",
        "fn alias(@r:result,b:bool)->result needs{native}{let p=defer(bad,0);let q=recover((p),good);"
        "let a=if b{q}else{q};let z=match ok(1){ok(n){a}err(e){q}};use(run(and_then(z,halt),b));r}",
        "fn reused(r:result)->unit{let p=defer(bad,0);let q=recover(p,good);"
        "match run(p,true){ok(n){}err(e){match run(q,true){ok(x){use(r)}err(y){}}}}}",
        "fn propagate(@r:result)->result{let n=try run(and_then(defer(good,0),bad),true);r}",
        "fn returned(r:result)->result{let n=try run(recover(defer(bad,0),good),true);r}",
        "fn noReturn()->unit needs{native}{let dead=run(recover(defer(halt,0),good),true);let later=ok(0);}",
        "fn live(b:bool)->unit needs{native}{let @x=run(recover(defer(choose,0),halt),b);}",
        "fn both(@r:result,b:bool)->result needs{native}{use(run(and_then(recover(defer(choose,1),halt),halt),b));r}",
        "fn conditional(@r:result,b:bool)->result needs{native}{use(run(defer(maybe,0),b));r}",
        "fn builtin(@r:result)->result needs{native,stdin}{use(run(and_then(defer(read_cells,0),stopNum),1));r}",
        "fn typed(@r:result)->result needs{native}{let _discard_try=run(recover(defer(deny,1),recoverFlag),true);r}",
        "fn deny(n:u64,b:bool)->result<u64,bool>{err(false)}",
        "fn recoverFlag(e:bool,b:bool)->result<u64,bool> needs{native}{process_exit(11);err(e)}",
        "fn maybe(n:u64,b:bool)->result needs{native}{if !b{process_exit(13)};ok(n)}",
        "fn stopNum(n:u64,s:u64)->result needs{native}{process_exit(s);ok(n)}",
        "fn stopTwo(n:u64,s:u64,b:bool)->result needs{native}{process_exit(s);ok(n)}",
        "fn halt(n:u64,b:bool)->result needs{native}{ok(abort())}",
    ]
    report = marked_cases("plans", header, cases)
    assert [(row["exit"].get("callee", row["exit"]["kind"]), bool(row["firstUse"]))
            for row in report["diagnostics"]] == [
        ("abort", False), ("abort", False), ("run", False), ("execute", False), ("run", False),
        ("try", False), ("scope-end", False), ("run", False), ("run", True), ("run", True), ("run", False)]
    assert report["discards"] == 0
    print("Deferred inputs, services, aliases, bypass paths, typed recovery and transitive exits matched --must-use")

    # Each reference resolves in its own file, even when a parameter
    # shares the handler name. Only the second run in cancel can exit.
    left, right = scratch / "cancel.oil", scratch / "complete.oil"
    left.write_text("""fn cancel(step:result)->result needs{native}{
    let p=defer(start,1);
    let _discard_first=run(p,true);
    let _discard_second=run(and_then(p,step),true);
    step
}
private fn step(n:u64,b:bool)->result needs{native}{process_exit(23);ok(n)}
""")
    right.write_text("""fn start(n:u64,b:bool)->result{ok(n)}
fn complete(r:result)->result{let _discard_done=run(defer(step,1),true);r}
private fn step(n:u64,b:bool)->result{ok(n)}
fn main()->unit{}
""")
    for paths in ([left, right], [right, left]):
        report = checked(paths, 1)
        assert json.loads(run([driver, *paths], status=1)) == report
        row, = report["diagnostics"]
        assert row["file"] == paths.index(left) and row["binding"] == "step" and row["firstUse"] is None
        assert row["exit"]["callee"] == "run" and row["exit"]["byte"] == left.read_bytes().rindex(b"run(")
        assert report["discards"] == 2
        for cpu, prefix, _ in machines:
            compare_locations([*prefix, scratch / f"current-{cpu}"], paths, [row])
    print("Same-named private handlers and local binding matched in both file orders")


def private_calls():
    left, right, entry = [scratch / f"{name}.oil" for name in ("left", "right", "entry")]
    left.write_text("""fn left(cancel:bool,ticket:result)->result needs{native,stdout}{
    write("L");
    gate(cancel);
    write("R");
    ticket
}
private fn gate(cancel:bool)->unit needs{native}{if cancel{stop()}}
private fn stop()->unit needs{native}{process_exit(27)}
fn forward(gate:fn(bool)->unit,r:result)->result{apply(gate,r)}
fn apply(gate:fn(bool)->unit,r:result)->result{gate(true);r}
""")
    right.write_text("""fn right(ticket:result)->result{gate(true);forward(gate,ticket)}
private fn gate(cancel:bool)->unit{}
""")
    # Both files have a gate. In left, a callback parameter of the same
    # name also hides the exiting helper. Check both declaration orders.
    for cancel, paths, trace, status in [
        ("true", [entry, left, right], b"11L", 27),
        ("false", [right, entry, left], b"11LR42", 0),
    ]:
        entry.write_text("""fn main()->unit needs{native,stdout}{
    match right(err(11)){ok(x){}err(e){write(e)}};
    match left(%s,err(42)){ok(x){}err(e){write(e)}}
}""" % cancel)
        report = checked(paths, 1)
        assert json.loads(run([driver, *paths], status=1)) == report
        row, = report["diagnostics"]
        src = left.read_bytes()
        assert row["file"] == paths.index(left) and row["byte"] == src.index(b"ticket")
        assert row["exit"]["callee"] == "gate" and row["exit"]["byte"] == src.index(b"gate")
        assert row["firstUse"]["byte"] == src.rindex(b"ticket")
        for cpu, prefix, _ in machines:
            compiler = [*prefix, scratch / f"current-{cpu}"]
            compare_locations(compiler, paths, [row])
            image = scratch / f"private-{cpu}-{cancel}"
            run([*compiler, "build", *paths, "-o", image, "--target", f"linux-{cpu}"])
            assert run([*prefix, image], status=status) == trace

    # Neither private gate is visible in entry, even as a callback.
    for body in ("gate(true)", "let _discard_test=forward(gate,ok(1));"):
        entry.write_text("fn main()->unit{" + body + "}")
        out = json.loads(run([driver, entry, left, right], status=2))
        assert out["schema"] == "oil.check.v1" and not out["ok"]
        issue, = out["diagnostics"]
        assert (issue["code"], issue["file"], issue["byte"]) == ("name", "0", entry.read_bytes().index(b"gate"))
        for cpu, prefix, _ in machines:
            current = [*prefix, scratch / f"current-{cpu}"]
            out = run([*current, "check", "--json", "--detail", "--must-use", entry, left, right], status=2)
            hidden, = json.loads(out)["diagnostics"]
            assert hidden == dict(issue, file=str(entry))
    print("Private calls, hidden functions, forwarded callbacks and both runtime traces passed")


def wildcards():
    header = """enum E{A(bool),B(bool)}
fn use(r:result)->unit{match r{ok(v){}err(e){}}}
fn valid(r:result)->bool{match r{ok(v){true}err(e){false}}}
"""
    cases = []
    # For each variant enumerate the payload, the result and the body
    # reached. 'read' also records a result consumed while testing a guard.
    guards = [
        (None, lambda x, ok: (False, False)),
        ("", lambda x, ok: (True, False)),
        (" if x", lambda x, ok: (x, False)),
        (" if valid(p)", lambda x, ok: (ok, True)),
        (" if x&&valid(p)", lambda x, ok: (x and ok, x)),
        (" if x||valid(p)", lambda x, ok: (x or ok, not x)),
    ]
    for a, b, left, right, fallback in product(guards, guards, range(2), range(2), range(2)):
        if a[0] == b[0] == "":
            continue  # The compiler rejects a structurally unreachable wildcard.
        arms = []
        missing = False
        for tag, (guard, evaluate), body in (("A", a, left), ("B", b, right)):
            if guard is not None:
                arms.append(f"E.{tag}(x){guard}{{{'use(p)' if body else ''}}}")
            for x, ok in product(range(2), repeat=2):
                selected, read = evaluate(x, ok)
                if not read and not (body if selected else fallback):
                    missing = True
        arms.append("_{" + ("use(p)" if fallback else "") + "}")
        cases.append(f"fn g{len(cases)}({'@' if missing else ''}p:result,e:E)->unit"
                     "{match e{" + " ".join(arms) + "}}")
    guards_count = len(cases)

    # Two possible tags from a guarded match, optionally through an
    # empty fold and always through immutable aliases.
    for kind, constructors, branch in [
        ("bool", ("false", "true"), "if copy{%s}else{%s}"),
        ("option<u64>", ("none", "some(1)"), "match copy{some(n){%s}none{%s}}"),
        ("result", ("err(1)", "ok(1)"), "match copy{ok(n){%s}err(k){%s}}"),
    ]:
        for a, b, fold, yes, no in product(range(2), repeat=5):
            value = f"match e{{E.A(x) if x{{{constructors[a]}}}_{{{constructors[b]}}}}}"
            if fold:
                value = f"fold i in range(0) with state={value}{{state}}"
            body = branch % ("use(p)" if yes else "", "use(p)" if no else "")
            missing = any(not (yes if tag else no) for tag in (a, b))
            cases.append(f"fn v{len(cases)}({'@' if missing else ''}p:result,e:E)->unit"
                         f"{{let v:{kind}={value};let copy=v;{body}}}")
    for start in range(0, len(cases), 32):
        marked_cases(f"wildcards-{start}", header, cases[start:start + 32])
    print(f"{guards_count} wildcard paths and {len(cases) - guards_count} local outcome cases matched --must-use")

    examples = [
        "fn nested(_:result,e:E)->unit{match e{_ {match e{_ {use(_)}}}}}",
        "fn unread(@_:result,e:E)->unit{match e{_ {match e{_ {}}}}}",
        "fn local(e:E)->unit{let @_=ok(0);match e{E.A(x){use(_)}_{}}}",
        "fn fresh(e:E)->unit{match e{E.A(_){if _{}}_{let _=ok(1);use(_)}}}",
        "fn branches(p:result,e:E)->unit{match e{E.A(x) if valid(p){}"
        "E.B(x) if match e{E.A(y) if y{valid(p)}_{valid(p)}}{}_{}}}",
        "fn interleaved(@p:result,e:E)->unit{match e{E.A(x) if x{use(p)}"
        "E.B(x) if valid(p){} E.A(x) if false{use(p)} _{}}}",
        "fn fallback(p:result,e:E)->unit{let b=false;match e{E.A(x) if b{}_{use(p)}}}",
        "fn missed(@p:result,e:E)->unit{let b=true;match e{E.A(x) if b{}_{use(p)}}}",
        "fn skipped(p:result,e:E)->unit{match e{E.A(x) if true{use(p)}"
        "E.B(x){use(p)}_{let dead=err(2);}}}",
        "fn both(p:result,e:E)->unit{if match e{E.A(x){use(p);true}_{false}}{}else{use(p)}}",
        "fn choose(p:result,e:E)->unit{let nil:option<u64>=none;match (match e{E.A(x){use(p);some(0)}_{nil}})"
        "{some(n){}none{use(p)}}}",
        "fn propagate(p:result,e:E)->result{let z=try match e{E.A(x){use(p);err(0)}_{ok(1)}};p}",
        "fn zero(p:result,n:u64[0..=0])->unit{let b=fold i in range(n) with s=true{false};if b{use(p)}}",
        "fn visit(@p:result)->unit{let b=fold i in range(1) with s=true{false};if b{use(p)}}",
        "fn freshTag(@p:result,e:E)->unit{if true{let b=true;};match e{E.A(b){if b{use(p)}}_{use(p)}}}",
        "fn active(p:result,n:u64[1..=4])->unit{for i in range(n){use(p)}}",
        "fn direct(p:result)->unit{match E.A(true){E.A(x){use(p)}_{}}}",
        "fn selected(p:result)->unit{match ((E.B(true))){E.A(x){}_{use(p)}}}",
        "fn alias(d:result)->unit{let e=E.A(true);match e{E.A(x){use(d)}_{}}}",
        "fn chain(p:result)->unit{let a=E.B(true);let b=a;match b{E.A(x){}_{use(p)}}}",
        "fn dropped(@p:result)->unit{let a=E.B(true);let b=a;match b{E.A(x){use(p)}_{}}}",
        "fn omitted(@p:result)->unit{match E.A(true){E.A(x){}_{use(p)}}}",
        "fn guarded(p:result)->unit{match E.A(true){E.A(x) if valid(p){}_{}}}",
        "fn minimum(@p:result)->i64{-9223372036854775808}",
        "fn opposite(p:result)->i64{-(match p{ok(x){-4}err(e){-5}})}",
        "fn negative(@p:result,b:bool)->i64{-(if b{use(p);-7}else{-2})}",
        "fn difference(p:result,x:i64[1..=5])->i64{use(p);x - -x}",
        "fn jump(e:E)->unit{for i in range(1){let @a=err(1);match e{E.A(x){use(a)}_{continue}}}}",
        'fn stop(@p:result)->unit needs{native}{let x=fault("bad",0);use(p)}',
        'fn abort(@p:result)->unit needs{native}{let x=fault_status("bad",0,1);use(p)}',
        "fn mask(p:result,fault:fn(u64)->unit)->unit{fault(1);use(p)}",
    ]
    report = marked_cases("nested", header, examples)
    source = (scratch / "nested.oil").read_text()
    rows = report["diagnostics"]
    assert rows[0]["firstUse"] is None
    assert rows[1]["firstUse"]["byte"] == source.index("use(_)", source.index("fn local")) + 4
    assert [row["exit"]["kind"] for row in rows[-3:]] == ["continue", "fault", "fault_status"]
    print(f"{len(examples)} nested arms, transfers and shadowed names matched --must-use")

    source = header + """
fn interval(i:result)->unit{for j in range(1+1){use(i)}}
fn multiple(first:result,second:result)->unit{}
fn main()->unit{}
"""
    compare_native("differences", source,
                   [source.index(s) for s in ("i:result", "first:result", "second:result")],
                   [source.index("first:result")])


def enum_joins():
    header = """enum E{A(bool),B(bool)}
fn use(r:result)->unit{match r{ok(v){}err(e){}}}
fn flip(v:E)->E{E.B(true)}
"""
    # Each initializer lists the possible arms of the second match:
    # guarded A, B, or fallback. The first match can select either
    # initializer. Repeating the left one must not erase a disagreement.
    values = [("E.A(true)", (0,)), ("E.A(false)", (2,)),
              ("E.A(flag)", (0, 2)), ("input", (0, 1, 2))]
    cases = []
    for (left, a), (right, b), mask in product(values, values, range(8)):
        missing = any(not (mask & (1 << arm)) for arm in a + b)
        yes, other, no = ("use(p)" if mask & bit else "" for bit in (1, 2, 4))
        cases.append(f"fn join{len(cases)}({'@' if missing else ''}p:result,choice:E,input:E,flag:bool)->unit{{"
                     f"let e=match choice{{E.A(x) if x{{{left}}} E.B(y){{{right}}} _{{{left}}}}};"
                     f"let copy:E=((e));match copy{{E.A(x) if x{{{yes}}} E.B(y){{{other}}} _{{{no}}}}}}}")
    for start in range(0, len(cases), 32):
        marked_cases(f"enum-joins-{start}", header, cases[start:start + 32])

    examples = [
        "fn rebound(p:result)->unit{let f=false;match E.A(f){E.A(x) if x{} "
        "E.B(y){} E.A(z) if !z{use(p)} _{}}}",
        "fn nested(p:result)->unit{let e=match some(1){none{E.B(true)} "
        "some(n){if true{E.A(!false)}else{E.A(false)}}};match e{E.A(x) if x{use(p)} _{}}}",
        "fn returning(p:result,b:bool)->unit needs{native}{let e=if b{use(p);process_exit(1);"
        "E.A(true)}else{E.B(false)};match e{E.B(y) if !y{use(p)} _{}}}",
        "fn skipped(@p:result)->unit{match E.A(false){E.A(x) if x{use(p)} _{}}}",
        "fn mixed(@p:result,b:bool)->unit{let e=if b{E.A(true)}else{E.B(true)};"
        "match e{E.A(x){use(p)} _{}}}",
        "fn opaque(@p:result)->unit{match flip(E.A(true)){E.A(x){use(p)} _{}}}",
        "fn exit(@p:result)->unit needs{native}{match E.A(true){E.A(x) if x{process_exit(3)} "
        "_{use(p)}}}",
    ]
    report = marked_cases("enum-examples", header, examples)
    assert [(row["exit"]["kind"], bool(row["firstUse"])) for row in report["diagnostics"]] == [
        ("scope-end", False), ("scope-end", True), ("scope-end", True), ("process_exit", False)]
    print(f"{len(cases)} enum joins and {len(examples)} payload and reachability cases matched --must-use")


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
                 b"use producer;fn main()->unit{}", b"fn main()->unit{}\x00",
                 b"fn main()->unit{let x=[1][1];}",
                 b"fn main()->unit{let i=0;let x=array_with([1],i,2);}",
                 b"enum E{A(u64)}fn main()->unit{let _=ok(0);match E.A(1){E.A(_){} }}",
                 *(Path(f"tests/wildcards/fail/{name}.oil").read_bytes()
                   for name in ("scope", "unbound", "misplaced", "payload", "guarded", "option", "result"))):
        error = json.loads(run([driver], data, 2))
        assert error["schema"] == "oil.check.v1" and not error["ok"] and error["diagnostics"]
    second.write_text("fn fetch()->result{wrong()}")
    error = json.loads(run([driver, first, second], status=2))
    assert not error["ok"] and error["diagnostics"][0]["file"] == "1", error
    assert json.loads(run([driver, "--help"]))["usage"].startswith("oguard ")
    print("Cross-file spans, labels, callbacks, stdin and checked driver errors passed")


def limits():
    # A call chain deeper than the expression stack needs no extra frames.
    chain = "fn root(p:result)->result needs{native}{f0();p}\n"
    chain += "".join(f"fn f{i}()->unit needs{{native}}{{f{i + 1}()}}\n" for i in range(2100))
    chain += "fn f2100()->unit needs{native}{process_exit(29)}fn main()->unit{}"
    row, = compare_native("chain", chain, [chain.index("p:result")])["diagnostics"]
    assert row["exit"]["callee"] == "f0" and row["firstUse"] is None
    flags = "".join(f"let f{i}=true;" for i in range(64))
    fixture("flags", f"fn main()->unit{{{flags}if f63{{}}}}", 0)
    # The selected result occupies two slots. Bind a known boolean in
    # slot 63, using the final entry in the eight-way variant table.
    variants = "enum Last{" + ",".join(f"V{i}(bool)" for i in range(8)) + "}\n"
    variants += "fn use(r:result)->unit{match r{ok(v){}err(e){}}}\n"
    padding = "".join(f"let f{i}=true;" for i in range(61))
    last = marked_cases("last-variant", variants, [
        f"fn active(p:result)->unit{{{padding}match Last.V7(f60){{Last.V7(x) if x{{use(p)}} _{{}}}}}}",
        f"fn skipped(@p:result)->unit{{{padding}match Last.V7(!f60){{Last.V7(x) if x{{use(p)}} _{{}}}}}}",
    ])
    assert last["diagnostics"][0]["firstUse"] is None
    widths = scratch / "widths.oil"
    run_path("tests/wildcards/verify.py")["widths"](widths)
    checked([widths], 0)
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
        (b"fn f()->unit{let x=array_with([1],,2);}", "guard_expected_index"),
        (b"fn f()->unit{let p=defer(new_handler,1);}", "guard_unknown_call"),
        (b"fn f()->unit{let p=defer(len,1);}", "guard_expected_handler"),
        (b"fn f()->unit{let r=run(0,1);}", "guard_expected_plan"),
        (b"const A:u64=B;", "guard_unknown_constant"),
        (b"fn f()->unit{match x{Unknown.A(n){}}}", "guard_unknown_enum"),
        (b"enum E{A(bool)}fn f()->unit{let e=E.B(true);}", "guard_unknown_variant"),
        (b"fn f()->unit{match x{other(n){}}}", "guard_unknown_pattern"),
        (b"fn f()->unit{match x{none if true{}}}", "guard_expected_variant"),
        (b"fn f()->unit{match x{_{} _{}}}", "guard_wildcard_last"),
        (b"fn f()->unit{match x{_(n){}}}", "guard_expected_block"),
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
                 "tests/generic-records/pass", "tests/match-guards/pass", "tests/option/pass", "tests/callbacks",
                 "tests/wildcards/pass", "tests/typed-effects"):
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
    result_paths()
    loop_evidence()
    call_summaries()
    native_arrays()
    checked_reads()
    checked_updates()
    checked_update_errors()
    checked_array_traces()
    checked_option_results()
    checked_option_arrays()
    deferred_handlers()
    private_calls()
    wildcards()
    enum_joins()
    constant_ranges()
    bundles()
    limits()
    corpus()
