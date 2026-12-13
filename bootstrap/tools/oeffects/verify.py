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


def response(*args, data=b""):
    outputs = [execute([*tool, *args], data) for tool in TOOLS]
    assert outputs[0] == outputs[-1], args
    status, raw = outputs[0]
    assert raw.count(b"\n") == 1, (status, raw[:300])
    return status, json.loads(raw)


def analyze(*args, data=b"", error=None):
    status, obj = response(*args, data=data)
    if error:
        assert status == 2 and not obj["ok"] and obj["error"]["code"] == error, (error, str(obj)[:500])
        assert obj.keys().isdisjoint({"functions", "fix", "before", "after", "exports", "regressions"})
        return obj["error"]
    assert obj["ok"] and obj["schema"] == "oil.effects.v1", (args, str(obj)[:500])
    assert status == int(bool(obj.get("changes"))), (status, str(obj)[:300])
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
    rows = inspect_rows(report["functions"], sources)
    assert len(rows) <= report["total"]
    assert sum("fix" in r for r in rows.values()) == report["changes"]
    return rows


def row_key(row, base=0):
    return (row["file"] + base, row["name"]) if row.get("private") else row["name"]


def call_key(step):
    return (step["callFile"], step["call"]) if "callFile" in step else step["call"]


def inspect_rows(functions, sources, diff=False):
    rows = {row_key(r): r for r in functions}
    assert len(rows) == len(functions)
    previous = (-1, -1)
    for key, r in rows.items():
        current = r["file"], r["byte"]
        assert previous < current
        previous = current
        src = sources[r["file"]]
        assert src.startswith(r["name"].encode(), r["byte"])
        if "private" in r:
            assert r["private"] is True and r.get("export") is None
        declared, inferred = r["declared"], r["inferred"]
        for names in (declared, inferred):
            assert names == [c for c in CAPS if c in names]
        covered = set()
        for via in r["via"]:
            to = via.get("call", via.get("builtin"))
            assert src.startswith(to.encode(), via["byte"])
            if "runByte" in via:
                assert src.startswith(b"run", via["runByte"])
            if "callFile" in via:
                assert via["callFile"] == r["file"] and "call" in via
            if via.get("builtin") in ("for", "format"):
                assert via.keys() == {"effects", "builtin", "byte"}
                required = ["native"] if to == "for" else ["native", "stdout"]
            else:
                required = BUILTINS[to] if "builtin" in via else rows[call_key(via)]["inferred"]
            assert via["effects"] and set(via["effects"]) <= set(required)
            assert not covered.intersection(via["effects"])
            covered.update(via["effects"])
        assert covered == set(inferred)
        if "chains" in r:
            assert list(r["chains"]) == inferred
            for cap, path in r["chains"].items():
                assert path == chain(rows, key, cap)
        if diff or declared != inferred:
            assert r["missing"] == [c for c in inferred if c not in declared]
            assert r["excess"] == [c for c in declared if c not in inferred]
        if diff or declared == inferred:
            assert "fix" not in r
        else:
            edit = r["fix"]
            assert r["byte"] < edit["byte"] <= edit["endByte"] <= len(src)
            assert src[edit["byte"]:edit["endByte"]] == edit["expected"].encode()
    return rows


def roundtrip(sources, *options, before="effect", expected_stdout=None, checked=False):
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
    if expected_stdout is not None:
        for index, compiler in enumerate(COMPILERS):
            image = WORK / f"repaired-{index}"
            flags = ["--checked"] if checked else ["--must-use", "--strict-borrows"]
            assert execute([*compiler, "check", *flags, *copies])[0] == 0
            assert execute([*compiler, "build", *flags, *copies, "-o", image])[0] == 0
            assert execute([*compiler[:-1], image]) == (0, expected_stdout)
            image.unlink()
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


def native_syntax():
    root = Path("tools/oindex/examples/readings")
    sources = [(root / name).read_bytes() for name in ("library.oil", "main.oil")]
    clean = inspect(analyze("--all", root / "library.oil", root / "main.oil"), sources)
    assert all("fix" not in row for row in clean.values())
    assert clean["format"]["inferred"] == []
    assert clean["summarize"]["via"] == [
        {"effects": ["native", "stdout"], "builtin": "format", "byte": sources[0].index(b"format(")}]
    assert chain(clean, "main", "stdout") == ["main", "finish", "print"]
    assert chain(clean, "main", "native") == ["main", "summarize", "format"]
    old = sources[0].replace(b'format(100, 32, f"{{West}} {try passengers(s.count)}")', b'ok("west")')
    changes, _, current = compare([old, sources[1]], sources, 1, compiles=(None, None))
    assert changes["summarize"]["added"] == ["native", "stdout"]
    assert chain(current, "summarize", "native") == ["summarize", "format"]
    missing = [s.replace(b" needs { native, stdout }", b"").replace(b" needs { stdout }", b"")
               for s in sources]
    rows = roundtrip(missing, "--all", expected_stdout="{West} 42\nabsent\nnext 42\nλ ready\ndone 42\n".encode(),
                     checked=True)
    assert {key: r["inferred"] for key, r in rows.items()} == {key: r["inferred"] for key, r in clean.items()}

    # Nested ordinary calls to format and a callback of that name retain
    # their own signatures. The template and each field are independent.
    src = b'''enum Choice<A,B> { Empty, Left(A), Right(B) }
fn format(n:u64)->u64{wrap_add(n,argc())}
fn pass(n:u64)->u64{n}
fn show(format:fn(u64)->u64)->result<bytes,u64>{format(40,20,f"ok {format(42)}")}
fn finish(r:result<bytes,u64>)->unit{match r{ok(t){print(t)}err(e){print(e)}}}
fn render(v:Choice<u64,bytes>)->result<bytes,u64>{
    match v {
        Choice.Empty if has_env("UNKNOWN") { ok("empty") }
        Choice<u64,bytes>::Left(n) { format(80,20,f"{format(n)}") }
        Choice.Right(s) { ok(s) }
        Choice::Empty { ok("") }
    }
}
fn main()->unit{
    on_exit finish(show(pass));
    finish(render(Choice<u64,bytes>::Left(7)))
}'''
    rows = roundtrip([src], "--all", expected_stdout=b"7\nok 42\n", checked=True)
    assert rows["format"]["inferred"] == ["args"]
    assert rows["show"]["inferred"] == ["native", "stdout"]
    assert chain(rows, "render", "args") == ["render", "format", "argc"]
    assert chain(rows, "render", "env") == ["render", "has_env"]
    assert chain(rows, "main", "native") == ["main", "show", "format"]
    assert chain(rows, "main", "stdout") == ["main", "finish", "print"]
    src = b'''fn show(print:fn(u64)->unit,write:fn(u64)->unit)->unit{
    print(1);write(2);print(f"{3}");write(f"{4}")
}
fn silent(_v:u64)->unit{}
fn main()->unit{show(silent,silent)}'''
    rows = roundtrip([src], "--all", expected_stdout=b"3\n4", checked=True)
    assert rows["show"]["via"] == [{"effects": ["stdout"], "builtin": "print", "byte": src.index(b"print(f")}]
    handlers = b'''enum Failure<T>{Bad(T),Unknown}
fn read(n:u64,s:u64)->result<u64,Failure<bytes>>{err(Failure.Bad("err"))}
fn retry(e:Failure<bytes>,s:u64)->result<u64,Failure<bytes>>{
    match e{Failure.Bad(t){print(f"{t}");ok(len(t))}Failure.Unknown{ok(0)}}
}
fn main()->unit{match run(recover(defer(read,42),retry),1){ok(x){}err(e){}}}'''
    rows = roundtrip([handlers], "--all", expected_stdout=b"err\n", checked=True)
    assert chain(rows, "main", "stdout") == ["main", "retry", "print"]
    analyze(data=handlers.replace(b"e:Failure<bytes>", b"e:Failure<bool>"), error="invalid_handler")
    for source, code in [
        (b"enum E<T>{A(T),B}fn f()->E<bool>{E.B(1)}", "invalid_variant"),
        (b"enum E<T>{A(T),B}fn f()->E<bool>{E.A(1)}", "invalid_variant"),
        (b"enum E<T>{A(T),B}fn f(e:E<u64>)->unit{match e{E.B if true{} E.A(n){}}}", "invalid_match"),
        (b"enum E{A,B}fn f(e:E)->unit{match e{E.A{} E.A if true{} E.B{}}}", "invalid_match"),
        (b"fn f()->unit{on_exit missing();}", "unknown_call"),
        (b"fn f()->unit{on_exit cell(2);}", "invalid_cleanup"),
        (b"fn f(g:fn()->unit)->unit{on_exit g();}", "invalid_cleanup"),
        (b"fn f()->unit{on_exit print(2)}", "expected_semicolon"),
        (b'fn f()->unit{print(f"{missing()}")}', "unknown_call"),
        (b'fn f()->unit{print(f"{missing}")}', "unknown_binding"),
        (b'fn f()->unit{print(f"{try ok(1)}")}', "unsupported_interpolation_try"),
        (b'fn f()->unit{let x=format(0,4,f"{try 1}");}', "invalid_binding"),
        (b'fn f()->unit{let x=format(1,f"x");}', "expected_format_arguments"),
        (b'fn f()->unit{let x=format(1,2,"text");}', "unknown_call"),
    ]:
        analyze(data=source, error=code)
    print("Checked enum guards, cleanup registration, format witnesses and checked repaired programs")


