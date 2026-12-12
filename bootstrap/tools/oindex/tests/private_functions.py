"""Check file-local links and agent rewrites against the staged native compiler."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

index, context, rewrite, compiler, *runner = sys.argv[1:]


def run(tool, *args, status=0):
    p = subprocess.run([*runner, tool, *map(str, args)], capture_output=True, timeout=15)
    assert p.returncode == status and not p.stderr, (args, p.returncode, p.stdout[:500], p.stderr)
    return p.stdout


def query(tool, *args, error=None):
    doc = json.loads(run(tool, *args, status=2 if error else 0))
    assert doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error and "rename" not in doc, doc
    return doc


def position(loc):
    return loc["file"], loc["line"], loc["column"]


# The callback and the generic call are forward references on the right.
# Their names also occur in the last file, which is first in each hash chain.
files = [Path("tests/private-functions", name + ".oil") for name in ("main", "right", "left")]
parts = [p.read_bytes() for p in files]
rows = query(index, "--calls", *files)["declarations"]
assert [r["id"] for r in rows if r.get("private")] == [3, 4, 7, 8]
assert all(not r["exported"] for r in rows if r.get("private"))
assert [(s["name"], s["target"]) for s in rows[0]["calls"]] == [("private", 5), ("left", 9), ("right", 2)]
assert "private" not in rows[5] and rows[5]["parameters"][0]["name"] == "private"
ordinary = query(index, "--rename", "private", "increment", *files)["rename"]
assert [e["kind"] for e in ordinary["edits"]] == ["call", "definition"]
edges = query(index, "--graph", *files)["edges"]
assert [(e["from"], e["to"]) for e in edges if rows[e["to"]].get("private")] == [
    (2, 3), (3, 4), (8, 7), (9, 8)]
for owner, adjust, pick in [(2, 3, 4), (9, 8, 7)]:
    assert rows[owner]["calls"][1]["target"] == adjust and rows[adjust]["calls"][0]["target"] == pick
    assert query(index, "--path", rows[owner]["name"], "pick", *files)["path"] == [owner, adjust, pick]
    for caller, site, target, kind in [(owner, 1, adjust, "callback"), (adjust, 0, pick, "call")]:
        ref = rows[caller]["calls"][site]
        assert ref["kind"] == kind
        loc = ref["location"]
        hit, = query(index, "--position", *position(loc), *files)["declarations"]
        assert hit["id"] == target and hit["location"]["file"] == loc["file"]
        assert b"\n".join(parts)[hit["start"]:hit["bodyStart"]].startswith(b"private fn ")
        plan = query(index, "--rename-at", loc["combinedByte"], "changed", *files)
        assert plan == query(index, "--rename-position", *position(hit["location"]), "changed", *files)
        assert [e["location"] for e in plan["rename"]["edits"]] == sorted(
            [hit["location"], loc], key=lambda p: p["byte"])
        query(index, "--rename", ref["name"], "changed", *files, error="ambiguous_name")

# Use the same cursor in the two consumers of the shared planner and graph.
pos = position(rows[2]["calls"][1]["location"])
impact = query(context, "--impact", "--position", *pos, *files)
assert [r["id"] for r in impact["declarations"]] == [0, 2, 3]
expected = [parts[0], parts[1].replace(b"adjust", b"increase"), parts[2]]
result = run(rewrite, "--rename-position", *pos, "increase", *files).split(b"\0")
assert result[:-2:2] == list(map(bytes, files)) and result[1:-2:2] == expected
with tempfile.TemporaryDirectory() as tmp:
    copies = [Path(tmp, p.name) for p in files]
    images = []
    for i, sources in enumerate((parts, expected)):
        for path, data in zip(copies, sources):
            path.write_bytes(data)
        app = Path(tmp, f"app-{i}")
        run(compiler, "build", *copies, "-o", app)
        assert run(app) == b"22\n42\n"
        images.append(app.read_bytes())
    assert images[0] == images[1]

    # A shared declaration may span files. Visibility follows the token,
    # even when two calls occur in different fragments of one body.
    a, b, c = copies
    a.write_text("private fn hidden()->unit{} fn shared()->unit{hidden();")
    b.write_text("hidden(); apply(hidden); defer(hidden,1); and_then(x,hidden); recover(x,hidden)}"
                 "fn apply(f:fn()->unit)->unit{f()} model M{step hidden;}")
    report = query(index, "--unresolved", "--refs", "hidden", a, b)
    caller, model = report["declarations"]
    sites = caller["calls"] + model["calls"]
    assert [s["kind"] for s in sites] == ["call", "call", "callback", "defer", "and_then", "recover", "model"]
    assert [s["target"] for s in sites] == [0] + [None] * 6
    assert report["unresolved"][0]["sites"] == 6
    query(index, "--rename-position", *position(sites[1]["location"]), "fresh", a, b, error="rename_not_found")
    plan = query(index, "--rename", "hidden", "fresh", a, b)["rename"]
    assert [e["location"]["file"] for e in plan["edits"]] == [0, 0]
    a.write_text("private fn hidden()->unit{}")
    b.write_text("private fn fresh()->unit{}")
    c.write_text("private fn other()->unit{} fn shared()->unit{fresh()} model M{step other;}")
    query(index, "--rename", "hidden", "fresh", a, b, c)
    query(index, "--rename", "other", "fresh", a, b, c, error="rename_conflict")
    query(index, "--rename", "shared", "hidden", a, b, c, error="rename_conflict")
    query(index, "--rename", "hidden", "shared", a, b, c, error="rename_conflict")
    local = query(index, "--rename", "other", "hidden", a, b, c)["rename"]
    assert [e["kind"] for e in local["edits"]] == ["definition", "model"]
    assert all(e["location"]["file"] == 2 for e in local["edits"])
    c.write_text("private fn other()->unit{} private fn fresh()->unit{}")
    query(index, "--rename", "other", "fresh", a, b, c, error="rename_conflict")

print("Verified file-local calls, callbacks, models and scoped rewrites against the native compiler")
