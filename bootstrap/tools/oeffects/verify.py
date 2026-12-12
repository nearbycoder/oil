"""Check native proposals against independent expectations and actual compilers."""
import json
from pathlib import Path
import random
import runpy
import subprocess
import sys

TEMP, HOST, OTHER, EMULATOR = sys.argv[1:]
WORK = Path(TEMP)
TOOLS = [[WORK / HOST]]
COMPILERS = [[WORK / f"oil-{HOST}"]]
if EMULATOR:
    TOOLS.append([EMULATOR, WORK / OTHER])
    COMPILERS.append([EMULATOR, WORK / f"oil-{OTHER}"])
INVENTORY = json.loads(Path("agent/builtins.json").read_bytes())
CAPS = INVENTORY["capabilities"]
BUILTINS = {r["name"]: r["needs"] for r in INVENTORY["builtins"]}


def execute(command, data=b""):
    p = subprocess.run(command, input=data, capture_output=True, timeout=40)
    assert not p.stderr, (command, p.returncode, p.stderr[:300])
    return p.returncode, p.stdout


def analyze(*args, data=b"", error=None):
    outputs = [execute([*tool, *args], data) for tool in TOOLS]
    assert outputs[0] == outputs[-1], args
    status, raw = outputs[0]
    assert raw.count(b"\n") == 1, (status, raw[:300])
    obj = json.loads(raw)
    if error:
        assert status == 2 and not obj["ok"] and obj["error"]["code"] == error, (error, raw[:500])
        assert "functions" not in obj and "fix" not in obj
        return obj["error"]
    assert obj["ok"] and obj["schema"] == "oil.effects.v1", (args, raw[:500])
    assert status == int(bool(obj.get("changes"))), (status, raw[:300])
    return obj


def check(paths, expected=None):
    for compiler in COMPILERS:
        status, raw = execute([*compiler, "check", "--json", *paths])
        report = json.loads(raw)
        assert report["schema"] == "oil.check.v1"
        assert status == (2 if expected else 0) and report["ok"] == (expected is None), (paths, report)
        if expected:
            assert report["diagnostics"][0]["code"] == expected, (paths, report)


def inspect(report, sources):
    """Check all byte locations, partitions, chain links and edit preconditions."""
    rows = {r["name"]: r for r in report["functions"]}
    assert len(rows) == len(report["functions"]) <= report["total"]
    assert sum("fix" in r for r in rows.values()) == report["changes"]
    previous = (-1, -1)
    for name, r in rows.items():
        current = r["file"], r["byte"]
        assert previous < current
        previous = current
        src = sources[r["file"]]
        assert src.startswith(name.encode(), r["byte"])
        declared, inferred = r["declared"], r["inferred"]
        for names in (declared, inferred):
            assert names == [c for c in CAPS if c in names]
        covered = set()
        for via in r["via"]:
            to = via.get("call", via.get("builtin"))
            assert src.startswith(to.encode(), via["byte"])
            if "runByte" in via:
                assert src.startswith(b"run", via["runByte"])
            required = BUILTINS[to] if "builtin" in via else rows[to]["inferred"]
            assert via["effects"] and set(via["effects"]) <= set(required)
            assert not covered.intersection(via["effects"])
            covered.update(via["effects"])
        assert covered == set(inferred)
        if "chains" in r:
            assert list(r["chains"]) == inferred
            for cap, chain in r["chains"].items():
                assert chain[0] == name and cap in BUILTINS[chain[-1]]
                for caller, callee in zip(chain, chain[1:]):
                    step, = [v for v in rows[caller]["via"] if cap in v["effects"]]
                    assert step.get("call", step.get("builtin")) == callee
        if declared == inferred:
            assert "fix" not in r
        else:
            assert r["missing"] == [c for c in inferred if c not in declared]
            assert r["excess"] == [c for c in declared if c not in inferred]
            edit = r["fix"]
            assert r["byte"] < edit["byte"] <= edit["endByte"] <= len(src)
            assert src[edit["byte"]:edit["endByte"]] == edit["expected"].encode()
    return rows