def fold_initializers():
    # A capture_path-style initializer owns the first braces. Its local
    # names expire before the index and accumulator enter scope.
    for initial in (
        b"if cell(0)==0{41}else{0}",
        b"match some(41){some(i){i}none{0}}",
        b"fold i in range(1)with s=41{wrap_add(s,i)}",
        b"if true{let s=41;s}else{0}",
    ):
        src = b"fn main()->unit{print(fold i in range(2) with s=" + initial + b"{wrap_add(s,i)})}"
        rows = roundtrip([src], "--all", expected_stdout=b"42\n")
        assert rows["main"]["inferred"] == (["native", "stdout"] if b"cell" in initial else ["stdout"])
    for value in (b"i", b"s"):
        src = b"fn f()->u64{fold i in range(2) with s=if true{" + value + b"}else{0}{s}}"
        issue = analyze("--all", data=src, error="unknown_binding")
        assert issue["byte"] == src.index(b"true{") + len(b"true{"), issue


def collection_loops():
    path = Path("tests/native-iteration/visits.oil")
    report = analyze("--explain", "show", path)
    assert report["changes"] == 0
    rows = inspect(report, [path.read_bytes()])
    assert rows["show"]["chains"] == {"native": ["show", "for"], "stdout": ["show", "write"]}
    source = b'''fn show(borrow data:slice)->unit{for i,b in data{write(i);print(b)}}
fn main()->unit{
    for x in [some(argc()),none]{match x{some(n){print(n)}none{continue}}};
    for i,c in bytes("A"){write(i);print(c)};
    show(packed_slice(1,1))
}'''
    rows = roundtrip([source], "--explain", "main", expected_stdout=b"0\n065\n00\n")
    assert rows["main"]["chains"] == {
        "native": ["main", "show", "for"], "args": ["main", "argc"], "stdout": ["main", "print"]}
    for name in (b"i", b"x"):
        header = b"fn f()->unit{for i,x in "
        analyze(data=header + b"[" + name + b"]{}}", error="unknown_binding")
        analyze(data=header + b"[1]{};let y=" + name + b";}", error="unknown_binding")
        analyze(data=header + b"[1]{let " + name + b"=0;}}", error="shadowed_binding")
    analyze(data=b"fn f()->unit{for x in [some(1)]{let y:option<bool>=x;}}", error="invalid_option")
    print("Checked collection loop headers, implicit slice reads, nested effects and binding scopes")


def generic_option_fields():
    # The override runs before the base even though it replaces the value.
    # The second update clears only the copy. Reuse names in sibling arms.
    src = b'''record Entry<T,K>(value:option<T>,key:K);
fn mark()->bytes{print(1);"new"}
fn produce()->option<bytes>{some(mark())}
fn base()->Entry<bytes,u64>{print(2);Entry(some("old"),argc())}
fn update()->Entry<bytes,u64>{Entry(value:produce(),..base())}
fn checked(r:Entry<bytes,u64>)->result<bytes,u64>{
    match r.value{some(v){ok(v)}none{err(r.key)}}
}
fn main()->unit{
    let original=update();
    let cleared=Entry(value:none,..original);
    match checked(cleared){ok(v){print(v)}err(e){print(e)}};
    match checked(original){err(e){print(e)}ok(v){print(v)}}
}'''
    rows = roundtrip([src], "--explain", "main", expected_stdout=b"1\n2\n0\nnew\n")
    assert rows["main"]["chains"] == {
        "stdout": ["main", "update", "produce", "mark", "print"],
        "args": ["main", "update", "base", "argc"]}
    assert rows["update"]["via"] == [
        {"effects": ["stdout"], "byte": src.index(b"produce(),"), "call": "produce"},
        {"effects": ["args"], "byte": src.index(b"base())"), "call": "base"}]

    # A callback named like a builtin remains pure inside some. A bare
    # parameter outside the optional field can still be generic.
    entry = b"record Entry<K,V>(key:K,value:option<V>);"
    rows = roundtrip([entry, b'''fn keep(x:u64)->u64{x}
fn refresh<K>(e:Entry<K,u64>,read_byte:fn(u64)->u64)->Entry<K,u64>{
    Entry(value:some(read_byte(argc())),..e)
}
fn main()->unit{
    let e:Entry<bool,u64>=Entry(false,none);
    match refresh(e,keep).value{none{}some(n){print(n)}}
}'''], "--all")
    assert rows["refresh"]["inferred"] == ["args"]
    assert rows["main"]["inferred"] == ["stdout", "args"]
    box = b"record Box<T>(v:option<T>);"
    for body, error in [
        (b"record T(x:bool);", "shadowed_binding"),
        (b"fn f(x:Box<slice>)->unit{}", "unknown_type"),
        (b"record Cell<A>(k:A,v:option<A>);fn f(s:slice)->unit{let c=Cell(s,none);}", "invalid_option"),
        (b"fn f<T>(x:T)->Box<T>{Box(some(x))}", "unknown_type"),
        (b"fn f<T>(x:T)->option<T>{some(x)}", "unknown_type"),
        (b"fn f(b:Box<bool>)->option<bytes>{Box(v:none,..b).v}", "invalid_option"),
        (b"fn f(b:Box<bool>)->Box<bool>{Box(v:err(0),..b)}", "invalid_option"),
        (b"fn f(b:Box<bool>)->unit{match b.v{some(b){}none{}}}", "shadowed_binding"),
        (b"fn f(b:Box<u64>)->unit{match b.v{some(n){}none{print(n)}}}", "unknown_binding"),
        (b"fn f()->Box<bool>{Box(v:some(true),..missing())}", "unknown_call"),
    ]:
        analyze(data=box + body, error=error)
    print("Checked generic option producers, update order, effect witnesses and payload scopes")


