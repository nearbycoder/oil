"""Navigate a checked 0.4 program, replay exact rename plans and compare the images."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

index, session, context, rewrite, compiler, target, *runner = sys.argv[1:]
files = [Path("tools/oindex/examples/readings", name + ".oil") for name in ("library", "main")]
parts = [p.read_bytes() for p in files]
source = b"\n".join(parts)


def run(tool, *args, data=b"", status=0):
    p = subprocess.run([*runner, tool, *map(str, args)], input=data, capture_output=True, timeout=20)
    assert p.returncode == status and not p.stderr, (args, p.returncode, p.stdout[:500], p.stderr[:500])
    return p.stdout


def query(*args, data=None, error=None):
    paths = files if data is None else []
    doc = json.loads(run(index, *args, *paths, data=data or b"", status=2 if error else 0))
    assert doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error and "rename" not in doc, doc
        return doc["error"]
    return doc


report = query("--external", "--unresolved", "--arguments", "--locals")
stop, reading, passengers, summarize, finish, show, plain_format, main = report["declarations"]
assert [p["name"] for p in reading["typeParameters"]] == ["Data", "Problem"]
assert [(v["name"], v["type"]) for v in reading["variants"]] == [
    ("Missing", None), ("Found", "Data"), ("Fault", "Problem"), ("Closed", None)]
assert summarize["parameters"][0]["type"] == "Reading<Stop,bytes>"
assert [s["name"] for s in summarize["calls"] if s["kind"] == "pattern"] == [
    "Found", "Found", "Fault", "Missing", "Missing", "Closed"]
assert [(s["name"], s["target"]) for s in summarize["calls"] if s["kind"] == "field"] == [
    ("active", 0), ("count", 0)]
assert [(s["name"], s["sites"], s["callers"]) for s in report["unresolved"]] == [
    ("format", 2, 2), ("print", 4, 3)]
assert query("--path", "main", "passengers")["path"] == [7, 3, 2]
assert [(e["from"], e["to"], e["sites"]) for e in query("--graph")["edges"]] == [
    (3, 1, 13), (3, 0, 4), (3, 2, 1), (7, 4, 1), (7, 5, 3), (7, 3, 2),
    (7, 1, 4), (7, 0, 4), (7, 6, 1)]


def arguments(row, name):
    return [[source[a:b] for a, b in s["arguments"]] for s in row["calls"] if s["name"] == name]


assert arguments(summarize, "format") == [[b"100", b"32", b'f"{{West}} {try passengers(s.count)}"']]
assert arguments(main, "summarize") == [[b"Reading<Stop, bytes>::Found(Stop(count: on_exit, active: true))"],
                                        [b"Reading.Missing"]]
assert arguments(main, "finish") == [[b"on_exit"]]
assert arguments(main, "format") == [[b"100", b"32", b'f"next {format(on_exit)}"'], [b"on_exit"]]
empty, = [s for s in main["calls"] if s["name"] == "Missing"]
assert empty["kind"] == "variant" and "arguments" not in empty and "callEnd" not in empty

requests = []
for site, name in [(b"count)}", "Stop"), (b"Missing if", "Reading"),
                   (b"passengers(s.count)", "passengers"), (b"finish(on_exit)", "finish")]:
    hit = query("--at", source.index(site))
    assert hit["cursor"]["kind"] == "reference" and hit["declarations"][0]["name"] == name
    loc = hit["cursor"]["location"]
    requests.append({"mode": "impact", "file": loc["file"], "byte": loc["byte"]})
    impact = json.loads(run(context, "--impact", "--position", loc["file"], loc["line"], loc["column"], *files))
    assert impact["declarations"][0]["name"] == name
stream = b"".join(json.dumps(r).encode() + b"\n" for r in requests)
replies = list(map(json.loads, run(session, *files, data=stream).splitlines()))
assert [r["root"] for r in replies] == ["Stop", "Reading", "passengers", "finish"]
assert len({r["snapshot"] for r in replies}) == 1

# A plain call to format still names the function. The marker and literal
# text are not references, even with an on_exit binding in scope.
for site in (b"on_exit finish", b"format(100", b"West}}"):
    query("--rename-at", source.index(site), "other", error="rename_not_found")
for site, new in [(b"Data)", "Problem"), (b"Missing if", "Closed"), (b"count)}", "active")]:
    query("--rename-at", source.index(site), new, error="rename_conflict")


def edited(site, new, role, count):
    pos = source.index(site)
    plan = query("--rename-at", pos, new)["rename"]
    assert plan["kind"] == role and len(plan["edits"]) == count, plan
    spans = [e["location"] for e in plan["edits"]]
    loc, = (s for s in spans if s["combinedByte"] == pos)
    old = site[:loc["endByte"] - loc["byte"]]
    expected = parts.copy()
    for s in reversed(spans):
        f, a, b = s["file"], s["byte"], s["endByte"]
        assert expected[f][a:b] == old
        expected[f] = expected[f][:a] + new.encode() + expected[f][b:]
    result = run(rewrite, "--rename-position", loc["file"], loc["line"], loc["column"], new, *files)
    assert result.split(b"\0") == [bytes(files[0]), expected[0], bytes(files[1]), expected[1], b"", b""]
    return expected


with tempfile.TemporaryDirectory() as temp:
    paths = [Path(temp, f.name) for f in files]
    original = None
    versions = [parts, edited(b"Data)", "Payload", "typeParameter", 2),
                edited(b"Missing if", "Empty", "variant", 4), edited(b"Found(s)", "Loaded", "variant", 4),
                edited(b"Stop, bytes", "Station", "record", 5), edited(b"Reading<Stop", "Arrival", "enum", 10),
                edited(b"count)}", "total", "field", 3), edited(b"s.count", "entry", "pattern", 3),
                edited(b"on_exit = ", "pending", "let", 5), edited(b"format(on_exit)", "tally", "function", 2),
                edited(b"finish(on_exit)", "report", "function", 2), edited(b"passengers(s.count)", "load", "function", 2)]
    for n, parts_after in enumerate(versions):
        for path, contents in zip(paths, parts_after):
            path.write_bytes(contents)
        assert json.loads(run(compiler, "check", "--json", "--all", "--checked", *paths))["ok"]
        binary = Path(temp, f"app-{n}")
        run(compiler, "build", "--checked", *paths, "-o", binary, "--target", target)
        assert run(binary) == "{West} 42\nabsent\nnext 42\nλ ready\ndone 42\n".encode()
        if original is None:
            original = binary.read_bytes()
        assert binary.read_bytes() == original, n
assert [f.read_bytes() for f in files] == parts

# Same-named fields must follow the actual generic payload, including
# inferred constructors, both result arms, try, joins and guarded patterns.
projections = b"""record R(x:u64);record Q(x:u64);enum E<T>{Some(T),None}
fn a(x:result<E<R>,E<Q>>) -> result<u64,E<Q>>{
 let item=try x; match item {E.Some(r) if r.x>0 {ok(r.x)} _ {ok(0)}}
}
fn b()->u64{let item=E.Some(R(2));match item{E.Some(r){r.x} E.None{0}}}
fn c()->u64{let item=if true{E.Some(Q(2))}else{E.None};match item{E.Some(r){r.x} E.None{0}}}
fn d(x:result<E<R>,E<Q>>)->u64{match x{ok(v){match v{E.Some(r){r.x} E.None{0}}}
 err(w){match w{E.Some(q){q.x} E.None{0}}}}}
