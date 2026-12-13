"""Check 0.3 record layouts and navigate a route across files and result arms."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

index, session, rewrite, compiler, *runner = sys.argv[1:]
files = [Path("tools/oindex/examples/routes", name + ".oil") for name in ("library", "main")]
parts = [p.read_bytes() for p in files]
source = b"\n".join(parts)


def run(tool, *args, data=b"", status=0):
    p = subprocess.run([*runner, tool, *map(str, args)], input=data, capture_output=True, timeout=15)
    assert p.returncode == status and not p.stderr, (args, p.returncode, p.stdout[:500], p.stderr)
    return p.stdout


def query(*args, data=None, error=None):
    paths = files if data is None else []
    doc = json.loads(run(index, *args, *paths, data=data or b"", status=2 if error else 0))
    assert doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error, doc
    return doc


def arguments(row, name):
    call, = [site for site in row["calls"] if site["kind"] == "call" and site["name"] == name]
    return [source[a:b] for a, b in call["arguments"]]


stops, route, missing, lookup, revise, show, main = query("--external", "--arguments", "--locals")["declarations"]
assert [f["type"] for f in route["fields"]] == ["u64", "[option<T>;STOPS]"]
assert [(s["kind"], s["target"]) for s in route["calls"]] == [("typeParameter", 1), ("const", 0)]
pair = "result<Route<u64>,Missing<bytes>>"
assert lookup["returns"] == revise["returns"] == show["parameters"][0]["type"] == pair
assert [s["target"] for s in revise["calls"] if s["kind"] == "type"] == [1, 2, 1, 2]
assert [x["name"] for x in revise["locals"]] == ["reply", "r"]
assert arguments(lookup, "Route") == [b"stops: [none, some(0), some(42)]", b"id: id"]
assert arguments(revise, "Route") == [b"stops: array_with(r.stops, 0, some(r.id))", b"..r"]
assert arguments(revise, "array_with") == [b"r.stops", b"0", b"some(r.id)"]
assert arguments(show, "array_get") == [b"r.stops", b"wrap_add(i, 1)"]
assert [(s["name"], s["target"]) for s in show["calls"] if s["kind"] == "field"] == [
    ("stops", 1), ("stops", 1), ("details", 2), ("id", 2)]
assert [r["name"] for r in query("--effect", "stdout")["declarations"]] == ["show", "main"]
assert query("--path", "revise", "STOPS")["path"] == [4, 1, 0]

# Type and field edits should leave Missing<T>, its id and its projections intact.
def edits(pos, new):
    return [e["location"]["combinedByte"] for e in query("--rename-at", pos, new)["rename"]["edits"]]


assert edits(source.index(b"T>;"), "Item") == [source.index(b"T>("), source.index(b"T>;")]
assert edits(source.index(b"r.id") + 2, "number") == [
    source.index(b"id: u64"), source.index(b"id: id"), source.index(b"r.id") + 2]
assert edits(source.index(b"Missing<bytes>"), "Failure") == [
    pos for pos in range(len(source)) if source.startswith(b"Missing", pos)]
at = source.index(b"stops[0]")
assert edits(at, "stations") == [pos for pos in range(len(source)) if source.startswith(b"stops", pos)]
loc = query("--at", at)["cursor"]["location"]
result = run(rewrite, "--rename-position", loc["file"], loc["line"], loc["column"], "stations", *files)
edited = result.split(b"\0")[1:-2:2]
assert edited == [s.replace(b"stops", b"stations") for s in parts]
assert [p.read_bytes() for p in files] == parts
requests = [{"mode": "effect", "name": "stdout"},
            {"mode": "impact", "file": 1, "byte": parts[1].index(b"stops[0]")},
            {"mode": "impact", "file": 1, "byte": parts[1].index(b"details[0]")}]
stream = b"".join(json.dumps(r).encode() + b"\n" for r in requests)
effect, ok, err = map(json.loads, run(session, *files, data=stream).splitlines())
assert [r["name"] for r in effect["declarations"]] == ["show", "main"]
assert (ok["root"], err["root"]) == ("Route", "Missing")
assert [r["distance"] for r in ok["declarations"]] == [0, 1, 1, 1, 2]
assert ok["snapshot"] == err["snapshot"] == effect["snapshot"]

# A 0.2 seed can build the tools. With --lang2 also execute the unchanged
# and migrated programs using a compiler that supports record arrays.
if compiler:
    with tempfile.TemporaryDirectory() as tmp:
        paths = [Path(tmp, p.name) for p in files]
        images = []
        for n, contents in enumerate((parts, edited)):
            for path, text in zip(paths, contents):
                path.write_bytes(text)
            flags = ["--must-use", "--strict-borrows"]
            assert json.loads(run(compiler, "check", "--json", "--all", *flags, *paths))["ok"]
            app = Path(tmp, f"app-{n}")
            run(compiler, "build", *flags, *paths, "-o", app)
            assert run(app) == b"absent\n0\n42\ninvalid 3\n7\n0\n42\ninvalid 3\nmissing\n"
            images.append(app.read_bytes())
        assert images[0] == images[1]
        print("Ran byte-identical route programs before and after the field rename with", compiler)

# The same generic result from distinct functions can be joined. Distinct
# instantiations or error records cannot authorize a projected field edit.
joined = b"""record R<T>(x:[option<T>;1]);record E<T>(x:T);record F(x:u64);
fn a()->result<R<u64>,E<bool>>{}
fn b()->result<R<u64>,E<bool>>{}
fn f()->unit{let pair=if true{a()}else{b()};match pair{err(e){e.x}ok(v){v.x}}}"""
for variant, targets in [(b"R<u64>,E<bool>", [1, 0]), (b"R<bytes>,E<bool>", []),
                         (b"R<u64>,E<bytes>", []), (b"R<u64>,F", [])]:
    data = joined.replace(b"b()->result<R<u64>,E<bool>", b"b()->result<" + variant)
    f, = query("--calls", "--name", "f", data=data)["declarations"]
    assert [s["target"] for s in f["calls"] if s["kind"] == "field"] == targets

# Check all option lengths and the transition from 15 to 16 payload words.
for scalar in (b"u64", b"bool", b"bytes"):
    for n in range(1, 5):
        ty = b"[option<" + scalar + b">;%d]" % n
        row, = query(data=b"record R(items:" + ty + b");")["declarations"]
        assert row["fields"][0]["type"] == ty.decode()
    for tail in range(1, 9):
        decl = b"record R<T>(row:[option<T>;4],tail:[u64;%d]);" % tail
        query(data=decl)
        for pair in (b"R<" + scalar + b">,u64", b"u64,R<" + scalar + b">"):
            fn = b"fn f()->result<" + pair + b">{}"
            error = "result_payload_limit" if tail == 8 else None
            query(data=decl + fn, error=error)
            query(data=fn + decl, error=error)

# An array can be the final field after a prefix of more than eight words.
prefix = b",".join(b"p%d:option<bool>" % i for i in range(5))
query(data=b"record R(" + prefix + b",tail:[u64;6]);")
query(data=b"record R(" + prefix + b",tail:[u64;7]);", error="record_word_limit")
query(data=b"record R(" + prefix + b");", error="record_word_limit")
query(data=b"record R(a:[u64;1]," + b",".join(b"v%d:bool" % i for i in range(8)) + b");", error="field_limit")
query(data=b"record R(x:[u64;7]);enum E{Wrap(R)}")
query(data=b"record R(x:[u64;8]);enum E{Wrap(R)}", error="expected_variant_type")
query(data=b"record R(x:[u64;8],y:[u64;8]);fn f()->unit{let r:result<R,u64>=g();}", error="result_payload_limit")
query(data=b"record R<T>(x:[option<T>;4]);fn f()->result<R<u64>,R<bytes>>{}")
query(data=b"record R<T>(x:[option<T>;1]);fn f()->result<u64,R>{}", error="type_argument_count")
query(data=b"enum E{Fail(u64)}fn f()->result<u64,E<bool>>{}", error="type_argument_count")
named = b"record R<T>(x:[option<T>;3]);enum E{Fail(u64)}fn f()->result<R<bool>,E>{}"
f, = query("--calls", "--name", "f", data=named)["declarations"]
assert [s["target"] for s in f["calls"]] == [0, 1]

for rhs in (b"R", b"R<u64>", b"option<R>", b"[R;1]", b"[option<R>;2]"):
    data = b"record R(prev:" + rhs + b");"
    assert query(data=data, error="recursive_record_layout")["error"]["byte"] == data.index(b"prev")
for ty in (b"slice", b"u8", b"i64", b"Unknown", b"T"):
    query(data=b"fn f()->result<R<" + ty + b">,u64>{}", error="invalid_type_argument")
    query(data=b"fn f()->result<u64,R<" + ty + b">>{}", error="invalid_type_argument")
query(data=b"record R<T>(x:[option<U>;1]);", error="expected_option_payload")
query(data=b"record R<T,U>(x:[option<T>;1]);", error="unused_type_parameter")
query(data=b"record R(x:[option<slice>;1]);", error="expected_option_payload")

# The tag and array widths include checked constant expressions. Ignoring
# an intermediate overflow or operator precedence could admit a wider row.
constants = b"const MASK:u64=15;const N:u64=1+2*3;const M:u64=((N&5)^4)|2;"
query(data=constants + b"record R(a:[option<bool>;M],b:[u64;(MASK-1)/2%8+1],x:u64,y:u64);")
query(data=constants + b"record R(a:[option<bool>;M],b:[u64;(MASK-1)/2%8+1],x:u64,y:u64,z:u64);",
      error="record_word_limit")
for bad in (b"0", b"9", b"1/0", b"2%0", b"0-1+4", b"18446744073709551616",
            b"18446744073709551615+2", b"18446744073709551615*2&3", b"MISSING"):
    query(data=b"record R(a:[u64;" + bad + b"]);", error="array_field_width")
    query(data=b"const N:u64=" + bad + b";record R(a:[u64;N]);", error="array_field_width")
query(data=b"record R(a:[option<bytes>;5]);", error="array_field_width")
print("Verified record array widths, concrete result payloads, route navigation and scoped edits")