def option_results():
    # The two private producers have different types and effects. The
    # callback after the result parameter hides the first producer.
    app = b'''record Box<T>(item:option<T>);
fn mark()->bytes{print(1);"saved"}
private fn fetch(n:u64)->result<option<bytes>,u64>{
    if n==0{ok(Box(item:some(mark())).item)}else{
        if n==1{ok(none)}else{err(n)}
    }
}
fn relay(r:result<option<bytes>,u64>,fetch:fn(bytes)->bytes)->result<option<bytes>,u64>{
    let copy:result<option<bytes>,u64>=r;
    let v=try copy;
    let box=Box(item:v);
    match box.item{none{ok(none)}some(text){ok(some(fetch(text)))}}
}
fn keep(text:bytes)->bytes{text}
fn show(n:u64)->unit{
    let r=relay(fetch(n),keep);
    match r{
        err(value){print(value)}
        ok(value){match value{none{print(argc())}some(text){print(text)}}}
    }
}
fn main()->unit{
    show(0);show(1);show(18446744073709551615);print(other())
}'''
    other = b'''private fn fetch()->result<option<bool>,u64>{ok(some(cell(1)==0))}
fn other()->u64{
    match fetch(){ok(v){match v{some(b){if b{10}else{20}}none{0}}}err(e){e}}
}'''
    rows = roundtrip([app, other], "--all", expected_stdout=b"1\nsaved\n0\n18446744073709551615\n10\n")
    assert rows[0, "fetch"]["fix"]["byte"] == app.index(b">{") + 1
    assert rows[0, "fetch"]["inferred"] == ["stdout"] and rows[1, "fetch"]["inferred"] == ["native"]
    assert rows["relay"]["inferred"] == []
    assert rows["show"]["via"] == [
        {"call": "fetch", "callFile": 0, "byte": app.index(b"fetch(n)"), "effects": ["stdout"]},
        {"builtin": "argc", "byte": app.index(b"argc()"), "effects": ["args"]}]
    assert rows["other"]["via"][0]["callFile"] == 1
    assert rows["main"]["inferred"] == ["native", "stdout", "args"]

    # The success type alone adds no grant. Only the new operand does.
    before = (b"// ovis export load\nfn load()->result<option<u64>,u64> needs{args}{ok(none)}"
              b"fn main()->unit{}")
    changes, _, after = compare([before], [before.replace(b"none", b"some(argc())")], 1, compiles=(None, None))
    assert changes["load"]["added"] == ["args"]
    assert chain(after, "load", "args") == ["load", "argc"]

    param = b"fn f(r:result<option<bool>,u64>)->unit{"
    for body, code in [
        (b"match r{ok(v){}err(e){print(v)}}", "unknown_binding"),
        (b"match r{ok(v){match v{some(x){}none{print(x)}}}err(e){}}", "unknown_binding"),
        (b"match r{ok(v){match v{some(v){}none{}}}err(e){}}", "shadowed_binding"),
        (b"match r{ok(v){match v{ok(n){}err(e){}}}err(e){}}", "invalid_option"),
        (b"match r{ok(v){let x:option<u64>=v;}err(e){}}", "invalid_option"),
        (b"let x:result<option<bytes>,u64>=r;", "invalid_option"),
        (b"let x:result<option<bytes>,u64>=ok(some(false));", "invalid_option"),
        (b"let x:result<option<bytes>,u64>=ok(missing());", "unknown_call"),
    ]:
        analyze(data=param + body + b"}", error=code)
    analyze(data=b"fn f(r:result<option<u64>,u64>)->result{let v=try r;let x=try v;ok(x)}",
            error="invalid_binding")
    analyze(data=b"fn f(r:result<option<bool>,u64>,g:fn(u64)->u64)->result{let v=try r;ok(g(v))}",
            error="invalid_callback")
    analyze(data=b"fn h(n:u64,s:bool)->result<option<u64>,u64>{ok(some(n))}"
                 b"fn f()->result{run(defer(h,0),true)}", error="invalid_handler")
    for ty in (b"result<option<u64>,bool>", b"result<option<slice>,u64>", b"result<u64,option<bool>>"):
        analyze(data=b"fn f()->" + ty + b"{err(0)}", error="unsupported_option_payload")
    print("Checked optional successes, repaired execution, scoped effects, private calls and callback shadowing")


def native_arrays():
    for path in ("tests/native-arrays/window.oil", "tests/array-with/copy.oil"):
        rows = roundtrip([Path(path).read_bytes()], "--all", before=None)
        assert all("fix" not in row for row in rows.values())
        assert rows["main"]["inferred"] == ["stdout"]
        assert rows["apply"]["inferred"] == []

    # The inner literal still evaluates read(). The update evaluates argc()
    # even though it replaces that slot, and emit() even though main reads slot 0.
    bounds = b"const LAST:u64=1;const WIDTH:u64=LAST+1;"
    body = b'''fn update(row:[u64;2],f:fn(u64)->u64)->[u64;(LAST+1)]{
    array_with([f(row[0]),argc(),],LAST,emit(row[1]),)
}
fn emit(n:u64)->u64{print(n);n}
fn keep(n:u64)->u64{n}
fn read()->u64{read_byte()}
fn main()->unit{
    let a:[u64;WIDTH]=update([[read(),len(env("X")),][LAST],0,],keep);
    print(a[WIDTH-2])
}'''
    rows = roundtrip([bounds, body], "--explain", "main")
    assert rows["main"]["chains"] == {
        "native": ["main", "read", "read_byte"], "stdin": ["main", "read", "read_byte"],
        "stdout": ["main", "update", "emit", "print"], "args": ["main", "update", "argc"],
        "env": ["main", "env"]}
    assert rows["update"]["fix"]["byte"] == body.index(b"]{") + 1
    assert rows["update"]["via"] == [
        {"effects": ["args"], "byte": body.index(b"argc"), "builtin": "argc"},
        {"effects": ["stdout"], "byte": body.index(b"emit"), "call": "emit"}]

    # A forward declaration overrides the native operation, including its arity.
    rows = roundtrip([b'''fn main()->unit{print(array_with([1,2][0]))}
fn array_with(n:u64)->u64{wrap_add(n,argc())}'''], "--explain", "main")
    assert rows["main"]["chains"]["args"] == ["main", "array_with", "argc"]

    # Both operands of a checked read are eager. The result occupies one
    # argument before a callback, which can itself be named array_get.
    rows = roundtrip([b'''fn pick(row:[u64;2],i:u64)->u64{
    apply([0,1],array_get(array_with([row[0],read(),],1,row[1]),offset(i),),keep)
}
fn read()->u64{read_byte()}
fn offset(i:u64)->u64{wrap_add(i,argc())}
fn apply(a:[u64;2],r:result,array_get:fn(u64)->u64)->u64{
    match r{ok(n){array_get(n)}err(e){a[0]}}
}
fn keep(n:u64)->u64{n}
fn main()->unit{print(pick([2,3],0))}'''], "--explain", "main")
    assert rows["main"]["chains"] == {
        "native": ["main", "pick", "read", "read_byte"], "stdin": ["main", "pick", "read", "read_byte"],
        "stdout": ["main", "print"], "args": ["main", "pick", "offset", "argc"]}

    # A private forward declaration changes the arity and effects only in its file.
    rows = roundtrip([b'''fn main()->unit{let r=fetch(array_get(1));match r{ok(n){print(n)}err(e){print(e)}}}
private fn array_get(n:u64)->u64{wrap_add(n,argc())}''',
                      b"fn fetch(i:u64)->result needs{fs}{array_get([10,20],i)}"], "--explain", "main")
    assert rows["main"]["chains"]["args"] == ["main", "array_get", "argc"]
    assert rows["fetch"]["excess"] == ["fs"] and rows["fetch"]["inferred"] == []

    # A branch inside the initial array must not steal the fold's bindings.
    before = b'''// ovis export update
const LAST:u64=1;
fn update(a:[u64;2])->[u64;LAST+1] needs{args}{
    fold i in range(1) with row=[if true{0}else{a[0]},a[LAST]]{array_with(row,0,i)}
}
fn main()->unit{}'''
    after = before.replace(b"true{0}", b"true{argc()}")
    changes, _, _ = compare([before], [after], 1, compiles=(None, None))
    assert changes["update"]["added"] == ["args"]
    print("Checked array declarations, nested literals, constant indices, checked reads and eager updates")