def roundtrip(sources, *options, before="effect"):
    """Only apply proposals in a private copy, in descending byte order."""
    paths = [WORK / f'source-{i} "π".oil' for i in range(len(sources))]
    for p, data in zip(paths, sources):
        p.write_bytes(data)
    check(paths, before)
    report = analyze(*options, "--", *paths)
    rows = inspect(report, sources)
    fixed = sources.copy()
    pos = 0
    for p, src, entry in zip(paths, sources, report["files"], strict=True):
        assert entry == {"path": str(p), "bytes": len(src), "start": pos}
        pos += len(src) + 1
        assert p.read_bytes() == src
    for r in reversed(list(rows.values())):
        if "fix" in r:
            edit = r["fix"]
            i = r["file"]
            p, q = edit["byte"], edit["endByte"]
            fixed[i] = fixed[i][:p] + edit["replacement"].encode() + fixed[i][q:]
    copies = [WORK / f"fixed-{i}.oil" for i in range(len(sources))]
    for p, data in zip(copies, fixed):
        p.write_bytes(data)
    check(copies)
    if before is None and report["changes"]:
        for index, compiler in enumerate(COMPILERS):
            images = []
            for files in (paths, copies):
                image = WORK / f"image-{index}-{len(images)}"
                assert execute([*compiler, "build", *files, "-o", image])[0] == 0
                images.append(image.read_bytes())
                image.unlink()
            assert images[0] == images[1]
    clean = analyze("--all", *copies)
    again = inspect(clean, fixed)
    assert clean["changes"] == 0 and len(again) == report["total"]
    for key in rows:
        assert again[key]["inferred"] == rows[key]["inferred"]
    return rows


def examples():
    main = b'fn main()->unit{outer();pure()} // no final LF'
    outer = b'// \xc3\xa9\r\nfn outer()->unit needs \t{\r\nfs,stdout\r\n}{inner()}'
    leaf = b'''fn inner()->unit needs{}{print(read_byte())}
fn pure()->unit needs{fs}{discard()}
fn discard()->unit needs{fs}{let n=len("env()");} // print()
fn unused()->unit{}'''
    rows = roundtrip([main, outer, leaf], "--explain", "main")
    assert list(rows) == ["main", "outer", "inner", "pure", "discard"]
    assert rows["outer"]["missing"] == ["native", "stdin"]
    assert rows["outer"]["excess"] == ["fs"]
    assert rows["main"]["chains"] == {
        "native": ["main", "outer", "inner", "read_byte"],
        "stdin": ["main", "outer", "inner", "read_byte"],
        "stdout": ["main", "outer", "inner", "print"],
    }
    assert all(rows[n]["fix"]["replacement"] == "" for n in ("discard", "pure"))

    # Redundant public requirements can be a deliberate policy. Narrowing
    # is a proposal even when the whole program already type-checks.
    rows = roundtrip([b'''fn main()->unit needs{native,stdout}{say()}
fn say()->unit needs{stdout,native}{print(answer())}
fn answer()->u64[1..=5] needs { native } {1}'''], before=None)
    assert all(row["excess"] == ["native"] for row in rows.values())
    assert rows["answer"]["inferred"] == []
    assert rows["answer"]["fix"]["expected"] == " needs { native }"
    assert rows["say"]["inferred"] == ["stdout"]
    rows = roundtrip([b'export fn api()->u64 needs{native}{42}fn main()->unit{}'], before="check")
    assert rows["api"]["fix"]["replacement"] == ""
    pure = b'fn api()->u64{42}'
    assert not analyze(data=pure)["functions"]
    assert analyze("--explain", "api", data=pure)["functions"][0]["chains"] == {}

    # The declared requirement on an overprovisioned callee can itself
    # cause an error. Removing it resolves the caller without widening it.
    rows = roundtrip([b'fn pure()->unit needs{network}{}fn main()->unit{pure()}'], "--all")
    assert "fix" not in rows["main"] and rows["pure"]["excess"] == ["network"]

    # Every syntactic branch matters, including short circuits and
    # loops with false or zero bounds. Arguments and scrutinees are eager.
    rows = roundtrip([b'''fn main()->unit {
    if false && has_env("X") { print(1) } else { let ignored = write_error("x"); };
    while argc() == 0 { let t = unix_ms(); };
    for i in range(0) { let info = file_read("",0,0); };
    let x = fold i in range(0) with n = cell(0) { wrap_add(n,read_byte()) };
    match loopback_listen(0) { ok(h) { let closed=local_close(h); } err(e) { write(e) } }
}'''], "--explain", "main")
    assert rows["main"]["inferred"] == CAPS
    assert rows["main"]["chains"]["native"] == ["main", "file_read"]
    assert rows["main"]["chains"]["network"] == ["main", "loopback_listen"]

    rows = roundtrip([b'''record Point(x:u64);
enum Event { Move(Point) }
fn id<T>(v:T)->T{v}
fn main()->unit { let e=Event.Move(Point(x: id(read()), ..base())); }
fn read()->u64[0..=255] { cell(1) & 255 }
fn base()->Point { Point(x: argc()) }'''], "--explain", "main")
    assert rows["main"]["chains"] == {
        "native": ["main", "read", "cell"], "args": ["main", "base", "argc"]}
    assert "id" not in rows

    rows = roundtrip([b'''fn main()->unit{let result=load();}
fn load()->result<u64,u64> // keep this
{let n=try packed_read(0,2); ok(n)}'''])
    assert rows["load"]["missing"] == ["native", "stdin"]
    print("Checked forward and cross-file chains, purity, branches, nested arguments and updates")


