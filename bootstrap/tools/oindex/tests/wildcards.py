"""Check cursor selection and bounded agent rewrites against the same index."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


index, context, rewrite, compiler, *runner = sys.argv[1:]


def run(tool, *args, status=0):
    proc = subprocess.run([*runner, tool, *map(str, args)], capture_output=True, timeout=15)
    assert proc.returncode == status and not proc.stderr, (args, proc.returncode, proc.stdout[:500])
    return proc.stdout


def query(tool, *args, error=None):
    doc = json.loads(run(tool, *args, status=2 if error else 0))
    assert doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error and "rename" not in doc, doc
    return doc


with tempfile.TemporaryDirectory() as folder:
    lib, app = (Path(folder) / name for name in ("lib.oil", "app.oil"))
    definitions = b"const _:u64=4;enum E{N(u64)}"
    source = b"""fn score(e:E)->u64{match e{E.N(n) if n>0{n}
_ // no payload
{_}}}
fn ignore(e:E)->u64{match e{_{0}}}
fn test_value()->bool{score(E.N(0))==4}
fn test_ignored()->bool{ignore(E.N(0))==0}
fn main()->unit{let n=ignore(E.N(0));}"""
    lib.write_bytes(definitions)
    app.write_bytes(source)
    files = lib, app
    query(compiler, "check", "--strict-borrows", "--json", *files)
    marker = (1, 2, 1)
    read = (1, 3, 2)
    base = len(definitions) + 1
    offset = base + source.index(b"_ //")
    hit = query(index, "--at", offset, *files)
    assert hit == query(index, "--position", *marker, *files)
    assert hit["cursor"] == {"kind": "enclosing", "owner": 2, "combinedByte": offset}
    for tool in (index, rewrite):
        query(tool, "--rename-position", *marker, "limit", *files, error="rename_not_found")
    for mode in ("--impact", "--deps"):
        query(context, mode, "--position", *marker, *files, error="no_symbol")

    # Only score actually reads the constant. A spurious edge from ignore
    # would also add main to the impact set and pollute the test selection.
    score, = query(index, "--refs", "_", *files)["declarations"]
    site, = score["calls"]
    assert site["kind"] == "const" and site["location"]["combinedByte"] == base + source.index(b"{_}") + 1
    edges = query(index, "--graph", *files)["edges"]
    assert [e for e in edges if e["to"] == 0] == [
        {"from": 2, "to": 0, "sites": 1, "firstByte": site["location"]["combinedByte"]}]
    impact = query(context, "--impact", "--position", *read, *files)
    assert impact["cursor"] == query(index, "--position", *read, *files)["cursor"]
    assert [d["name"] for d in impact["declarations"]] == ["_", "score", "test_value"]
    assert impact["tests"] == ["test_value"]
    assert [d["name"] for d in query(context, "--deps", "ignore", *files)["declarations"]] == ["E", "ignore"]

    # Exactly two edits grow the candidate by two bytes. Counting either
    # marker as a read would overrun the agent's combined source budget.
    padded = source.ljust(2097152 - base - 2)
    app.write_bytes(padded)
    candidate = run(rewrite, "--rename-position", *read, "__", *files)
    assert candidate.split(b"\0") == [bytes(lib), definitions.replace(b"_", b"__"),
                                       bytes(app), padded.replace(b"{_}", b"{__}"), b"", b""]
    query(rewrite, "--rename", "_", "___", *files, error="source_limit")
    assert (lib.read_bytes(), app.read_bytes()) == (definitions, padded)

    # Start at the compiler's exact diagnostic. Renaming a shadowing
    # definition repairs the draft, while an unbound read has no target.
    for fragment, issue in [
        (b"fn f(e:E,borrow _:slice)->u64{match e{_{borrow _=_;slice_len(_)}}}", "shadowed binding"),
        (b"fn f(e:E,_:fn()->u64)->u64{match e{E.N(_) if _>0{_} _{_()}}}", "shadowed binding"),
        (b"fn f(e:E)->u64{match e{E.N(n) if n>0{n} _{n}}}", "unknown binding"),
        (b"fn f(e:E)->u64{match e{_{_}}}", "unknown binding"),
    ]:
        app.write_bytes(b"enum E{N(u64)}" + fragment + b"fn main()->unit{}")
        report = json.loads(run(compiler, "check", "--strict-borrows", "--json", app, status=2))
        diagnostic, = report["diagnostics"]
        assert diagnostic["message"] == issue, report
        pos = (0, diagnostic["line"], diagnostic["column"])
        if issue == "unknown binding":
            query(index, "--rename-position", *pos, "inner", app, error="rename_not_found")
        else:
            path, repaired, end, tail = run(rewrite, "--rename-position", *pos, "inner", app).split(b"\0")
            assert path == bytes(app) and not end and not tail
            app.write_bytes(repaired)
            query(compiler, "check", "--strict-borrows", "--json", app)
            query(index, "--rename-at", diagnostic["byte"], "_", app, error="rename_conflict")

print("Verified wildcard navigation, shadowing and bounded agent rewrites")