def checked_updates():
    # Run the repaired program. Both hits and misses must evaluate each
    # operand once, in order, and leave the original and its alias intact.
    trace = b'''const LAST:u64=1;
fn mark(n:u64)->u64{print(n);n}
fn change(a:[u64;2],i:u64)->result<[u64;(LAST+1)],u64>{
    let r:result<[u64;2],u64>=array_set([mark(a[0]),mark(a[1])],mark(i),mark(42),);
    let copy=try r;
    ok(copy)
}
fn show(r:result<[u64;2],u64>,array_set:fn(u64)->u64)->unit{
    match r{err(index){print(index)}ok(copy){print(array_set(copy[LAST]))}}
}
fn keep(x:u64)->u64{x}
fn main()->unit{
    let a=[10,20];
    let alias=a;
    show(change(a,LAST),keep);
    show(change(alias,18446744073709551615),keep);
    print(a[LAST]);
    print(alias[LAST])
}'''
    rows = roundtrip([trace], "--explain", "change",
                     expected_stdout=b"10\n20\n1\n42\n42\n10\n20\n18446744073709551615\n42\n18446744073709551615\n20\n20\n")
    assert rows["change"]["fix"]["byte"] == trace.index(b">{") + 1
    assert rows["change"]["chains"] == {"stdout": ["change", "mark", "print"]}
    assert rows["change"]["via"][0]["byte"] == trace.index(b"mark(a[0])")

    # Every width retains distinct witnesses for the receiver, index and replacement.
    for n in range(1, 8):
        values = b"0," * (n - 1) + b"read_byte()"
        body = (b"fn update()->result<[u64;N],u64>{array_set([" + values + b"],argc(),emit())}"
                b"fn emit()->u64{print(42);42}"
                b"fn main()->unit{match update(){ok(a){print(a[N-1])}err(i){print(i)}}}")
        rows = roundtrip([f"const N:u64={n};".encode(), body], "--explain", "main")
        assert rows["update"]["via"] == [
            {"effects": ["native", "stdin"], "byte": body.index(b"read_byte"), "builtin": "read_byte"},
            {"effects": ["args"], "byte": body.index(b"argc"), "builtin": "argc"},
            {"effects": ["stdout"], "byte": body.index(b"emit"), "call": "emit"}]
        assert rows["main"]["chains"]["stdout"] == ["main", "update", "emit", "print"]

    # A forward private helper in one file, a same-named callback in
    # its scope, and the native operation in the other file all coexist.
    rows = roundtrip([b'''fn main()->unit{
    match change(array_set(1)){ok(a){print(via(keep,a[0]))}err(e){print(e)}}
}
private fn array_set(n:u64)->u64{wrap_add(n,argc())}
fn via(array_set:fn(u64)->u64,n:u64)->u64{array_set(n)}
fn keep(n:u64)->u64{n}''',
                      b"fn change(i:u64)->result<[u64;1],u64> needs{fs}{array_set([10],i,42)}"], "--all")
    assert rows["main"]["via"][0]["callFile"] == 0
    assert rows[0, "array_set"]["inferred"] == ["args"]
    assert rows["via"]["inferred"] == [] and rows["change"]["excess"] == ["fs"]

    # The replacement contributes a new public requirement even on a certain miss.
    old = (b"// ovis export change\nfn change()->result<[u64;1],u64> needs{args}{array_set([1],9,0)}"
           b"fn main()->unit{}")
    changes, _, _ = compare([old], [old.replace(b",9,0", b",9,argc()")], 1, compiles=(None, None))
    assert changes["change"]["added"] == ["args"]
    print("Checked array_set widths 1..7, operand order, result edits, a guaranteed miss and shadowing")


def option_arrays():
    # The read forwards a result containing an option, even at index zero.
    # Empty bytes and false remain present. Clearing a copy leaves its alias intact.
    scalars = b'''fn relay(a:[option<bytes>;2])->result<option<bytes>,u64>{array_get(a,0)}
fn show_text(r:result<option<bytes>,u64>)->unit{
    match r{err(i){print(i)}ok(v){match v{none{print("missing")}some(s){print(len(s))}}}}
}
fn show_flag(a:[option<bool>;4])->unit{
    match array_get(a,3){err(i){print(i)}ok(v){
        match v{none{print("missing")}some(b){if b{print("on")}else{print("off")}}}
    }}
}
fn main()->unit{
    let a=[some(""),none];
    let alias=a;
    show_text(relay(a));
    show_text(relay(array_with(a,0,none)));
    show_text(relay(alias));
    show_flag([none,none,none,some(false)]);
    show_flag([none,none,none,none])
}'''
    rows = roundtrip([scalars], "--all", expected_stdout=b"0\nmissing\n0\noff\nmissing\n")
    assert rows["relay"]["inferred"] == [] and rows["main"]["inferred"] == ["stdout"]

    # Exercise both paths after applying the edits, including a replacement
    # on a guaranteed miss. Every printed operand must occur exactly once.
    trace = b'''const LAST:u64=1;
fn mark(n:u64)->u64{print(n);n}
fn origin(a:[option<u64>;2])->[option<u64>;2]{print(10);a}
fn change(a:[option<u64>;2],i:u64)->result<[option<u64>;LAST+1],u64>{
    let r:result<[option<u64>;2],u64>=array_set(origin(a),mark(i),some(mark(42)),);
    let copy=try r;
    ok(copy)
}
fn show(v:option<u64>)->unit{match v{some(n){print(n)}none{print("absent")}}}
fn read(a:[option<u64>;2],i:u64)->unit{
    match array_get(origin(a),mark(i)){ok(v){show(v)}err(e){print(e)}}
}
fn main()->unit{
    let a=[some(mark(0)),none];
    let alias=a;
    match change(a,LAST){ok(b){show(b[LAST])}err(e){print(e)}};
    match change(alias,18446744073709551615){err(e){print(e)}ok(b){show(b[LAST])}};
    read(a,0);
    read(alias,1);
    read(alias,18446744073709551615);
    show(array_with(origin(a),0,some(mark(99)))[0]);
    show(alias[0])
}'''
    rows = roundtrip([trace], "--explain", "change", expected_stdout=(
        b"0\n10\n1\n42\n42\n10\n18446744073709551615\n42\n18446744073709551615\n"
        b"10\n0\n0\n10\n1\nabsent\n10\n18446744073709551615\n18446744073709551615\n10\n99\n99\n0\n"))
    assert rows["change"]["fix"]["byte"] == trace.index(b"LAST+1],u64>{") + len(b"LAST+1],u64>")
    assert rows["change"]["chains"] == {"stdout": ["change", "origin", "print"]}
    assert rows["change"]["via"][0]["byte"] == trace.index(b"origin(a)")

    for n in range(1, 4):
        body = (b"fn update()->result<[option<u64>;N],u64>{array_set([some(read_byte())," +
                b"none," * (n - 1) + b"],argc(),some(emit()))}"
                b"fn emit()->u64{print(42);42}"
                b"fn main()->unit{match update(){ok(a){match a[N-1]{some(v){print(v)}none{}}}err(i){print(i)}}}")
        rows = roundtrip([f"const N:u64={n};".encode(), body], "--explain", "main")
        assert rows["update"]["via"] == [
            {"effects": ["native", "stdin"], "byte": body.index(b"read_byte"), "builtin": "read_byte"},
            {"effects": ["args"], "byte": body.index(b"argc"), "builtin": "argc"},
            {"effects": ["stdout"], "byte": body.index(b"emit"), "call": "emit"}]

    # Private and callback names resolve before the native operation.
    app = b'''fn main()->unit{
    match fetch(array_get(0)){err(i){print(i)}ok(v){match v{none{}some(n){print(via(keep,n))}}}}
}
private fn array_get(n:u64)->u64{wrap_add(n,argc())}
fn via(array_get:fn(u64)->u64,n:u64)->u64{array_get(n)}
fn keep(n:u64)->u64{n}'''
    lib = b"fn fetch(i:u64)->result<option<u64>,u64> needs{fs}{array_get([some(0),none],i)}"
    rows = roundtrip([app, lib], "--all", expected_stdout=b"0\n")
    assert rows[0, "array_get"]["inferred"] == ["args"] and rows["main"]["via"][0]["callFile"] == 0
    assert rows["via"]["inferred"] == [] and rows["fetch"]["excess"] == ["fs"]
    print("Checked option array reads and updates, alias preservation, operand order and full-width misses")