def language_features():
    # Constants share descriptor storage with functions. Neither 1 (done)
    # nor 2 (selected) is a function state when it is a constant's value.
    decls = b'''const ONE:u64=1;
const TWO:u64[ONE..=8]=ONE+1;
record Row<A,B>(left:A,right:B,count:u8[0..=(TWO+1)]);'''
    body = b'''fn main()->unit{
    let row:Row<u64,bool>=Row(left:read_byte(),..base());
    print(copy(row).left)
}
fn copy<A,B>(r:Row<A,B>)->Row<A,B>{Row(right:r.right,..r)}
fn base()->Row<u64,bool>{Row(argc(),false,TWO)}'''
    rows = roundtrip([decls, body], "--explain", "main")
    assert list(rows) == ["main", "base"]
    assert rows["main"]["chains"]["args"] == ["main", "base", "argc"]
    assert rows["main"]["inferred"] == ["native", "stdin", "stdout", "args"]
    assert rows["base"]["fix"]["byte"] == body.index(b"{Row(argc")
    assert analyze("--all", data=decls)["functions"] == []

    # Both guard payloads are live in the inner condition. Sibling arms
    # can bind the same names again. Both option arms count as usual.
    guarded = b'''enum E{N(u64),F(bool)}
fn ready(n:u64)->bool{n==argc()}
fn load()->option<u64>{
    match E.N(2){
        E.N(n) if match E.F(true){
            E.F(b) if b {ready(n)}
            E.F(b) {false}
            E.N(m) {m==n}
        } {some(read_byte())}
        E.N(n) {none}
        E.F(b) {some(0)}
    }
}
fn main()->unit{
    let v:option<u64>=load();
    match v { none {let e=write_error("empty");} some(n) {print(n)} }
}'''
    rows = roundtrip([guarded], "--explain", "main")
    assert rows["main"]["chains"]["args"] == ["main", "load", "ready", "argc"]
    assert rows["main"]["inferred"] == ["native", "stdin", "stdout", "args", "stderr"]
    assert rows["load"]["fix"]["byte"] == guarded.index(b"{\n    match E")
    # Boolean and scalar arm summaries share the line-number word with
    # effect evidence. A closing brace must never stand in for a call.
    assert [step.get("builtin") for step in rows["load"]["via"]] == [None, "read_byte"]
    projected = b"""record Request(id:u64,key:option<u64>);
fn base()->Request{Request(argc(),none)}
fn load()->Request{Request(key:some(read_byte()),..base())}
fn main()->unit{
    let r=load();
    match r.key{some(n){print(n)}none{let e=write_error("missing");}}
}"""
    rows = roundtrip([projected], "--explain", "main")
    assert rows["base"]["inferred"] == ["args"]
    assert rows["main"]["chains"]["args"] == ["main", "load", "base", "argc"]
    assert rows["main"]["chains"]["stdin"] == ["main", "load", "read_byte"]
    assert rows["main"]["inferred"] == ["native", "stdin", "stdout", "args", "stderr"]
    signed = b"""record Reading(x:i64[-4..=4]);
enum Event{A(u64),B(bool)}
fn value(r:Reading)->i64{match Event.B(true){Event.A(n) if n>0{r.x} _{-4}}}
fn main()->unit{let n:i64=value(Reading(-2));print(n)}"""
    rows = roundtrip([signed], "--all")
    assert rows["value"]["inferred"] == [] and rows["value"]["via"] == []
    assert rows["main"]["via"] == [
        {"effects": ["stdout"], "byte": signed.index(b"print"), "builtin": "print"}]

    # The indirect call shadows a builtin even in a labeled field. Count
    # effects in its operands, in the receiver and at the original caller.
    rows = roundtrip([b'''record Box(n:u64);
fn main()->unit{print(relay(keep,argc()))}
fn relay(f:fn(u64)->u64,n:u64)->u64{apply(n,f)}''',
                      b'''fn apply(n:u64,read_byte:fn(u64,)->u64)->u64{
    Box(n:read_byte(wrap_add(n,read()))).n
}
fn read()->u64{read_byte()}
fn keep(x:u64)->u64 needs{network}{x}'''], "--explain", "main")
    assert rows["keep"]["excess"] == ["network"] and rows["keep"]["inferred"] == []
    assert rows["main"]["chains"]["stdin"] == ["main", "relay", "apply", "read", "read_byte"]
    assert rows["main"]["inferred"] == ["native", "stdin", "stdout", "args"]
    rows = roundtrip([b'''fn main()->unit{apply(id)}
fn apply(f:fn()->unit)->unit{f()}
fn id()->unit needs{fs}{}'''], "--all")
    assert rows["id"]["excess"] == ["fs"]
    assert all(not row["inferred"] for row in rows.values())
    print("Checked bounded constants, generic records, guarded matches, options and forwarded callbacks")


