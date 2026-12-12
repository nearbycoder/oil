"""Exercise ocycle on real stage diagnostics and corruptions of those diagnostics."""
from collections import deque
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys

tmp, host, other, emulator = sys.argv[1:]
WORK = Path(tmp)
CPUS = {host: []}
if emulator:
    CPUS[other] = [emulator]
EXAMPLES = Path("tools/ocycle/examples")
CHECKS = 0


def run(command, data=b"", status=0):
    p = subprocess.run(command, input=data, capture_output=True, timeout=60)
    assert p.returncode == status and not p.stderr, (command[:8], p.returncode, p.stderr, p.stdout[:400])
    return p.stdout


def tool(*args, data=b"", error=None):
    global CHECKS
    if not isinstance(data, bytes):
        data = json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode()
    results = [run([*runner, WORK / cpu, *args], data, 2 if error else 0)
               for cpu, runner in CPUS.items()]
    assert results[0] == results[-1], args
    CHECKS += 1
    raw = results[0]
    if args[0] == "--help" or (args[0] == "snapshot" and not error):
        return raw
    assert raw.count(b"\n") == 1 and raw.endswith(b"\n") and len(raw) <= 65536, raw[:300]
    obj = json.loads(raw)
    if error:
        assert obj["ok"] is False and obj["error"]["code"] == error, (error, obj)
        assert obj["schema"] in {"oil.index.v1", "oil.cycle.v1"}
        assert obj.keys() == {"schema", "ok", "error"}
    else:
        assert obj["ok"] is True and obj["schema"] == "oil.cycle.v1"
        assert "edits" not in obj
    return obj


def check(paths, *, clean=False, detail=True):
    reports = []
    for cpu, runner in CPUS.items():
        flags = ["--detail"] if detail else []
        raw = run([*runner, WORK / f"oil-{cpu}", "check", "--json", *flags, *paths],
                  status=0 if clean else 2)
        obj = json.loads(raw)
        assert obj["schema"] == "oil.check.v1" and obj["ok"] is clean
        if not clean:
            assert len(obj["diagnostics"]) == 1
        reports.append(raw)
    if not clean:
        assert reports[0] == reports[-1]
    return reports[0]