def record_arrays():
    # Fifteen payload words plus the tag. Both records in the result
    # supply concrete types for their own fields, in either arm order.
    records = b'''const STOPS:u64=1+2;
record Route<T>(id:u64,stops:[option<T>;STOPS],times:[u64;8]);
record Missing<T>(message:[option<T>;1]);
fn load(good:bool)->result<Route<u64>,Missing<bytes>>{
    if good{
        ok(Route(times:[0,1,2,3,4,5,6,7],stops:[none,some(argc()),some(2)],id:42))
    }else{err(Missing(message:[some("missing")]))}
}
fn mark(n:u64)->u64{print(n);n}
fn edit(good:bool)->result<Route<u64>,Missing<bytes>>{
    let reply:result<Route<u64>,Missing<bytes>>=load(good);
    let r=try reply;
    ok(Route(stops:array_with(r.stops,2,some(mark(r.id))),..r))
}'''
    app = b'''fn show(good:bool)->unit{
    match edit(good){
        err(e){match e.message[0]{some(s){print(s)}none{print("empty")}}}
        ok(r){
            print(r.times[7]);
            for i in range(4){
                match array_get(r.stops,i){
                    ok(item){match item{some(n){print(n)}none{print("absent")}}}
                    err(index){print(index)}
                }
            }
        }
    }
}
fn main()->unit{show(true);show(false)}'''
    rows = roundtrip([records, app], "--explain", "main", expected_stdout=b"42\n7\nabsent\n0\n42\n3\nmissing\n")
    assert rows["main"]["chains"] == {
        "stdout": ["main", "show", "edit", "mark", "print"],
        "args": ["main", "show", "edit", "load", "argc"]}
    assert rows["edit"]["fix"]["byte"] == records.index(b"{", records.index(b"fn edit"))
    assert rows["edit"]["via"] == [
        {"effects": ["args"], "byte": records.index(b"load(good);"), "call": "load"},
        {"effects": ["stdout"], "byte": records.index(b"mark(r.id)"), "call": "mark"}]

    box = b"record Box<T>(v:T);"
    src = (box + b"fn get()->result<Box<u64>,Box<bool>>{ok(Box(argc()))}"
           b"fn main()->unit{match get(){ok(b){print(b.v)}err(e){if e.v{print(1)}}}}")
    rows = roundtrip([src], "--all", expected_stdout=b"0\n")
    assert rows["get"]["inferred"] == ["args"]
    route = b"record Route<T>(stops:[option<T>;3]);"
    for body, error in [
        (b"fn f(r:Route<slice>)->unit{}", "unknown_type"),
        (b"fn f(r:result<Route<u64>,Missing<bytes>>)->unit{}", "unknown_type"),
        (b"fn f(r:result<Route<bool>,Route<u64>>)->unit{match r{ok(x){}err(y){"
         b"let z:option<bool>=y.stops[0];}}}", "invalid_option"),
        (b"fn f(r:result<Route<bytes>,u64>)->result{let a=try r;let x=try array_get(a.stops,0);"
         b"let z:option<bool>=x;ok(0)}", "invalid_option"),
        (b"fn f(r:Route<bool>)->option<bool>{r.stops[3]}", "invalid_bound"),
        (b"fn f(r:Route<bool>,i:u64)->option<bool>{r.stops[i]}", "invalid_bound"),
        (b"fn f(r:Route<bool>)->unit{let x=array_with(r.stops,0,some(0));}", "invalid_option"),
        (b"fn f(r:Route<bool>)->option<bytes>{Route(stops:[none,none,none],..r).stops[0]}", "invalid_option"),
        (b"fn f(r:Route<bool>)->unit{match r.stops[0]{some(v){}none{print(v)}}}", "unknown_binding"),
        (b"fn f(r:Route<bool>)->result{let x=try r.stops[0];ok(0)}", "invalid_binding"),
        (b"fn f(r:Route<bool>)->Route<bool>{Route(stops:[some(missing()),none,none],..r)}", "unknown_call"),
    ]:
        analyze(data=route + body, error=error)
    old = (b"// ovis export lookup\nfn lookup(r:result<Route<u64>,u64>)->result<option<u64>,u64> needs{args}{"
           b"let a=try r;array_get(a.stops,0)}fn main()->unit{}")
    new = old.replace(b"stops,0", b"stops,argc()")
    changes, _, _ = compare([route, old], [route, new], 1, compiles=(None, None))
    assert changes["lookup"]["added"] == ["args"]
    print("Checked record array projections, both generic result arms, wide edits and payload scopes")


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
    omissions = []
    path = WORK / "omit.oil"
    for i, r in enumerate(entries):
        for cap in r["needs"]:
            j = len(omissions)
            path.write_text(probe(j, r, cap) + "\nfn main()->unit{}\n")
            check([path], "effect")
            omissions.append((r, cap))

    # Export each probe with its complete contract, then omit one bit at
    # a time in separate functions, including multi-capability primitives.
    headers = "".join(f"// ovis export probe{i}\n" for i in range(len(omissions)))
    complete = headers + "\n".join(probe(i, r) for i, (r, _) in enumerate(omissions))
    partial = headers + "\n".join(probe(i, r, cap) for i, (r, cap) in enumerate(omissions))
    changes, _, _ = compare([complete.encode()], [partial.encode()], len(omissions))
    for i, (_, cap) in enumerate(omissions):
        row = changes[f"probe{i}"]
        assert row["missing"] == row["declaredRemoved"] == [cap]
        assert not (row["added"] or row["removed"] or row["chainsChanged"])
    print(f"Checked {len(entries)} direct signatures, {len(handlers)} builtin handlers and {len(omissions)} omissions")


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
    for directory in ("generic-records/pass", "generic-options/pass", "match-guards/pass", "field-guards/pass", "option/pass",
                      "record-options/pass", "callbacks", "native-enums/pass", "native-cleanup", "native-interpolation"):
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
                                 ("ovis", "surface"), ("oeffects", "shapes infer diff main")]
             for name in names.split()]
    rows = roundtrip([p.read_bytes() for p in files], before=None)
    assert all(not row.get("missing") for row in rows.values())
    print(f"Checked {len(core)} compiler, model and example bundles, two negative fixtures and the analyzer itself")