def plans():
    rows = roundtrip([b'''fn main()->unit {
    let idle=defer(unused, argc());
    let first=(defer(start,0));
    let pending=and_then(first,then);
    let alias=(pending);
    let active=recover((alias),fallback);
    if false { let r=run((active),has_env("X")); };
    let s=run(first,false);
}
fn unused(n:u64,on:bool)->result{let t=unix_ms();ok(n)}
fn start(n:u64,on:bool)->result{ ok(cell(n)) }
fn then(n:u64,on:bool)->result{ notify(n);ok(n) }
fn notify(n:u64)->unit{print(n)}
fn fallback(n:u64,on:bool)->result{ let e=write_error("fail");err(n) }'''], "--explain", "main")
    main = rows["main"]
    assert main["inferred"] == ["native", "stdout", "args", "stderr", "env"]
    assert main["chains"]["stdout"] == ["main", "then", "notify", "print"]
    assert rows["unused"]["inferred"] == ["clock"]
    assert {v["call"] for v in main["via"] if "runByte" in v} == {"start", "then", "fallback"}
    assert len({v["runByte"] for v in main["via"] if "runByte" in v}) == 1

    rows = roundtrip([b'''fn main()->unit{
    let idle=defer(packed_write,0);
    if true { let job=defer(packed_read,0); let n=run(job,1); }
    else { let job=defer(local_wait,0); let n=run(job,1); }
}'''], "--explain", "main")
    assert rows["main"]["inferred"] == ["native", "stdin", "local"]
    assert rows["main"]["chains"]["local"] == ["main", "local_wait"]
    assert all("runByte" in v for v in rows["main"]["via"])

    rows = roundtrip([b'''fn main()->unit{
    let r=run(recover(and_then(defer(packed_read,0),packed_write),local_wait),1);
}'''])
    assert rows["main"]["missing"] == ["native", "stdin", "stdout", "local"]
    # The primitive descriptor table must not overlap olint's expression
    # stack, even when another declaration evaluates a bound afterwards.
    rows = roundtrip([b"fn main()->unit{" + b"if false{let p=defer(packed_read,0);};" * 62 +
                      b"let r=run(defer(packed_read,0),1);}fn bound()->u8[0..=(((1+1)))]{1}"])
    assert rows["main"]["missing"] == ["native", "stdin"]
    print("Checked eager inputs, dormant plans, scoped aliases, repeated runs and recovery")


