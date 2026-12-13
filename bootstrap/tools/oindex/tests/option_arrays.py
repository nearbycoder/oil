"""Check option array signatures, scoped edits and the edited program's trace."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

index, session, rewrite, lower, seed, staged, *runner = sys.argv[1:]


def run(tool, *args, data=b"", status=0):
    cmd = [*runner, tool, *map(str, args)]
    p = subprocess.run(cmd, input=data, capture_output=True, timeout=15)
    assert p.returncode == status and not p.stderr, (cmd, p.returncode, p.stdout[:500], p.stderr)
    return p.stdout


def query(*args, data=b"", error=None):
    doc = json.loads(run(index, *args, data=data, status=2 if error else 0))
    assert doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error, doc
    return doc


# The result comma belongs to the annotation. The semicolon in either
# type must leave the outer row visible through the entire initializer.
for scalar in ("u64", "bool", "bytes"):
    for n in range(1, 5):
        array = f"[option<{scalar}>;{n}]"
        for ty in [array, f"result<{array},u64>"]:
            src = f"fn copy(row:{ty},i:u64)->{ty}{{let row:{ty}=row;row}}".encode()
            if n == 4 and ty != array:
                query(data=src, error="array_result_width")
                continue
            row, = query("--external", data=src)["declarations"]
            assert [p["type"] for p in row["parameters"]] == [ty, "u64"]
            assert row["returns"] == ty and not row["calls"]
            edits = query("--rename-at", src.index(b"row:"), "input", data=src)["rename"]["edits"]
            assert [e["location"]["byte"] for e in edits] == [src.index(b"row:"), src.index(b"row;")]

for ty, code in [
    *[(f"[{item};1]", "expected_array_type") for item in
      ("option<T>", "option<slice>", "option<option<bool>>", "option<u64>=", "option<u8>")],
    ("[option<bool>;N+]", "expected_array_type"),
    ("[option<bytes>;0]", "array_width"), ("[option<u64>;5]", "array_width"),
    ("result<[option<bytes>;18446744073709551616],u64>", "array_result_width"),
    ("result<[option<bool>;4],u64>", "array_result_width"),
    ("result<[option<T>;1],u64>", "unsupported_array_payload"),
    ("result<[option<bool>;1],option<bool>>", "unsupported_array_payload"),
    ("result<[option<bytes>;1],bool>", "unsupported_array_payload"),
    ("result<u64,[option<u64>;1]>", "unsupported_array_payload"),
]:
    for template in ("fn f(x:{0})->unit{{}}", "fn f()->{0}{{}}", "fn f()->unit{{let r:{0}=x;}}"):
        query(data=template.format(ty).encode(), error=code)
query(data=b"fn f<T>(a:[option<T>;1])->T{}", error="expected_array_type")
assert query(data=b"record R(a:[option<bytes>;1]);")["declarations"][0]["fields"][0]["type"] == "[option<bytes>;1]"
query(data=b"export fn f()->[option<u64>;2]{}", error="unsupported_array_export")
query(data=b"fn f()->result<[option<bool>;1],u64>={}", error="expected_result_close")
for suffix, code in [(b">=r;", "expected_assignment"), (b"==r;", "expected_initializer"), (b"=;", "expected_initializer")]:
    query(data=b"fn f()->unit{let x:result<[option<bool>;1],u64>" + suffix + b"}", error=code)

# Contextual names in the element and error types must never become
# reads of a same-named constant or parameter. The width is a real read.
for name in (b"result", b"option", b"bool", b"u64"):
    template = (b"const KEY:u64=1;fn f(a:[option<bool>;KEY])->result<[option<bool>;KEY],u64>{"
                b"let r:result<[option<bool>;KEY],u64>=array_set(a,KEY,none);r}")
    src = template.replace(b"KEY", name)
    edits = query("--rename", name.decode(), "SIZE", data=src)["rename"]["edits"]
    for e in reversed(edits):
        loc = e["location"]
        src = src[:loc["byte"]] + e["newText"].encode() + src[loc["endByte"]:]
    assert src == template.replace(b"KEY", b"SIZE")
    src = (b"fn f(KEY:u64)->unit{let a:[option<bool>;1]=[none];"
           b"let r:result<[option<bool>;1],u64>=array_set(a,KEY,none);}").replace(b"KEY", name)
    edits = query("--rename-at", src.index(name + b":"), "index", data=src)["rename"]["edits"]
    assert [e["location"]["byte"] for e in edits] == [src.index(name + b":"), src.rindex(name)]

files = [Path("tools/oindex/examples/arrays", name + ".oil") for name in ("width", "slots")]
parts = [path.read_bytes() for path in files]
source = b"\n".join(parts)
rows = query("--external", "--arguments", "--locals", *files)["declarations"]
last, width, receive, offset, replacement, relay, show, update, main = rows
assert [(s["name"], s["target"]) for s in relay["calls"]] == [("WIDTH", width["id"]), ("LAST", last["id"])]
assert [d["name"] for d in query("--effect", "stdout", *files)["declarations"]] == [
    "receive", "offset", "replacement", "show", "update", "main"]
assert [s["name"] for s in update["calls"][:6]] == ["WIDTH", "WIDTH", "array_set", "receive", "offset", "replacement"]
call = update["calls"][2]
assert call["target"] is None and [source[a:b] for a, b in call["arguments"]] == [
    b"receive(original)", b"offset(i)", b"replacement()"]
for operand in (receive, offset, replacement):
    assert query("--path", "main", operand["name"], *files)["path"] == [main["id"], update["id"], operand["id"]]
read, miss = [c for c in main["calls"] if c["name"] == "array_get"]
assert [source[a:b] for a, b in read["arguments"]] == [b"array_with(labels, LAST, none)", b"LAST"]
assert [source[a:b] for a, b in miss["arguments"]] == [b"labels", b"18446744073709551615"]

# Start from the length in the local result. The context and rewrite
# must include both types in relay and preserve the order of the files.
loc = update["calls"][1]["location"]
pos = loc["file"], loc["line"], loc["column"]
assert query("--position", *pos, *files)["declarations"][0]["id"] == width["id"]
req = {"mode": "impact", "file": 1, "byte": loc["byte"]}
impact = json.loads(run(session, *files, data=json.dumps(req).encode() + b"\n"))
assert [d["name"] for d in impact["declarations"]] == ["WIDTH", "receive", "relay", "update", "main"]
assert impact["declarations"][2]["signature"] == (
    "fn relay(input: result<[option<bytes>; WIDTH], u64>) -> result<[option<bytes>; (LAST + 1)], u64>")
edited = run(rewrite, "--rename-position", *pos, "SLOTS", *files).split(b"\0")[1:-2:2]
assert edited == [s.replace(b"WIDTH", b"SLOTS") for s in parts]

with tempfile.TemporaryDirectory() as tmp:
    # A record label and two private helpers coexist with a length and a
    # builtin. Position queries select only the helper in the calling file.
    extras = [Path(tmp, name + ".oil") for name in ("left", "right")]
    for p in extras:
        p.write_text(f"fn {p.stem}()->u64{{Label(WIDTH:array_set(WIDTH)).WIDTH}}\n"
                     "private fn array_set(n:u64)->u64{n}\n")
    extras[0].write_text("record Label(WIDTH:u64);\n" + extras[0].read_text())
    bundle = [*files, *extras]
    native, left, right = query("--external", "--refs", "array_set", *bundle)["declarations"]
    assert native["calls"][0]["target"] is None
    assert left["calls"][0]["target"] != right["calls"][0]["target"]
    for file, owner in enumerate((left, right), 2):
        site, = owner["calls"]
        loc = site["location"]
        at = file, loc["line"], loc["column"]
        helper, = query("--position", *at, *bundle)["declarations"]
        assert helper["id"] == site["target"] and helper["private"]
        edits = query("--rename-position", *at, "step", *bundle)["rename"]["edits"]
        assert [e["location"]["file"] for e in edits] == [file, file]
    plan = query("--rename", "WIDTH", "SLOTS", *bundle)["rename"]
    assert [e["location"]["byte"] for e in plan["edits"] if e["location"]["file"] >= 2] == [
        p.read_bytes().index(b"array_set(WIDTH") + len(b"array_set(") for p in extras]

    expected = (b"0\nfalse\nabsent\n18446744073709551615\nrow index value length 0\nlength 3\n"
                b"row index value 18446744073709551615\nlength 3\n")
    flags = ["--must-use", "--strict-borrows"]
    for mode, compiler in (("lowered", seed), ("native", staged)):
        if not compiler:
            continue
        images = []
        for i, version in enumerate((parts, edited, [s.replace(b"> =", b">=") for s in parts])):
            if mode == "lowered":
                flat = b"\n".join(version).replace(b"use width;", b"")
                version = [subprocess.check_output([lower], input=flat, timeout=15)]
            paths = [Path(tmp, p.name) for p in files[:len(version)]]
            for p, data in zip(paths, version):
                p.write_bytes(data)
            image = Path(tmp, f"{mode}-{i}")
            assert json.loads(run(compiler, "check", "--json", "--all", *flags, *paths))["ok"]
            run(compiler, "build", *flags, *paths, "-o", image)
            assert run(image) == expected
            images.append(image.read_bytes())
        assert len(set(images)) == 1
print("Verified option array scopes, positions and byte-identical rewrites via", "oarray and native" if staged else "oarray")