def compare(before, after, regressions, *, compiles=None):
    sources = before + after
    paths = [WORK / f'diff-{i} "π".oil' for i in range(len(sources))]
    for path, src in zip(paths, sources):
        path.write_bytes(src)
    split = len(before)
    if compiles is not None:
        check(paths[:split], compiles[0])
        check(paths[split:], compiles[1])
    options = [] if len(paths) == 2 else ["--before-files", str(split)]
    status, obj = response("--json", "--diff", *options, "--", *paths)
    assert obj["schema"] == "oil.effects.diff.v1" and obj["ok"], str(obj)[:500]
    assert obj["beforeFiles"] == split
    start = 0
    for path, src, entry in zip(paths, sources, obj["files"], strict=True):
        assert path.read_bytes() == src
        assert entry == {"path": str(path), "start": start, "bytes": len(src)}
        start += len(src) + 1
    old = inspect_rows(obj["before"], sources, diff=True)
    new = inspect_rows(obj["after"], sources, diff=True)
    assert all(r["file"] < split for r in old.values())
    assert all(r["file"] >= split for r in new.values())
    # Check the shared evidence against the ordinary whole-bundle report
    # on compiler-accepted snapshots. Rebase file indices and ignore the
    # extra handler metadata.
    if compiles is not None:
        for (side, rows, files, base), error in zip(
                [("before", old, paths[:split], 0), ("after", new, paths[split:], split)], compiles):
            if error:
                continue
            full = analyze("--all", *files)
            assert obj[side + "Omitted"] == full["total"] - len(rows)
            for r in full["functions"]:
                if row_key(r, base) in rows:
                    actual = rows[row_key(r, base)]
                    assert actual["file"] == r["file"] + base
                    for key in ("byte", "declared", "inferred"):
                        assert actual[key] == r[key]
                    for step in r["via"]:
                        if "callFile" in step:
                            step["callFile"] += base
                    assert [{k: v for k, v in step.items() if k != "handler"}
                            for step in actual["via"]] == r["via"]
    current = [k for k, r in new.items() if r["export"]]
    removed = [k for k, r in old.items() if r["export"] and not new.get(k, {}).get("export")]
    changes = {r["name"]: r for r in obj["exports"]}
    assert list(changes) == current + removed
    assert len(changes) == len(obj["exports"]) == obj["total"]
    assert obj["unchanged"] == sum(r["status"] == "unchanged" for r in changes.values())
    assert obj["regressions"] == sum(r["regression"] for r in changes.values()) == regressions, obj["exports"][:5]
    assert status == int(regressions > 0)
    return changes, old, new


def chain(rows, root, cap):
    row = rows[root]
    names = [row["name"]]
    while len(names) <= len(rows):
        step, = [v for v in row["via"] if cap in v["effects"]]
        if "builtin" in step:
            return names + [step["builtin"]]
        row = rows[call_key(step)]
        names.append(step["call"])
    raise AssertionError("cycle in evidence")


def private_functions():
    # One path visits both helpers. Only the second uses a deferred handler.
    api = b'''// ovis export route
fn route()->unit needs{stdout,args}{left()}
fn main()->unit{}'''
    left = b'''// ovis export left
fn left()->unit needs{stdout,args}{helper()}
private fn helper()->unit needs{stdout,args}{print(1);right()}'''
    right = b'''// ovis export right
fn right()->unit needs{stdout,args}{helper()}
private fn helper()->unit needs{stdout,args}{let r=run(defer(emit,0),false);}
private fn emit(x:u64,on:bool)->result needs{stdout,args}{write("ok");ok(argc())}'''
    sources = [api, left, right]
    path = ["route", "left", "helper", "right", "helper", "emit", "argc"]
    rows = roundtrip([s.replace(b" needs{stdout,args}", b"") for s in sources], "--explain", "route")
    assert rows["route"]["chains"] == {"stdout": ["route", "left", "helper", "print"], "args": path}
    assert rows[1, "helper"]["missing"] == rows[2, "helper"]["missing"] == ["stdout", "args"]

    files = [WORK / f"private-{i}.oil" for i in range(3)]
    for p, src in zip(files, sources):
        p.write_bytes(src)
    for order, second in [(files, 2), (files[::-1], 1)]:
        err = analyze("--explain", "helper", *order, error="ambiguous_name")
        assert err["name"] == "helper" and err["file"] == second
    for i, end in [(1, ["print"]), (2, ["emit", "write"])]:
        rows = inspect(analyze("--explain", "helper", "--file", str(i), *files), sources)
        assert [key for key, r in rows.items() if "chains" in r] == [(i, "helper")]
        assert rows[i, "helper"]["chains"]["stdout"] == ["helper", *end]
    rows = inspect(analyze("--explain", "route", "--file", "0", *files), sources)
    assert rows["route"]["chains"]["args"] == path
    analyze("--explain", "helper", "--file", "0", *files, error="unknown_function")
    analyze("--explain", "helper", "--file", "1x", *files, error="usage")
    analyze("--explain", "helper", "--file", error="usage")
    files[0].write_bytes(b"fn main()->unit{helper()}")
    assert analyze(*files, error="unknown_call")["file"] == 0
    err = analyze("--diff", "--before-files", "1", files[2], *files, error="unknown_call")
    assert err["side"] == "after" and err["file"] == 1

    moved = [right, api, left]
    changes, old, new = compare(sources, moved, 0, compiles=(None, None))
    assert all(r["status"] == "unchanged" for r in changes.values())
    assert chain(old, "route", "args") == chain(new, "route", "args") == path
    assert old[2, "helper"]["via"][0]["handler"] == new[3, "helper"]["via"][0]["handler"] == "defer"
    edited = left.replace(b"print(1)", b'write("new")')
    changes, _, _ = compare(sources, [right, api, edited], 0, compiles=(None, None))
    assert changes["left"]["chainsChanged"] == changes["route"]["chainsChanged"] == ["stdout"]
    assert changes["right"]["status"] == "unchanged"
    direct = right.replace(b"run(defer(emit,0),false)", b"emit(0,false)")
    changes, _, _ = compare(sources, [direct, api, left], 0, compiles=(None, None))
    assert changes["right"]["chainsChanged"] == ["stdout", "args"]
    assert changes["left"]["chainsChanged"] == changes["route"]["chainsChanged"] == ["args"]

    # The two local helpers can become a single shared export. A private
    # witness must never claim that export's match, in either direction.
    shared = b'''// ovis export helper
fn helper()->unit needs{stdout,args}{print(argc())}'''
    merged = [api, left.split(b"private")[0], right.split(b"private")[0], shared]
    for before, after, status in [(sources, merged, "added"), (merged, sources, "removed")]:
        changes, _, _ = compare(before, after, 1, compiles=(None, None))
        assert changes["helper"]["status"] == status
        assert changes["left"]["chainsChanged"] == changes["route"]["chainsChanged"] == ["args"]
        assert changes["right"]["chainsChanged"] == ["stdout", "args"]
    print("Checked file-qualified explanations, private edits, repeated names in chains and reordered diffs")