def primitives():
    probe = runpy.run_path("agent/verify.py")["probe"]
    entries = INVENTORY["builtins"]
    tests = [probe(i, {**r, "needs": []}) for i, r in enumerate(entries)]
    handlers = [r for r in entries if r["returns"] == "result" and len(r["args"]) >= 2
                and r["args"][0] == "u64" and "slice" not in r["args"]]
    for index, r in enumerate(handlers):
        args = {"bool": "true", "bytes": '"x"', "u64": "0"}
        services = ",".join(args[t] for t in r["args"][1:])
        tests.append(f'fn handler{index}()->result{{run(defer({r["name"]},0),{services})}}')
    tests.append("fn main()->unit{}")
    rows = roundtrip(["\n".join(tests).encode()], "--all")
    for prefix, inventory in (("probe", entries), ("handler", handlers)):
        for i, r in enumerate(inventory):
            row = rows[f"{prefix}{i}"]
            assert row["inferred"] == r["needs"], (row, r)
            if r["needs"]:
                step, = row["via"]
                assert step["builtin"] == r["name"]
                assert ("runByte" in step) == (prefix == "handler")

    # Retain every other inferred capability. The real compiler must
    # reject omission of each individual bit, including on multi-bit calls.
    omissions = 0
    path = WORK / "omit.oil"
    for i, r in enumerate(entries):
        for cap in r["needs"]:
            path.write_text(probe(i, r, cap) + "\nfn main()->unit{}\n")
            check([path], "effect")
            omissions += 1
    print(f"Checked {len(entries)} direct signatures, {len(handlers)} builtin handlers and {omissions} omissions")


def graph():
    # Independently compute the least effect sets of a graph with shared
    # callees, repeated edges and arbitrary source order.
    randomizer = random.Random(7)
    snippets = [("", []), ("print(1);", ["stdout"]), ("let x=argc();", ["args"]),
                ("let x=packed_read(0,1);", ["native", "stdin"]),
                ("let x=loopback_port(0);", ["local", "network"])]
    expected = {}
    lines = []
    for i in range(180):
        name = f"node{i}"
        calls = randomizer.choices(list(expected), k=randomizer.randrange(4)) if i else []
        expr, caps = randomizer.choice(snippets)
        required = set(caps).union(*(expected[c] for c in calls))
        expected[name] = [c for c in CAPS if c in required]
        clause = "needs{" + ",".join(randomizer.sample(CAPS, randomizer.randrange(5))) + "}"
        body = "".join(f"{c}();" for c in calls) + expr
        lines.append(f"fn {name}()->unit {clause}{{{body}}}")
    randomizer.shuffle(lines)
    lines.append("fn main()->unit{node179()}")
    expected["main"] = expected["node179"]
    rows = roundtrip(["\n".join(lines).encode()], "--all")
    assert {k: v["inferred"] for k, v in rows.items()} == expected
    print(f"Checked independently inferred sets for a {len(expected)}-function graph")


def corpus():
    core = [[Path(p)] for p in ("oil.oil", "effects.oil", "smoke.oil", "tests/services/plan.oil",
                                "tests/typed-effects/records.oil", "tests/typed-effects/lookup.oil",
                                "tests/updates/pass/effects.oil", "tests/updates/pass/preserve.oil")]
    core.append([Path("models/fixed.oil"), Path("models/counter.oil")])
    for directory in ("generic-records/pass", "match-guards/pass", "field-guards/pass", "option/pass",
                      "record-options/pass", "callbacks"):
        core.extend([p] for p in sorted(Path("tests", directory).glob("*.oil")))
    for files in core:
        check(files)
        obj = analyze("--all", *files)
        assert all(not row.get("missing") for row in inspect(obj, [p.read_bytes() for p in files]).values())
    for key in ("base-effect", "override-effect"):
        rows = roundtrip([Path(f"tests/updates/fail/{key}.oil").read_bytes()])
        assert rows["main"]["missing"] == ["native"]
    # Recheck edits to a private copy of this analyzer's complete sources.
    files = [Path("tools", tool, f"{name}.oil")
             for tool, names in [("oindex", "scan declarations links buffer"),
                                 ("olint", "report options expressions flow builtins effects bindings analysis"),
                                 ("oeffects", "shapes infer main")]
             for name in names.split()]
    rows = roundtrip([p.read_bytes() for p in files], before=None)
    assert all(not row.get("missing") for row in rows.values())
    print(f"Checked {len(core)} compiler, model and example bundles, two negative fixtures and the analyzer itself")