def digest(paths):
    h = hashlib.sha256()
    for p in paths:
        h.update(os.fsencode(p) + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def snapshot(paths):
    sha = digest(paths)
    assert tool("snapshot", "--", *paths) == (sha + "\n").encode()
    return sha


def inspect(paths, raw, sha, offset=0, limit=12):
    """Compare compiler spans, page boundaries and positions in the actual files."""
    report = json.loads(raw)
    trace = report["diagnostics"][0]["cycle"]
    result = tool("context", sha, "--offset", str(offset), "--limit", str(limit), "--",
                  *paths, data=raw)
    assert digest(paths) == result["snapshot"] == sha
    sources = [p.read_bytes() for p in paths]
    starts = [sum(len(s) + 1 for s in sources[:i]) for i in range(len(paths))]
    files = {row["id"]: row for row in result["files"]}
    functions = {row["id"]: row for row in result["functions"]}
    assert list(files) == sorted(files) and len(files) == len(result["files"])
    assert list(functions) == sorted(functions) and len(functions) == len(result["functions"])
    endpoints, used = set(), set()

    def span(row, name):
        f = row["file"]
        used.add(f)
        assert files[f] == dict(id=f, path=str(paths[f]), start=starts[f])
        data = sources[f]
        b = row["byte"]
        assert data[b:row["endByte"]] == name.encode()
        assert row["line"] == data[:b].count(b"\n") + 1
        assert row["column"] == b - data[:b].rfind(b"\n")
        return dict(file=str(paths[f]), byte=b, endByte=row["endByte"], line=row["line"],
                    column=row["column"], combinedByte=starts[f] + b)

    def expand(edge, index=None):
        a, b = edge["caller"], edge["callee"]
        caller = functions[edge["callerId"]]
        callee = functions[edge["calleeId"]]
        assert (caller["name"], callee["name"]) == (a, b)
        for row in (caller, callee):
            endpoints.add(row["id"])
            if "private" in row:
                assert row["private"] is True and row["file"] == edge["file"]
        if index is not None:
            # Also check the caller against the incoming edge, even off page.
            assert span(caller, a) == trace[index - 1]["declaration"]
        return dict(span(edge, b), caller=a, callee=b, kind=edge["kind"],
                    declaration=span(callee, b))

    back = result["backEdge"]
    assert expand(back, len(trace) - 1) == trace[-1]
    assert result["cycleLength"] == len(trace) and result["offset"] == offset
    assert [expand(e, i) for i, e in enumerate(result["path"], offset)] == trace[:-1][offset:offset + limit]
    assert result["nextOffset"] == (offset + limit if offset + limit < len(trace) - 1 else None)
    for e in result["otherSites"] + result["fromMain"]:
        expand(e)
    assert len(result["otherSites"]) == min(4, result["otherSiteCount"])
    assert len(result["fromMain"]) == min(4, result["mainDistance"] or 0)
    for row in functions.values():
        span(row, row["name"])
    assert endpoints == functions.keys() and used == files.keys()
    if result["excerpt"] is not None:
        at = result["excerpt"]["byte"]
        text = result["excerpt"]["text"].encode()
        assert sources[back["file"]][at:at + len(text)] == text
        assert at <= back["byte"] < back["endByte"] <= at + len(text)
        assert len(text) <= 128 + len(back["callee"]) and b"\n" not in text
    return result


def example(name, filenames, replacement, expected):
    folder = EXAMPLES / name
    paths = [folder / filename for filename in filenames]
    imports = name == "invoice"
    sha = snapshot(paths)
    raw = check(paths[:1] if imports else paths)
    result = inspect(paths, raw, sha)
    back = result["backEdge"]
    assert result["mainDistance"] == result["samePairSites"] == 1
    assert result["componentSize"] == result["cycleLength"] and not result["otherSites"]
    if imports:
        assert result["cycleLength"] == 2 and result["path"][0]["caller"] == "invoice"
        guide = (EXAMPLES.parent / "README.md").read_text()
        shown = json.loads(guide.split("```json\n", 1)[1].split("\n```", 1)[0])
        assert shown == {key: result[key] for key in ("cycleLength", "backEdge", "excerpt", "path")}
        tool("snapshot", *paths[:2], error="missing_import")
        tool("context", sha, *paths[::-1], data=raw, error="stale_snapshot")
    else:
        assert result["path"] == [] and result["cycleLength"] == 1
        assert back == dict(caller="quadruple", callee="quadruple", callerId=1, calleeId=1,
                            kind="callback", file=0, byte=129, endByte=138, line=7, column=11)
        assert result["excerpt"]["text"] == "    twice(quadruple, n)"
        tool("context", snapshot(paths[:1]), paths[0], data=raw, error="unresolved_site")

    # Only the test harness edits, on a temporary copy using the verified name span.
    copied = WORK / ("fixed-" + name)
    shutil.copytree(folder, copied)
    selected = copied / paths[back["file"]].name
    source = selected.read_bytes()
    selected.write_bytes(source[:back["byte"]] + replacement + source[back["endByte"]:])
    roots = [copied / p.name for p in (paths[:1] if imports else paths)]
    clean = check(roots, clean=True)
    fixed = [copied / p.name for p in paths]
    tool("context", snapshot(fixed), *fixed, data=clean, error="no_cycle")
    for cpu, runner in CPUS.items():
        output = WORK / f"{name}-{cpu}"
        run([*runner, WORK / f"oil-{cpu}", "build", "--strict-borrows", "--must-use",
             *roots, "-o", output])
        assert run([*runner, output]) == expected
    assert digest(paths) == sha


def fixture(texts):
    folder = WORK / 'traces "λ"\\\t'
    folder.mkdir(exist_ok=True)
    paths = [folder / f"part{i}.oil" for i in range(len(texts))]
    for path, text in zip(paths, texts):
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return paths


def cases():
    # Two explicit roots precede imports. A shared dependency loads
    # once, with the visit order different from combined byte order.
    paths = fixture(["use part2; use part3; fn main()->unit{root()} fn root()->unit{bridge()}",
                     "fn unused()->unit{}", "use part3; fn bridge()->unit{child()}",
                     "fn child()->unit{root()}"])
    sha = snapshot(paths)
    raw = check(paths[:2])
    result = inspect(paths, raw, sha)
    assert [e["caller"] for e in result["path"]] == ["child", "root"]
    assert result["backEdge"]["caller"] == "bridge"
    assert [f["id"] for f in result["files"]] == [0, 2, 3]
    tool("snapshot", *paths[:-1], error="missing_import")
    reordered = [paths[0], paths[1], paths[3], paths[2]]
    tool("context", snapshot(reordered), *reordered, data=raw, error="unresolved_site")

    for texts, kinds in [
        (["fn main()->unit{main()}"], ["call"]),
        (["fn main()->unit{} fn a(n:u64,s:bool)->result{let p=defer(b,n);ok(n)}",
          "fn b(n:u64,s:bool)->result{let p=and_then(recover(defer(okay,n),okay),c);ok(n)}",
          'fn c(n:u64,s:bool)->result{let p=recover(and_then(defer(okay,len(")")),okay),a);ok(n)}',
          "fn okay(n:u64,s:bool)->result{ok(n)}"], ["defer", "and_then", "recover"]),
        (["fn main()->unit{outer()} fn outer()->unit{widget0018()}", "",
          'fn widget0018()->unit{let text="widget0102()"; // widget0018()',
          'widget0102();widget0102();widget0018()}\r\nfn last()->unit{\nlet x="λ😀"; widget0018()}',
          "fn widget0102()->unit{last()} fn unrelated()->unit{unrelated()}"], ["call"] * 3),
        (["fn apply(x:u64,f:fn(u64)->u64)->u64{f(x)} fn main()->unit{}",
          "fn left(x:u64)->u64{right(x)} fn right(x:u64)->u64{apply(wrap_add(1,x),left)}"],
         ["call", "callback"]),
        (["record Row(n:u64);enum Event { Step(Row) } fn main()->unit{}",
          "fn Step(e:Event)->Row{match e{Event.Step(v) if v.n>0{Row(n:1,..Step(e))} _ {Row(0)}}}"],
         ["call"]),
        (['fn main()->unit{let x="' + "λ😀" * 25 + '"; main();let y="' + "😀λ" * 25 + '";}'], ["call"]),
        ([b'fn main()->unit{main()} // \xff'], ["call"]),
    ]:
        paths = fixture(texts)
        sha = snapshot(paths)
        raw = check(paths)
        result = inspect(paths, raw, sha)
        assert [e["kind"] for e in [*result["path"], result["backEdge"]]] == kinds
        if len(texts) == 5:
            assert result["mainDistance"] == 2 and result["otherSiteCount"] == 2
            assert result["componentSize"] == 3
        if isinstance(texts[0], bytes):
            assert result["excerpt"] is None
        elif len(kinds) == 3 and "defer" in kinds:
            assert result["mainDistance"] is None
        else:
            assert result["excerpt"] is not None


def private_functions():
    def pairs(edges):
        return [(e["callerId"], e["calleeId"]) for e in edges]

    # Three helpers share a name. Only two belong to the cycle, and the
    # callback positions in the two private apply signatures differ.
    paths = fixture([
        "use part1; use part2; fn main()->unit{let a=step(0);}\n"
        "private fn step(x:u64)->u64{left(x)}",
        "private fn step(x:u64)->u64{right(x);left(x)}\n"
        "fn left(x:u64)->u64{apply(step,x);step(x)}\n"
        "private fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}",
        "private fn step(x:u64)->u64{left(x);left(x)}\n"
        "fn right(x:u64)->u64{apply(x,step);step(x)}\n"
        "private fn apply(x:u64,f:fn(u64)->u64)->u64{f(x)}",
    ])
    sha = snapshot(paths)
    raw = check(paths[:1])
    result = inspect(paths, raw, sha)
    trace = result["path"] + [result["backEdge"]]
    assert pairs(trace) == [(2, 6), (6, 5), (5, 3), (3, 2)]
    assert [e["kind"] for e in trace] == ["call", "callback"] * 2
    assert result["componentSize"] == 4 and result["samePairSites"] == 2
    assert pairs(result["otherSites"]) == [(2, 3), (3, 2), (5, 3), (6, 5)]
    assert pairs(result["fromMain"]) == [(0, 1), (1, 3)]
    assert [(r["id"], r["file"]) for r in result["functions"] if r.get("private")] == [
        (1, 0), (2, 1), (5, 2)]

    # Both declarations have identical names and file-local coordinates.
    # Substituting one for the other must fail even outside the page.
    report = json.loads(raw)
    issue = report["diagnostics"][0]
    edges = issue["cycle"]
    edges[1]["declaration"] = issue["declaration"]
    tool("context", sha, "--limit", "1", *paths, data=report, error="location_mismatch")
    # Each remaining site is real. The shorter chain closes by spelling
    # alone, from part2's step through left to part1's step.
    issue["cycle"] = edges[2:]
    tool("context", sha, *paths, data=report, error="invalid_cycle")
    paths[2].write_bytes(paths[2].read_bytes().replace(b"fn step", b"fn copy"))
    tool("context", sha, *paths, data=raw, error="stale_snapshot")
    tool("context", snapshot(paths), *paths, data=raw, error="unresolved_site")

    # A shared body straddles files. Two calls by the very same caller
    # resolve to different private functions at their respective sites.
    paths = fixture(["fn main()->unit{dispatch()} private fn step()->unit{dispatch()} "
                     "fn dispatch()->unit{step();", "step()} private fn step()->unit{dispatch()}"])
    sha = snapshot(paths)
    result = inspect(paths, check(paths), sha)
    assert pairs(result["path"]) == [(2, 1)] and pairs(result["otherSites"]) == [(2, 3), (3, 2)]
    assert result["componentSize"] == 3 and result["samePairSites"] == 1

    # IDs stay tied to the complete index when pages omit declarations.
    texts = ["record Item(n:u64); fn main()->unit{} fn base(n:u64,s:bool)->result{ok(n)}"]
    for src, dest, plan in [("a", "b", "defer(step,n)"), ("b", "c", "and_then(defer(base,n),step)"),
                            ("c", "a", "recover(defer(base,n),step)")]:
        texts.append(f"private fn step(n:u64,s:bool)->result{{{dest}(n,s)}}\n"
                     f"fn {src}(n:u64,s:bool)->result{{let p={plan};ok(n)}}")
    paths = fixture(texts)
    sha = snapshot(paths)
    raw = check(paths)
    result = inspect(paths, raw, sha)
    assert pairs(result["path"]) == [(3, 6), (6, 5), (5, 8), (8, 7), (7, 4)]
    assert result["backEdge"]["kind"] == "defer"
    for i, kind in [(1, "and_then"), (3, "recover")]:
        page = inspect(paths, raw, sha, i, 1)
        assert page["path"] == [result["path"][i]] and page["path"][0]["kind"] == kind
        assert page["backEdge"] == result["backEdge"] and len(page["functions"]) == 4


def graph_checks():
    # Compute the component by reachability in both directions, independently
    # of the tool's two-pass DFS. Retain repeated calls as separate sites.
    rng = random.Random(412)
    for case in range(12):
        jumps = [[1], [2], [3], [4], [5], [6], [7], [8], [6, 6, 9], [7], [10]]
        if case:
            jumps = [rng.choices(range(18), k=rng.randrange(5)) for _ in range(18)]
            jumps[1].append(1)
        names = ["main", *(f"f{i}" for i in range(1, len(jumps)))]
        graph = {a: [names[j] for j in targets] for a, targets in zip(names, jumps)}
        paths = fixture(["".join(f"fn {a}()->unit{{" + "".join(f"{b}();" for b in deps) + "}\n"
                                 for a, deps in graph.items())])
        sha = snapshot(paths)
        raw = check(paths)
        result = inspect(paths, raw, sha)
        trace = result["path"] + [result["backEdge"]]
        members = {e["caller"] for e in trace}

        def reachable(root):
            seen, queue = {root: []}, deque([root])
            while queue:
                a = queue.popleft()
                for b in graph[a]:
                    if b not in seen:
                        queue.append(b)
                        seen[b] = seen[a] + [(a, b)]
            return seen

        back = result["backEdge"]
        root = back["callee"]
        group = {a for a in reachable(root) if root in reachable(a)}
        pairs = [(a, b) for a, deps in graph.items() for b in deps if a in group and b in group]
        assert result["componentSize"] == len(group)
        assert result["samePairSites"] == pairs.count((back["caller"], root))
        for e in trace:
            pairs.remove((e["caller"], e["callee"]))
        assert result["otherSiteCount"] == len(pairs)
        assert [(e["caller"], e["callee"]) for e in result["otherSites"]] == pairs[:4]
        entry = next((p for a, p in reachable("main").items() if a in members), None)
        assert result["mainDistance"] == (len(entry) if entry is not None else None)
        assert [(e["caller"], e["callee"]) for e in result["fromMain"]] == (entry or [])[-4:]


def rejections():
    assert b"check --json --detail" in tool("--help")
    for args in [("snapshot",), ("context",), ("unknown",), ("snapshot", "--bad"),
                 ("context", "x" * 64, "--limit", "0"), ("context", "x" * 64, "--limit", "65"),
                 ("context", "x" * 64, "--offset", "-1"), ("context", "x" * 64, "--offset")]:
        tool(*args, error="usage")

    paths = fixture(["fn main()->unit{a()}\nfn a()->unit{b()}\nfn b()->unit{c()}",
                     'fn c()->unit{let label="a()";a();a()} // a()', "fn unused()->unit{}"])
    sha = snapshot(paths)
    raw = check(paths)
    report = json.loads(raw)
    issue = report["diagnostics"][0]
    args = ["context", sha, *paths]
    result = inspect(paths, raw, sha)
    assert result["samePairSites"] == 2 and result["otherSiteCount"] == 1
    # Re-encoding including paths, escaped field names and whitespace is harmless.
    escaped = json.dumps(report, indent=2).replace('"callee"', r'"c\u0061llee"').encode()
    assert tool(*args, data=escaped) == result
    tool(*args, data=check(paths, detail=False), error="detail_required")
    tool(*args, error="missing_report")
    tool(*args, data=b"[" * 17 + b"]" * 17, error="report_limit")
    tool("context", sha, "--offset", "3", *paths, data=raw, error="invalid_offset")
    for data in (raw[:-4], raw * 2, b" ", b"{", b'"\xff"', b'"\\ud800"', raw + b"\0"):
        tool(*args, data=data, error="invalid_json")
    for data in (None, [], {}, dict(report, ok=True), dict(report, schema="oil.check.v2"),
                 dict(report, diagnostics=[]), dict(report, diagnostics=[issue, issue]),
                 dict(report, diagnostics={}), dict(report, extra=0),
                 raw.replace(b'"ok":', br'"o\u006b":false,"ok":'),
                 raw.replace(b'"caller":', br'"c\u0061ller":"a","caller":')):
        tool(*args, data=data, error="invalid_report")
    for field, value, error in [
        ("cycle", [], "invalid_cycle"), ("cycle", {}, "invalid_report"),
        ("cycle", issue["cycle"][1:], "invalid_cycle"),
        ("cycle", issue["cycle"][::-1], "invalid_cycle"),
        ("message", "other", "invalid_report"), ("kind", "defer", "edge_mismatch"),
        ("file", str(WORK / "unlisted.oil"), "location_mismatch"),
        ("caller", "b", "edge_mismatch"), ("callee", "a\x00", "edge_mismatch"),
        ("line", 0, "location_mismatch"), ("column", True, "invalid_report"),
        ("combinedByte", 9999999, "location_mismatch"), ("byte", 2**64, "invalid_report"),
        ("byte", -1, "invalid_report"), ("byte", 1.0, "invalid_report"),
        ("byte", "1", "invalid_report"), ("declaration", None, "invalid_report"),
    ]:
        tool(*args, data=dict(report, diagnostics=[dict(issue, **{field: value})]), error=error)
    for part in ["diagnostic", "edge", "declaration"]:
        def selected(copy):
            d = copy["diagnostics"][0]
            if part == "diagnostic":
                return d
            e = d["cycle"][0]
            return e if part == "edge" else e["declaration"]

        for key in selected(report):
            altered = deepcopy(report)
            del selected(altered)[key]
            tool(*args, data=altered, error="invalid_report")
        for key in ["byte", "endByte", "line", "column", "combinedByte"]:
            altered = deepcopy(report)
            selected(altered)[key] += 1
            expected = "unresolved_site" if key == "combinedByte" and part != "declaration" else "location_mismatch"
            tool(*args, data=altered, error=expected)

    # A second real call has the same endpoints but cannot replace just
    # the primary span. Identical spelling in a string or comment is no site.
    for off, error in [(result["otherSites"][0]["byte"], "closing_mismatch"),
                       (paths[1].read_bytes().index(b"a()"), "location_mismatch"),
                       (paths[1].read_bytes().rindex(b"a()"), "location_mismatch")]:
        altered = deepcopy(report)
        d = altered["diagnostics"][0]
        d.update(byte=off, endByte=off + 1, column=off + 1,
                 combinedByte=d["combinedByte"] - d["byte"] + off)
        tool(*args, data=altered, error=error)
    tool("snapshot", paths[0], paths[0], error="duplicate_path")
    tool("snapshot", WORK / "absent.oil", error="read_source")
    tool("snapshot", WORK, error="not_regular")
    tool("snapshot", os.fsencode(WORK) + b"/\xff", error="invalid_path")
    link = WORK / "link.oil"
    link.symlink_to(paths[0])
    tool("snapshot", link, error="not_regular")
    fifo = WORK / "fifo.oil"
    os.mkfifo(fifo)
    tool("snapshot", fifo, error="not_regular")
    tool(*args, data=dict(report, diagnostics=[dict(issue, file=str(fifo))]), error="location_mismatch")
    paths[-1].write_bytes(b"fn edited()->unit{}")
    tool(*args, data=raw, error="stale_snapshot")
    assert not (WORK / "unlisted.oil").exists()
    for texts, error in [(["fn main()->unit{"], "unclosed_body"), (["a\0b"], "nul"),
                         (["use part1; fn main()->unit{}"], "missing_import"),
                         (["use", "part1;"], "split_import"),
                         (["private fn main()->unit{}"], "private_main"),
                         (["private fn a()->unit{", "}"], "split_private_function"),
                         (["private fn a()->unit{}" * 2], "duplicate_declaration"),
                         (["private fn a()->unit{}", "fn a()->unit{}"], "duplicate_declaration")]:
        tool("snapshot", *fixture(texts), error=error)
    paths = fixture(["fn main()->unit{hidden()}", "private fn hidden()->unit{main()}"])
    tool("context", snapshot(paths), *paths, data=check(paths), error="not_cycle")
    for text in ["use part0; fn main()->unit{}", "fn main()->unit{unknown()}"]:
        paths = fixture([text])
        tool("context", snapshot(paths), *paths, data=check(paths), error="not_cycle")
    paths = fixture(["fn main()->unit{a()} fn a()->unit{a()} fn b()->unit{}"])
    raw = check(paths)
    report = json.loads(raw)
    report["diagnostics"][0]["cycle"] *= 2
    tool("context", snapshot(paths), *paths, data=report, error="invalid_cycle")


def limits():
    paths = fixture(["fn main()->unit{main()}"])
    sha = snapshot(paths)
    raw = check(paths)
    inspect(paths, raw.ljust(8388608), sha)
    tool("context", sha, *paths, data=raw.ljust(8388609), error="report_limit")
    # Fill both source tables and verify the dynamic JSON budget at that size.
    text = b"fn main()->unit{main()" + b";" * (524288 - 11) + b"}"
    paths = fixture([text.rjust(2097152)])
    sha = snapshot(paths)
    raw = check(paths)
    result = inspect(paths, raw, sha)
    assert result["mainDistance"] == 0
    tool("context", sha, *paths, data=raw.ljust(630000), error="report_limit")
    tool("context", sha, *paths, data=b"[" + b"0," * 14000 + b"0]", error="report_limit")
    tool("snapshot", *fixture([text + b";"]), error="token_limit")
    tool("snapshot", *fixture([b" " * 2097153]), error="source_limit")

    def ring(size, padding=0):
        names = ["main", *["f" + "_" * padding + str(i) for i in range(1, size)]]
        return fixture(["".join(f"fn {a}()->unit{{{b}()}}\n" for a, b in zip(names, names[1:] + names[:1]))])

    paths = ring(39)
    sha = snapshot(paths)
    raw = check(paths)
    page = tool("context", sha, *paths, data=raw)
    assert page == inspect(paths, raw, sha) and len(page["path"]) == 12
    count = len(page["path"])
    while page["nextOffset"] is not None:
        page = inspect(paths, raw, sha, page["nextOffset"])
        count += len(page["path"])
    assert count == 38

    paths = ring(70, 500)
    sha = snapshot(paths)
    raw = check(paths)
    tool("context", sha, "--limit", "64", *paths, data=raw, error="response_limit")
    inspect(paths, raw, sha, 0, 1)

    paths = ring(8192)
    sha = snapshot(paths)
    raw = check(paths)
    result = inspect(paths, raw, sha, 8189, 2)
    assert result["componentSize"] == result["cycleLength"] == 8192
    assert result["backEdge"]["caller"] == "f8191" and result["nextOffset"] is None
    # A forged edge kind well outside the page invalidates the whole result.
    header, edges = raw.split(b'"cycle":[', 1)
    forged = header + b'"cycle":[' + edges.replace(b'"kind":"call"', b'"kind":"defer"', 1)
    tool("context", sha, "--offset", "8189", "--limit", "2", *paths, data=forged, error="edge_mismatch")


if __name__ == "__main__":
    example("invoice", ["main.oil", "totals.oil", "fees.oil"], b"subtotal", b"106\n100\n105\n")
    example("callback", ["app.oil", "steps.oil"], b"double", b"28\n0\n")
    cases()
    private_functions()
    graph_checks()
    rejections()
    limits()
    print(f"Passed {CHECKS} ocycle checks on {', '.join(CPUS)}")
