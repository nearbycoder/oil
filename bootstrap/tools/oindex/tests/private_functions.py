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

    # A callback parameter would capture a native operation, as would a
    # shared helper in another file. Check the site before adding any
    # same-named declarations that could also cause a conflict.
    native = b"""fn offset()->u64 needs{stdout}{print(1);1}
fn read(f:fn(u64)->u64)->u64 needs{stdout}{
    let pair=[10,20];
    match array_get(array_with(pair,1,f(41),),offset(),){ok(n){n}err(i){i}}
}
fn inc(x:u64)->u64{wrap_add(x,1)}
fn main()->unit needs{stdout}{print(read(inc));print(custom())}"""
    a.write_bytes(native)
    b.write_text("fn custom()->u64{42}")
    flags = ("--must-use", "--strict-borrows")
    query(compiler, "check", "--json", *flags, a, b)
    for name in ("array_get", "array_with"):
        at = native.index(name.encode())
        for selector in [("--rename", "custom"), ("--rename-at", native.index(b"f:"))]:
            error = query(index, *selector, name, a, b, error="rename_conflict")["error"]
            assert error["combinedByte"] == at
        query(index, "--rename-at", at, "fresh", a, b, error="rename_not_found")

    # Each private function is called directly and passed by name before
    # its declaration. Calls inside apply belong to its parameters alone.
    local = b"""fn custom()->u64{
    let n=array_with(array_get(10,),);
    apply(array_get,array_with,n)
}
fn apply(array_get:fn(u64)->u64,array_with:fn(u64)->u64,n:u64)->u64{
    array_with(array_get(n))
}
private fn array_get(n:u64)->u64{wrap_add(n,1)}
private fn array_with(n:u64)->u64{wrap_add(n,15)}"""
    b.write_bytes(local)
    query(compiler, "check", "--json", *flags, a, b)
    app = Path(tmp, "array-calls")
    run(compiler, "build", *flags, a, b, "-o", app)
    assert run(app) == b"1\n42\n42\n"
    assert [r["name"] for r in query(index, "--effect", "stdout", a, b)["declarations"]] == [
        "offset", "read", "main"]
    assert [r["name"] for r in query(index, "--impact", "offset", a, b)["declarations"]] == [
        "offset", "read", "main"]
    for name, args in [("array_get", [b"array_with(pair,1,f(41),)", b"offset()"]),
                       ("array_with", [b"pair", b"1", b"f(41)"])]:
        refs = query(index, "--unresolved", "--arguments", "--refs", name, a, b)
        read, custom = refs["declarations"]
        builtin, = read["calls"]
        assert builtin["target"] is None and refs["unresolved"][0]["sites"] == 1
        assert [native[x:y] for x, y in builtin["arguments"]] == args
        call, callback = custom["calls"]
        assert len(call["arguments"]) == 1
        impact = query(index, "--impact", name, a, b)["declarations"]
        assert [(r["name"], r["distance"]) for r in impact] == [("main", 2), ("custom", 1), (name, 0)]
        assert call["target"] == callback["target"] == impact[-1]["id"]
        edits = query(index, "--rename", name, "step", a, b)["rename"]["edits"]
        assert [(e["kind"], e["location"]) for e in edits] == [
            ("call", call["location"]), ("callback", callback["location"]), ("definition", impact[-1]["location"])]
        param = local.index(name.encode() + b":")
        edits = query(index, "--rename-at", len(native) + 1 + param, "cb", a, b)["rename"]["edits"]
        assert [(e["kind"], e["location"]["byte"]) for e in edits] == [
            ("definition", param), ("read", local.index(name.encode() + b"(", param))]

    # A checked update in one module must stay external when another
    # module declares a private helper, callback and field named array_set.
    checked = [Path("tools/oindex/examples/arrays", name + ".oil") for name in ("width", "checked")]
    source = b"\n".join(p.read_bytes() for p in checked)
    at = source.index(b"array_set(")
    error = query(index, "--rename", "replacement", "array_set", *checked, error="rename_conflict")
    assert error["error"]["combinedByte"] == at
    query(index, "--rename-at", at, "step", *checked, error="rename_not_found")
    b.write_text("""record Label(array_set:u64);
fn custom()->u64{
    let part=Label(array_set:array_set(40,));
    apply(array_set,part.array_set)
}
fn apply(array_set:fn(u64)->u64,n:u64)->u64{array_set(n)}
private fn array_set(n:u64)->u64{wrap_add(n,1)}""")
    bundle = [*checked, b]
    refs = query(index, "--unresolved", "--arguments", "--refs", "array_set", *bundle)
    show, custom = refs["declarations"]
    unresolved, = refs["unresolved"]
    assert (unresolved["sites"], unresolved["callers"]) == (1, 1)
    native_call, = show["calls"]
    assert native_call["target"] is None and native_call["location"]["combinedByte"] == at
    assert [source[x:y] for x, y in native_call["arguments"]] == [
        b"receive(original)", b"offset(i)", b"replacement()"]
    assert source[at:native_call["callEnd"]] == b"array_set(receive(original), offset(i), replacement(),)"
    assert [(s["kind"], s["target"]) for s in custom["calls"]] == [
        ("field", 8), ("call", 11), ("callback", 11), ("field", 8)]
    call = custom["calls"][1]
    hit, = query(index, "--position", *position(call["location"]), *bundle)["declarations"]
    assert hit["id"] == call["target"] and hit["private"]
    edits = query(index, "--rename", "array_set", "step", *bundle)["rename"]["edits"]
    assert [(e["kind"], e["location"]["file"]) for e in edits] == [
        ("call", 2), ("callback", 2), ("definition", 2)]
    assert [r["name"] for r in query(index, "--effect", "stdout", *bundle)["declarations"]] == [
        "receive", "offset", "replacement", "show", "main"]
    for operand in ("receive", "offset", "replacement"):
        assert [(r["name"], r["distance"]) for r in query(index, "--impact", operand, *bundle)["declarations"]] == [
            (operand, 0), ("show", 1), ("main", 2)]
    # Rebuild after a private rename. The field and callback parameter
    # still have the original spelling and must retain their own meanings.
    a.write_text("fn main()->unit needs{stdout}{print(custom())}")
    revised = run(rewrite, "--rename-position", *position(call["location"]), "step", *bundle).split(b"\0")
    assert revised[1:4:2] == [path.read_bytes() for path in checked]
    c.write_bytes(revised[5])
    assert c.read_bytes().count(b"array_set") == 5
    for helper in (b, c):
        app = Path(tmp, "shadow-" + helper.stem)
        query(compiler, "check", "--json", *flags, a, helper)
        run(compiler, "build", *flags, a, helper, "-o", app)
        assert run(app) == b"42\n"

print("Verified file-local calls, callbacks, models and scoped rewrites against the native compiler")