def failures():
    assert analyze("--help")["usage"].startswith("oeffects ")
    analyze("--bogus", error="usage")
    analyze("--explain", error="usage")
    analyze("--explain", "a?", error="usage")
    analyze("--all", "--explain", "main", error="usage")
    analyze("--explain", "absent", data=b"fn main()->unit{}", error="unknown_function")
    missing = WORK / "absent.oil"
    assert analyze(missing, error="open")["errno"] == 2
    first, last = WORK / "one.oil", WORK / "two.oil"
    first.write_bytes(b"fn main()->unit")
    last.write_bytes(b"{print(0)}")
    analyze(first, last, error="cross_file_declaration")
    first.write_bytes(b"fn main()->unit{print(1)}")
    last.write_bytes(b'fn next()->unit{\nwrite("abc"); unknown()}')
    e = analyze(first, last, error="unknown_call")
    assert (e["file"], e["line"], e["column"]) == (1, 2, 15)
    assert e["name"] == "unknown" and e["byte"] == last.read_bytes().index(b"unknown")
    assert e["combinedByte"] == first.stat().st_size + 1 + e["byte"]

    apply = b"fn apply(f:fn(u64)->u64)->u64{f(1)}"
    call = apply + b"fn main()->unit needs{fs}{let x=apply(target);}"
    cases = [
        (b"fn main()->unit{", "unclosed_body"),
        (b"fn f()->unit{} fn f()->unit{}", "duplicate_declaration"),
        (b"fn main()->unit needs{fs,fs}{}", "duplicate_effect"),
        (b"fn main()->unit needs{fs,}{}", "expected_identifier"),
        (b"fn main()->unit{(}", "mismatched_delimiter"),
        (b"fn main()->unit{print(\"x)}", "unterminated_string"),
        (b"fn main()->unit{//\x00\n}", "nul"),
        (b'fn main()->unit{print("\\q")}', "unsupported_escape"),
        (b"fn main()->unit needs{native}{#}", "unexpected_token"),
        (b"fn main()->unit needs{fs}{let x=;}", "invalid_binding"),
        (b"fn main()->unit needs{fs}{let x=1}", "invalid_binding"),
        (b"fn main()->unit{let x=18446744073709551616;}", "invalid_integer"),
        (b"fn main()->unit{print()}", "call_arity"),
        (b"fn main()->unit{print(,1)}", "empty_argument"),
        (b"fn main()->unit{f()}fn f(a:u64)->unit{}", "call_arity"),
        (b"fn main()->unit needs{fs}{a()}fn a()->unit{missing()}", "unknown_call"),
        (b"fn main()->unit needs{fs}{main()}", "recursive_call"),
        (b"fn a()->unit{b()}fn b()->unit{a()}", "recursive_call"),
        (b"fn main()->unit needs{fs}{print(missing)}", "unknown_binding"),
        (b"fn main()->unit{let a=1;let a=2;}", "shadowed_binding"),
        (b"fn main()->unit needs{fs}{let a=p.q();}", "unknown_call"),
        (b"fn main()->unit needs{fs}{let a=Missing.X(1);}", "unknown_call"),
        (b"fn read(x:Missing)->unit needs{fs}{}", "unknown_type"),
        (b"const N:u64=1/0;fn main()->unit needs{fs}{}", "invalid_constant"),
        (b"const N:u64=1;fn f(N:u64)->unit{}", "shadowed_binding"),
        (b"fn f(x:u8[0..=MISSING])->unit{}", "invalid_bound"),
        (b"record Pair<T>(x:T);fn f(x:Pair)->unit{}", "invalid_record_type"),
        (b"record Pair<T>(x:T);fn f(x:Pair<Unknown>)->unit{}", "unknown_type"),
        (b"fn f()->option<slice>{none}", "unknown_type"),
        (b"fn f()->option<bool>{some(1)}", "invalid_option"),
        (b"record A(key:option<bool>);fn f()->A{A(some(1))}", "invalid_option"),
        (b"fn f()->unit{let x=some(1,2);}", "invalid_option"),
        (b"fn f()->unit{let x=match some(1){some(n){n}};}", "invalid_option"),
        (b"enum E{A(u64)}fn f()->u64{match E.A(1){E.A(n) if n>0{n}E.A(x){n}}}", "unknown_binding"),
        (b"enum E{A(u64)}fn f()->u64{match E.A(1){E.A(n) if n>0{n}}}", "invalid_match"),
        (b"enum E{A(u64)}fn f()->u64{match E.A(1){E.A(n){n} _{0}}}", "invalid_match"),
        (call, "unknown_callback"),
        (call + b"fn target(x:u64)->u64{read_byte()}", "impure_callback"),
        (call + b"fn target(x:u64)->u64{helper()}fn helper()->u64{argc()}", "impure_callback"),
        (call + b"fn target(x:u64)->u64{apply(target)}", "recursive_call"),
        (call + b"fn target(x:u8)->u64{x}", "invalid_callback"),
        (call + b"fn target(x:u64)->u64{helper()}fn helper()->u64{apply(id)}fn id(x:u64)->u64{x}",
         "callback_dependency"),
        (call + b"fn target(x:u64)->u64{let p=defer(step,x);x}"
                b"fn step(n:u64,b:bool)->result{ok(apply(id))}fn id(x:u64)->u64{x}", "callback_dependency"),
        (call.replace(b"apply(target)", b"apply(argc)"), "unknown_callback"),
        (call.replace(b"apply(target)", b"apply((target))"), "invalid_callback"),
        (apply + b"fn relay(g:fn(bool)->u64)->u64{apply(g)}", "invalid_callback"),
        (b"fn f(g:fn()->u64)->u64{g(0)}", "invalid_callback"),
        (b"fn f(g:fn()->u64)->unit{let alias=g;}", "invalid_callback"),
        (b"fn f(g:fn()->u64)->unit{let p=defer(g,0);}", "invalid_plan"),
        (b"fn main()->unit needs{fs,telepathy}{print(1)}", "unknown_effect"),
        (b"fn print(x:u64)->unit{}", "reserved_function"),
        (b"use lib; fn main()->unit{print(1)}", "unresolved_import"),
        (b"fn main()->unit needs{// keep me\nfs}{print(1)}", "commented_needs"),
        (b"export fn emit()->unit{print(1)}", "impure_export"),
        (b"fn f()->unit{print(1)}model M{step f;}", "impure_callback"),
        (b"model M{step missing;}", "unknown_callback"),
        (b"fn f()->unit{let p=defer(missing,0);}", "unknown_handler"),
        (b"fn f()->unit{let p=defer(len,0);}", "invalid_handler"),
        (b"fn f()->unit{let p=run(defer(packed_read,0),false);}", "invalid_plan"),
        (b"fn f()->unit{let p=run(defer(packed_read,0));}", "invalid_run"),
        (b"fn f()->unit{let p=run(defer(packed_read,0),1,);}", "invalid_run"),
        (b"fn f()->unit{let p=run(thing,1);}", "unknown_plan"),
        (b"fn f()->unit{let p=run(if true{defer(cwd,0)}else{defer(cwd,1)},1);}", "unknown_plan"),
        (b"fn f()->unit{let p=run(" + b"and_then(" * 32 + b"defer(cwd,0)" +
         b",cwd)" * 32 + b",0);}", "plan_limit"),
        (b"fn f()->unit{" + b"".join(f"let v{i}=0;".encode() for i in range(65)) + b"}", "local_limit"),
    ]
    for src, error in cases:
        analyze(data=src, error=error)
    print(f"Checked {len(cases)} rejected bundles plus CLI, file and offset errors")


