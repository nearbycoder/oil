"""Navigate native arrays, optional readings, snapshots and a lowered frame."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

index, session, rewrite, compiler, lowered, staged, *runner = sys.argv[1:]


def run(tool, *args, data=b""):
    p = subprocess.run([*runner, tool, *map(str, args)], input=data, capture_output=True, timeout=15)
    assert p.returncode == 0 and not p.stderr, (args, p.returncode, p.stdout[:500], p.stderr)
    return p.stdout


files = [Path("tools/oindex/examples/arrays", name + ".oil") for name in ("width", "main")]
parts = [path.read_bytes() for path in files]
source = b"\n".join(parts)


def query(*args):
    return json.loads(run(index, *args, *files))


report = query("--arguments", "--locals")
last, width, rotate, inc, main = report["declarations"]
assert [p["type"] for p in rotate["parameters"]] == ["[u64;WIDTH]", "fn(u64)->u64"]
assert rotate["returns"] == "[u64;(LAST+1)]"
assert [(s["kind"], s["target"]) for s in rotate["calls"]] == [("const", n) for n in (1, 0, 1, 0)]
assert [(s["kind"], s["target"]) for s in main["calls"]] == [
    ("const", 1), ("call", 2), ("call", 3), ("callback", 3), ("const", 1)]
outer, inner = main["calls"][1:3]
assert [source[a:b] for a, b in outer["arguments"]] == [b"[0, inc(40),]", b"inc"]
assert [source[a:b] for a, b in inner["arguments"]] == [b"40"]
assert source[outer["location"]["combinedByte"]:outer["callEnd"]] == b"rotate([0, inc(40),], inc)"
assert [(e["from"], e["to"], e["sites"]) for e in query("--graph")["edges"]] == [
    (1, 0, 1), (2, 1, 2), (2, 0, 2), (4, 1, 2), (4, 2, 1), (4, 3, 2)]

# The initializer still sees the function. Only the final projection
# belongs to the newly bound array, even with a semicolon in its type.
local = query("--rename-at", source.rindex(b"inc["), "words")["rename"]
assert [e["location"]["combinedByte"] for e in local["edits"]] == [
    source.index(b"inc:"), source.rindex(b"inc[")]
assert [e["kind"] for e in query("--rename", "inc", "step")["rename"]["edits"]] == [
    "definition", "call", "callback"]

# Use both the length and the subscript as cursors in the same snapshot.
digest = hashlib.sha256(b"".join(bytes(p) + b"\0" + data + b"\0" for p, data in zip(files, parts))).hexdigest()
requests = [{"mode": "snapshot"}, {"mode": "deps", "name": "main", "snapshot": digest}]
for site in rotate["calls"]:
    loc = site["location"]
    assert query("--position", loc["file"], loc["line"], loc["column"])["declarations"][0]["id"] == site["target"]
    requests.append({"mode": "impact", "file": 1, "byte": loc["byte"], "snapshot": digest})
data = b"".join(json.dumps(req).encode() + b"\n" for req in requests)
snapshot, deps, *impacts = map(json.loads, run(session, *files, data=data).splitlines())
assert snapshot["snapshot"] == digest and snapshot["tokens"] == report["tokens"]
assert [d["distance"] for d in deps["declarations"]] == [2, 1, 1, 1, 0]
assert deps["declarations"][2]["signature"] == "fn rotate(pair: [u64; WIDTH], f: fn(u64) -> u64) -> [u64; (LAST + 1)]"
assert [row["root"] for row in impacts] == ["WIDTH", "LAST", "WIDTH", "LAST"]
assert [[d["id"] for d in row["declarations"]] for row in impacts] == [[1, 2, 4], [0, 1, 2, 4]] * 2


def check_programs(oil, files, expected, *versions):
    with tempfile.TemporaryDirectory() as tmp:
        copies = [Path(tmp, p.name) for p in files]
        images = []
        for version, contents in enumerate(versions):
            for path, content in zip(copies, contents):
                path.write_bytes(content)
            image = Path(tmp, f"program-{version}")
            flags = ["--must-use", "--strict-borrows"]
            assert json.loads(run(oil, "check", "--json", "--all", *flags, *copies))["ok"]
            run(oil, "build", *flags, *copies, "-o", image)
            assert run(image) == expected
            images.append(image.read_bytes())
        assert len(set(images)) == 1


# Rebuild the proposed cross-file edit on the same target that planned it.
loc = rotate["calls"][-1]["location"]
edited = run(rewrite, "--rename-position", 1, loc["line"], loc["column"], "END", *files).split(b"\0")
assert edited[1:-2:2] == [part.replace(b"LAST", b"END") for part in parts]
assert [p.read_bytes() for p in files] == parts
check_programs(compiler, files, b"42\n", parts, edited[1:-2:2])

checked = [files[0], files[1].with_name("checked.oil")]
trace = b"array index value 42\n20\narray index value 18446744073709551615\n20\n"
check_programs(compiler, checked, trace, [p.read_bytes() for p in checked])

# Keep array lengths, all three optional successes and an ordinary second
# parameter navigable together. A call in show should resolve in osession too.
files = [files[0], files[1].with_name("optional.oil")]
parts = [p.read_bytes() for p in files]
source = b"\n".join(parts)
_, width, reading, above, label, show, main = query("--external", "--arguments", "--locals")["declarations"]
assert [f["returns"] for f in (reading, above, label)] == [
    f"result<option<{item}>,u64>" for item in ("u64", "bool", "bytes")]
assert [p["type"] for p in above["parameters"]] == [reading["returns"], "u64"]
assert label["parameters"][0]["type"] == above["returns"]
assert [s["target"] for s in show["calls"]] == [width["id"], reading["id"], above["id"], label["id"], None, None, None]
site = show["calls"][2]
assert [source[a:b] for a, b in site["arguments"]] == [b"sample", b"40"]
assert query("--path", "main", "above")["path"] == [main["id"], show["id"], above["id"]]
loc = site["location"]
hit, = query("--position", 1, loc["line"], loc["column"])["declarations"]
assert hit["id"] == above["id"]
request = {"mode": "impact", "file": 1, "byte": loc["byte"]}
impact = json.loads(run(session, *files, data=json.dumps(request).encode() + b"\n"))
assert [d["name"] for d in impact["declarations"]] == ["above", "show", "main"]
assert impact["declarations"][0]["signature"] == (
    "fn above(input: result<option<u64>, u64>, limit: u64) -> result<option<bool>, u64>")

# The two value bindings belong to different arms. Renaming the outer
# success must leave the error payload and the nested some binding alone.
assert [(s["kind"], s["name"]) for s in show["locals"]] == [
    ("let", "sample"), ("let", "flag"), ("let", "status"), ("ok", "value"), ("some", "text"), ("err", "value")]
loc = show["locals"][3]["location"]
edited = run(rewrite, "--rename-position", 1, loc["line"], loc["column"], "item", *files).split(b"\0")[1:-2:2]
assert edited == [parts[0], parts[1].replace(b"ok(value)", b"ok(item)").replace(b"match value", b"match item")]
assert [p.read_bytes() for p in files] == parts
if staged:
    check_programs(staged, checked, trace, [p.read_bytes() for p in checked])
    compact = [parts[0], parts[1].replace(b"> = ", b">=")]
    check_programs(staged, files, b"missing\nhigh\nnormal\n18446744073709551615\n", parts, edited, compact)
    print("Verified byte-identical optional readings after a scoped rename and compact bindings with", staged)

# oarray still emits ordinary record, field and helper references.
rows = json.loads(run(index, "--arguments", lowered))["declarations"]
frame = rows[0]
assert frame["kind"] == "record" and len(frame["fields"]) == 7
checksum = next(r for r in rows if r["name"] == "checksum")
assert checksum["parameters"][0]["type"] == frame["name"]
assert [s["kind"] for s in checksum["calls"]] == ["type", "const", "call"]
assert len(checksum["calls"][-1]["arguments"]) == 2
assert any(s["kind"] == "field" and s["target"] == frame["id"] for r in rows for s in r["calls"])
print("Verified native array snapshots, call spans, executable rewrites and lowered frame links")

# A collection source contributes ordinary calls and projections. Keep its
# wrappers out of the graph, then rename one item through the agent adapter.
visits = Path("tests/native-iteration/visits.oil")
source = visits.read_bytes()
report = json.loads(run(index, "--external", "--unresolved", "--arguments", "--locals", visits))
stops, load, city, show, main = report["declarations"]
assert [(s["name"], s["kind"]) for s in show["locals"]] == [("offset", "for"), ("b", "for")]
assert [s["name"] for s in main["locals"] if s["kind"] == "for"] == [
    "i", "count", "item", "n", "b", "ignored", "b"]
assert [(s["kind"], s["target"]) for s in main["calls"] if s["target"] is not None] == [
    ("call", load["id"]), ("field", stops["id"]), ("call", city["id"]), ("call", show["id"])]
assert not {"bytes", "slice", "in"} & {s["name"] for s in report["unresolved"]}
loc = main["locals"][1]["location"]
edited = run(rewrite, "--rename-position", 0, loc["line"], loc["column"], "riders", visits).split(b"\0")[1:-2:2]
assert edited == [source.replace(b"count in", b"riders in").replace(b"match count", b"match riders")]
check_programs(compiler, [visits], visits.with_suffix(".out").read_bytes(), [source], edited)
print("Verified native collection links and byte-identical iteration after an item rename")
