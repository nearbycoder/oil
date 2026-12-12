"""Navigate a two-module array program, its snapshot and a lowered frame."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

index, session, rewrite, compiler, lowered, *runner = sys.argv[1:]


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

# Rebuild the proposed cross-file edit on the same target that planned it.
loc = rotate["calls"][-1]["location"]
edited = run(rewrite, "--rename-position", 1, loc["line"], loc["column"], "END", *files).split(b"\0")
assert edited[1:-2:2] == [part.replace(b"LAST", b"END") for part in parts]
assert [p.read_bytes() for p in files] == parts
with tempfile.TemporaryDirectory() as tmp:
    copies = [Path(tmp, p.name) for p in files]
    images = []
    for version, contents in enumerate((parts, edited[1:-2:2])):
        for path, content in zip(copies, contents):
            path.write_bytes(content)
        image = Path(tmp, f"program-{version}")
        flags = ["--must-use", "--strict-borrows"]
        assert json.loads(run(compiler, "check", "--json", *flags, *copies))["ok"]
        run(compiler, "build", *flags, *copies, "-o", image)
        assert run(image) == b"42\n"
        images.append(image.read_bytes())
    assert images[0] == images[1]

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