def limits():
    analyze(data=b" " * (2**21 + 1), error="source_limit")
    analyze(data=b";" * (2**19 + 1), error="token_limit")
    analyze(data=b"fn f()->unit{" + b"(" * 8192, error="nesting_limit")
    deep = b"fn f()->u64{" + b"(" * 8190 + b"argc()" + b")" * 8190 + b"}"
    assert analyze(data=deep)["functions"][0]["inferred"] == ["args"]
    last = b"fn p()->unit{}fn f()->unit{" + b"p();" * ((2**19 - 20) // 4) + b"print(0)}"
    full = b"\n" * (2**21 - len(last)) + last
    row, = analyze(data=full)["functions"]
    assert row["via"] == [{"effects": ["stdout"], "builtin": "print", "byte": full.index(b"print")}]
    prefix = b"".join(f"fn f{i}()->unit{{f{i+1}()}}".encode() for i in range(16383))
    chain = prefix + b'fn f16383()->unit{write("end")}'
    obj = analyze("--json", "--explain", "f0", data=chain)
    assert obj["changes"] == obj["total"] == 16384
    rows = inspect(obj, [chain])
    assert len(rows["f0"]["chains"]["stdout"]) == 16385
    assert rows["f16383"]["inferred"] == ["stdout"]
    analyze(data=prefix + b"fn f16383()->unit{f0()}", error="recursive_call")
    analyze(data=chain + b"fn extra()->unit{}", error="declaration_limit")
    print("Checked source, token, nesting and declaration limits and a 16,384-function chain and cycle")


if __name__ == "__main__":
    examples()
    language_features()
    plans()
    primitives()
    graph()
    corpus()
    failures()
    limits()
    print("Matched response bytes on both targets" if EMULATOR else "Executed on host only")