fn e()->u64{let x=E<R>.Some(R(2));match x{E::Some(y){y.x} E.None{0}}}"""
rows = query("--calls", data=projections)["declarations"]
assert [[s["target"] for s in row["calls"] if s["kind"] == "field"] for row in rows[3:]] == [
    [0, 0], [0], [1], [0, 1], [0]]
# Only the first branch supplies the instance for a following bare tag.
# An incompatible payload or other explicit type slot must block edits.
join = (b"record R(x:u64);record Q(x:u64);enum E<A,B>{Left(A),Right(B),None}"
        b"fn f()->u64{let e=if true{E<R,bytes>.Left(R(1))}else{OTHER};"
        b"match e{E.Left(r){r.x} _ {0}}}")
for other, fields in [(b"E.None", [0]), (b'E.Right("ok")', [0]), (b"E.Left(R(2))", [0]),
                      (b"E.Left(Q(2))", []), (b"E.Left(2)", []), (b"E<R,bool>.None", [])]:
    row, = query("--calls", "--name", "f", data=join.replace(b"OTHER", other))["declarations"]
    assert [c["target"] for c in row["calls"] if c["kind"] == "field"] == fields
graph = Path("tests/native-enums/pass/graph.oil").read_bytes()
calls = query("--calls", "--arguments", data=graph)["declarations"][1]["calls"]
assert [c["target"] for c in calls if c["kind"] == "callback"] == [4, 4]
assert [len(c["arguments"]) for c in calls if c["name"] == "apply"] == [2, 2]
assert [c["kind"] for c in calls if c["name"] == "Left"] == ["variant"]
messages = Path("tests/native-interpolation/messages.oil").read_bytes()
calls = query("--calls", data=messages)["declarations"][0]["calls"]
assert [c["name"] for c in calls] == ["trace"] * 5
quoted = b'''fn f(n:u64)->u64{n}
fn main()->unit{print(f"f(0) {{f(1)}} {f(2) // } f(3)
} {if true { write(f"{f(4)}"); "}" } else { "{" }}")}'''
plan = query("--rename-at", quoted.index(b"f(2)"), "read", data=quoted)["rename"]
assert [e["location"]["byte"] for e in plan["edits"]] == [quoted.index(t) for t in (b"f(n", b"f(2)", b"f(4)")]

# Ordinary invocations use the callback. Direct templates keep native
# output semantics and must survive a rename of the callback parameter.
outputs = b'''fn show(print:fn(u64)->unit,write:fn(u64)->unit)->unit needs{stdout}{
    print(1);write(2);print(f"{3}");write(f"{4}")
}'''
row, = query("--external", "--arguments", data=outputs)["declarations"]
assert [(c["name"], c["target"], c["location"]["byte"]) for c in row["calls"]] == [
    ("print", None, outputs.index(b"print(f")), ("write", None, outputs.index(b"write(f"))]
for name in (b"print", b"write"):
    pos = outputs.index(name + b":fn")
    plan = query("--rename-at", pos, "output", data=outputs)["rename"]
    assert [e["location"]["byte"] for e in plan["edits"]] == [pos, outputs.index(name + b"(")]
    query("--rename-at", outputs.index(name + b"(f"), "output", data=outputs, error="rename_not_found")

for data, code in [
    (b"enum E<T>{Empty}", "unused_type_parameter"),
    (b"enum E<T,T>{Some(T)}", "duplicate_type_parameter"),
    (b"enum E<T>{Some(T)}record T(x:u64);", "ambiguous_type_parameter"),
    (b"const T:u64=1;enum E<T>{Some(T)}", "ambiguous_type_parameter"),
    (b"enum E<T>{Some(Q)}", "expected_variant_type"),
    (b"enum E<T>{Some(T)}fn f(x:E)->unit{}", "type_argument_count"),
    (b"enum E<T>{Some(T)}fn f()->unit{E<bool,u64>.Some(true)}", "type_argument_count"),
    (b"record Wide(a:[u64;7]);enum E<T>{Some(T)}fn f(x:result<E<Wide>,u64>)->unit{}", "result_payload_limit"),
]:
    query(data=data, error=code)
for expr, code, token in [
    (b'print(f"{}")', "empty_interpolation", b"{"),
    (b'write(f"bad }")', "unexpected_interpolation_close", b"}"),
    (b'print(f"{1:02}")', "unsupported_format_specifier", b":"),
    (b'print(f"{1;2}")', "expected_single_expression", b";"),
    (b'print(f"{try x}")', "unsupported_interpolation_try", b"try"),
    (b'format(1,f"x")', "expected_format_arguments", b'f"'),
    (b'let x=f"{1}";', "expected_interpolation_call", b'f"'),
    (b'print(f"{1")', "unclosed_interpolation", b'f"'),
    (b'on_exit finish(1)', "expected_semicolon", b"}"),
    (b'on_exit finish;', "expected_exit_call", b"finish"),
    (b'on_exit print(f"x");', "expected_interpolation_call", b'f"'),
]:
    prefix = b"fn f()->unit{"
    data = prefix + expr + b"}"
    assert query(data=data, error=code)["byte"] == data.index(token, len(prefix))
print("Verified generic enum, interpolation and cleanup navigation, diagnostics and byte-identical edits on", target)