def export_diffs():
    # The public union and every declaration stay unchanged. Two exports
    # begin using previously unused permissions. Only the private leaf
    # changes, replacing a stdout witness too. The compiler accepts both.
    api = b'''// ovis export render
// ovis export always
// ovis export stable
fn render()->unit needs{stdout,native,stdin}{service()}
fn always()->u64 needs{native,stdin}{read_byte()}
fn stable()->unit needs{stdout}{print(7)}
fn main()->unit{}'''
    lib = b'''// ovis export service
fn service()->unit needs{native,stdin,stdout}{compute()}
fn compute()->unit needs{native,stdin,stdout}{print(1)}
fn dormant()->unit needs{fs}{} // no LF'''
    edit = lib.replace(b"print(1)", b'write("hello");let v=read_byte();')
    changes, old, new = compare([api, lib], [edit, api], 2, compiles=(None, None))
    assert list(changes) == ["service", "render", "always", "stable"]
    for k in ("render", "service"):
        assert changes[k] == dict(name=k, status="changed", regression=True, added=["native", "stdin"],
                                  removed=[], declaredAdded=[], declaredRemoved=[], chainsChanged=["stdout"],
                                  missing=[], impureExport=False)
        assert old[k]["excess"] == ["native", "stdin"] and new[k]["excess"] == []
    assert all(changes[k]["status"] == "unchanged" for k in ("always", "stable"))
    assert "dormant" not in old and "main" not in new
    assert chain(old, "render", "stdout") == ["render", "service", "compute", "print"]
    assert chain(new, "render", "stdout") == ["render", "service", "compute", "write"]
    assert chain(new, "render", "stdin") == ["render", "service", "compute", "read_byte"]
    assert new["compute"]["file"] == 2 and new["render"]["file"] == 3
    # Reordering files, comments, columns, effect names and paths has
    # no significance. A changed suffix with the same effects is advisory.
    moved = b"// \xcf\x80\r\n" + lib.replace(b"native,stdin,stdout", b"stdout,stdin,native")
    changes, _, _ = compare([api, lib], [moved, api], 0)
    assert all(r["status"] == "unchanged" for r in changes.values())
    reroute = moved.replace(b"print(1)", b'write("edited")')
    changes, _, _ = compare([api, lib], [reroute, api], 0, compiles=(None, None))
    assert changes["render"]["chainsChanged"] == changes["service"]["chainsChanged"] == ["stdout"]
    detour = edit.replace(b"compute()", b"via_helper()", 1) + b"\nfn via_helper()->unit needs{native,stdin,stdout}{compute()}"
    changes, old, new = compare([api, edit], [api, detour], 0, compiles=(None, None))
    assert changes["render"]["chainsChanged"] == ["native", "stdin", "stdout"]
    assert chain(new, "render", "stdin") == ["render", "service", "via_helper", "compute", "read_byte"]
    changes, _, _ = compare([api, edit], [api, lib], 0)
    assert changes["render"]["removed"] == ["native", "stdin"]

    # Omit a declaration even though the body and its chain stayed fixed.
    # Also check a grant with no body evidence and an actual widening.
    omit = api.replace(b"stdout,native,stdin", b"stdout,native")
    changes, _, new = compare([api, edit], [omit, edit], 1, compiles=(None, "effect"))
    assert changes["render"]["added"] == changes["render"]["chainsChanged"] == []
    assert changes["render"]["declaredRemoved"] == new["render"]["missing"] == ["stdin"]
    changes, _, _ = compare([omit, edit], [omit, edit], 1)
    assert changes["render"]["status"] == "unchanged" and changes["render"]["regression"]
    extra = api.replace(b"stdout,native,stdin", b"stdout,native,stdin,network")
    changes, _, new = compare([api, lib], [extra, lib], 1, compiles=(None, None))
    assert changes["render"]["declaredAdded"] == ["network"] and changes["render"]["added"] == []
    assert new["render"]["excess"] == ["native", "stdin", "network"]
    commented = extra.replace(b",network", b",// review\nnetwork")
    assert compare([api, lib], [commented, lib], 1)[0] == changes
    pure = b'export fn answer()->u64{1}fn main()->unit{}'
    impure = pure.replace(b"{1}", b" needs{args}{argc()}")
    changes, _, new = compare([pure], [impure], 1, compiles=(None, "check"))
    assert changes["answer"]["impureExport"] and new["answer"]["export"] == "oil"
    assert changes["answer"]["added"] == changes["answer"]["declaredAdded"] == ["args"]
    changes, _, new = compare([pure], [pure.replace(b"1", b"argc()")], 1, compiles=(None, "effect"))
    assert changes["answer"]["missing"] == ["args"] and chain(new, "answer", "args") == ["answer", "argc"]

    # Public -> private still counts as removal when the function
    # survives in the other side's witnesses. Same rule in reverse.
    old_header = b"// ovis export send\n// ovis export print_one\n"
    new_header = b"// ovis export send\n// ovis export print_two\n// ovis export clean\n"
    body = b'''fn send()->unit needs{stdout}{print_one();print_two()}
fn print_one()->unit needs{stdout}{print(1)}
fn print_two()->unit needs{stdout}{print(2)}
fn clean()->unit{}
fn decoy()->unit needs{stdout}{write("// ovis export decoy")}
fn main()->unit{}'''
    changes, old, new = compare([old_header + body], [new_header + body], 2, compiles=(None, None))
    assert new["print_one"]["export"] is None and "decoy" not in new
    assert changes["print_one"]["status"] == "removed" and changes["print_one"]["removed"] == ["stdout"]
    assert changes["print_two"]["status"] == "added" and changes["print_two"]["added"] == ["stdout"]
    assert changes["send"]["status"] == "unchanged" and not changes["clean"]["regression"]
    changes, _, _ = compare([b"// ovis export clean\n" + body], [body], 1)
    assert changes["clean"]["status"] == "removed" and not changes["clean"]["removed"]
    assert compare([body], [b""], 0) == ({}, {}, {})

    # Same handler spelling and bitset, different activation. A dormant
    # plan has no chain. An exported typed callback receiver stays legal.
    plan = b'''// ovis export load
// ovis export apply
fn load()->result needs{native,stdin}{packed_read(0,1)}
fn apply(f:fn(u64)->u64)->u64{f(0)}
fn main()->unit{}'''
    run = plan.replace(b"packed_read(0,1)", b"let job=defer(packed_read,0);run(job,1)")
    changes, _, new = compare([plan], [run], 0, compiles=(None, None))
    assert changes["load"]["chainsChanged"] == ["native", "stdin"]
    assert new["load"]["via"] == [dict(effects=["native", "stdin"], handler="defer",
                                       builtin="packed_read", byte=run.index(b"packed_read"),
                                       runByte=run.index(b"run("))]
    idle = run.replace(b"run(job,1)", b"ok(0)")
    changes, _, _ = compare([idle], [run], 1, compiles=(None, None))
    assert changes["load"]["added"] == ["native", "stdin"]
    fare = [Path("tools/ovis/example", p).read_bytes() for p in ("vendor/fare.oil", "src/receipt.oil")]
    changes, _, _ = compare(fare, fare, 0)
    assert list(changes) == ["day_fare", "receipt"]
    print("Checked cross-module public requirements, changed witnesses, omissions, exports and deferred calls")


def diff_errors():
    for args in [(), ("a",), ("a", "b", "c"), ("--all", "a", "b"),
                 ("--before-files",), ("--before-files", "2", "a", "b"),
                 ("--before-files", "1z", "a", "b"), ("--before-files", "0", "a", "b")]:
        analyze("--diff", *args, error="usage")
    valid, bad = WORK / "valid.oil", WORK / "bad.oil"
    valid.write_bytes(b"// ovis export f\nfn f()->unit{old()}fn old()->unit{}")
    for src, code in [
        (b"fn f()->unit{old()}", "unknown_call"),
        (b"fn f()->unit needs{bogus}{}", "unknown_effect"),
        (b"fn f()->unit{f()}", "recursive_call"),
        (b"use external;fn f()->unit{}", "unresolved_import"),
        (b"fn f()->unit{let p=defer(missing,0);}", "unknown_handler"),
        (b"fn f()->unit{}fn private()->unit{unresolved()}", "unknown_call"),
    ]:
        bad.write_bytes(src)
        for side, paths in enumerate(((bad, valid), (valid, bad))):
            e = analyze("--diff", *paths, error=code)
            assert e["side"] == ("before", "after")[side] and e["file"] == side
            assert src[e["byte"]:e["endByte"]] == e["name"].encode()
            assert e["combinedByte"] == e["byte"] + side * (valid.stat().st_size + 1)
    for src, code in [
        (b"// ovis export old\nfn g()->unit{}", "unknown_export"),
        (b"// ovis export g\nprivate fn g()->unit{}", "private_export"),
        (b"// ovis export g more\nfn g()->unit{}", "invalid_export"),
        (b"// ovis export g\nexport fn g()->u64{1}", "duplicate_export"),
        (b"fn g()->unit{} // ovis export g", "misplaced_export"),
        (b"fn g()->unit{", "unclosed_body"),
    ]:
        bad.write_bytes(src)
        assert analyze("--diff", "--before-files", "1", valid, valid, bad, error=code)["file"] == str(bad)
    analyze("--diff", valid, WORK / "not-here.oil", error="open")
    # Per-file parsing cannot decide the width until the last file.
    later = WORK / "later.oil"
    later.write_bytes(b"record Full<T>(a:[u64;8],b:[option<T>;4]);")
    for pair in (b"Full<bool>,u64", b"u64,Full<bytes>"):
        bad.write_bytes(b"fn f(r:result<" + pair + b">)->unit{}")
        error = analyze("--diff", "--before-files", "1", valid, bad, later, error="result_payload_limit")
        assert error["side"] == "after" and error["name"] == "Full"
    print("Checked diff usage, per-file headers, independent resolution and refusal on either side")


def diff_depth():
    # All 16,384 roots share a suffix. Expanding a path for every row
    # would require over 134 million names on each side of this edit.
    headers = "".join(f"// ovis export f{i}\n" for i in range(16384))
    calls = "".join(f"fn f{i}()->unit needs{{stdout}}{{f{i+1}()}}" for i in range(16383))
    prefix = (headers + calls + "fn f16383()->unit needs{stdout}{").encode()
    changes, old, new = compare([prefix + b"print(1)}"], [prefix + b'write("end")}'], 0)
    assert len(changes) == len(old) == len(new) == 16384
    assert all(r["chainsChanged"] == ["stdout"] and r["status"] == "changed" for r in changes.values())
    path = [f"f{i}" for i in range(16384)]
    assert chain(old, "f0", "stdout") == path + ["print"]
    assert chain(new, "f0", "stdout") == path + ["write"]
    print("Compared 16,384 exports per snapshot with a shared changed suffix")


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
        (b"fn f(x:[u64;MISSING])->unit{}", "invalid_bound"),
        (b"fn f()->[u64;0]{[1]}", "invalid_bound"),
        (b"fn f()->unit{let a:[u64;8+1]=[0];}", "invalid_bound"),
        (b"fn f()->u64{[,1][0]}", "empty_argument"),
        (b"fn f()->u64{[0,missing()][0]}", "unknown_call"),
        (b"fn f()->u64{[0,argc(1)][0]}", "call_arity"),
        (b"fn f()->u64{array_with([1,2],0)[0]}", "call_arity"),
        (b"fn f()->u64{array_with([1,2],0,1,2)[0]}", "call_arity"),
        (b"fn f()->u64{array_with([1,2],0,missing())[1]}", "unknown_call"),
        (b"fn f()->result{array_get([1,2])}", "call_arity"),
        (b"fn f()->result{array_get([1,2],0,1)}", "call_arity"),
        (b"fn f()->result{array_get([1,missing()],0)}", "unknown_call"),
        (b"fn f()->result{array_get([1,2],missing())}", "unknown_call"),
        (b"fn f()->unit{array_set([1,2],0);}", "call_arity"),
        (b"fn f()->unit{array_set([1,2],0,1,2);}", "call_arity"),
        (b"fn f()->unit{array_set([missing()],0,1);}", "unknown_call"),
        (b"fn f()->unit{array_set([1],missing(),1);}", "unknown_call"),
        (b"fn f()->unit{array_set([1],9,missing());}", "unknown_call"),
        (b"fn f(array_set:fn(u64)->u64)->u64{array_set(0,1,2)}", "invalid_callback"),
        (b"fn f()->result<[u64;8],u64>{err(0)}", "array_result_width"),
        (b"const N:u64=8;fn f(r:result<[u64;N],u64>)->unit{}", "invalid_bound"),
        (b"fn f()->result<[u64;MISSING],u64>{err(0)}", "invalid_bound"),
        (b"fn f()->unit{let r:result<[u64;1-1],u64>=err(0);}", "invalid_bound"),
        (b"fn f()->result<[u64;1],bool>{err(true)}", "unsupported_array_payload"),
        (b"fn f()->result<u64,[u64;1]>{ok(1)}", "unsupported_array_payload"),
        (b"fn f()->result<[bool;1],u64>{err(0)}", "unsupported_array_payload"),
        (b"fn f(a:[option<bool>;5])->unit{}", "array_width"),
        (b"fn f(a:[option<bytes>;1-1])->unit{}", "invalid_bound"),
        (b"fn f()->unit{let a:[option<bool>;MISSING]=[none];}", "invalid_bound"),
        (b"fn f()->[option<u64>;1+4]{[none]}", "invalid_bound"),
        (b"fn f()->result<[option<bool>;4],u64>{err(0)}", "array_result_width"),
        (b"const N:u64=4;fn f(r:result<[option<bytes>;N],u64>)->unit{}", "invalid_bound"),
        (b"fn f()->unit{let r:result<[option<bool>;2*2],u64>=err(0);}", "invalid_bound"),
        (b"fn f(a:[option<u64>;4])->unit{let b=a;let r=array_set(b,1,none);}", "invalid_bound"),
        (b"fn f()->unit{let a=[some(1),none,none,none,none];}", "invalid_bound"),
        (b"fn f(a:[option<bool>;2])->option<bool>{a[1+1]}", "invalid_bound"),
        (b"fn f(a:[option<bool>;2])->option<bool>{a[1/0]}", "invalid_bound"),
        (b"fn f(a:[option<u64>;2],i:u64)->option<u64>{a[i]}", "invalid_bound"),
        (b"fn f(a:[option<u64>;2],i:u64)->[option<u64>;2]{array_with(a,i,none)}", "invalid_bound"),
        (b"fn f<T>(a:[option<T>;1])->unit{}", "expected_array_type"),
        (b"fn f(a:[option<option<u64>>;1])->unit{}", "expected_array_type"),
        (b"fn f()->result<[option<u64>;1],option<bool>>{err(none)}", "unsupported_array_payload"),
        (b"fn f(a:[option<bool>;1])->result<option<bytes>,u64>{array_get(a,0)}", "invalid_option"),
        (b"fn f(a:[option<bool>;2])->result<[option<bool>;1],u64>{array_set(a,0,none)}", "invalid_option"),
        (b"fn f(a:[option<u64>;2])->result{array_set(a,0,none)}", "invalid_option"),
        (b"fn f(a:[option<u64>;2])->unit{let r=array_get(a,some(0));}", "invalid_option"),
        (b"fn f(a:[option<bool>;1])->unit{let b=array_with(a,0,some(0));}", "invalid_option"),
        (b"fn f()->unit{let b=array_set([some(false)],0,some(0));}", "invalid_option"),
        (b"fn f(a:[option<bool>;1])->unit{match a[0]{some(a){}none{}}}", "shadowed_binding"),
        (b"fn f(a:[option<bool>;1])->unit{match a[0]{some(v){}none{print(v)}}}", "unknown_binding"),
        (b"fn f(a:[option<u64>;1])->result{let v=try array_get(a,0);let n=try v;ok(n)}", "invalid_binding"),
        (b"fn f()->unit{let r=array_set([some(0)],9,some(missing()));}", "unknown_call"),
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
    native_syntax()
    fold_initializers()
    collection_loops()
    generic_option_fields()
    option_results()
    native_arrays()
    checked_updates()
    option_arrays()
    record_arrays()
    plans()
    primitives()
    graph()
    corpus()
    private_functions()
    export_diffs()
    diff_errors()
    diff_depth()
    failures()
    limits()
    print("Matched response bytes on both targets" if EMULATOR else "Executed on host only")
