"""Check protocol, reference and transaction parity on locked applications."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from context03 import Context, ContextError, TOOLS, encode, read_pages


WORK = Path(sys.argv[1]).resolve()
EMULATOR = sys.argv[2:]
EXAMPLES = TOOLS.parent / "examples"
CLI = HERE / "ocontext03"
TX = Path(os.environ.get("OTRANSACTION", TOOLS / "otransaction/otransaction")).resolve()


def reject(code, call, *args):
    try:
        call(*args)
    except ContextError as exc:
        assert exc.code == code, (exc.code, code)
    else:
        raise AssertionError((code, args))


def check_line(source, start, line, column):
    assert line == source.count(b"\n", 0, start) + 1
    assert column == start - source.rfind(b"\n", 0, start)


def check_pages(ctx, query, budget):
    pages = []

    def fetch(request):
        page = ctx.page(request)
        line = (encode(page) + "\n").encode()
        assert len(line) <= budget
        pages.append(page)
        return json.loads(line)

    result = read_pages(fetch, dict(query, budget=budget))
    assert result == ctx.query(query)
    assert pages[-1]["next"] is None and len({p["next"] for p in pages}) == len(pages)
    return pages


def check_project(path):
    ctx = Context(path)
    state = ctx.before
    if TX.exists():
        tx = json.loads(subprocess.check_output([TX, "describe", path]))
        assert tx["schema"] == "oil.transaction.context.v1" and tx["ok"]
        assert tx["before"] == state
    files = [f["path"] for f in state["files"]]
    snapshot = b"".join(name.encode() + b"\0" + source + b"\0"
                        for name, source in zip(files, ctx.sources))
    assert sha256(snapshot).hexdigest() == state["sessionSnapshot"]
    if EMULATOR:
        native = subprocess.check_output([WORK / "collect", *files], cwd=path)
        other = subprocess.check_output([*EMULATOR, WORK / "other", *files], cwd=path)
        assert native == other

    actual = ctx.query(dict(mode="all"))
    tests = json.loads(subprocess.check_output([TOOLS / "oproject/oproject", "test", path,
                                               "--timeout", "5", "--must-use", "--strict-borrows"]))
    assert tests["ok"] and tests["target"] == state["target"]
    assert actual["tests"] == [dict(file=t["file"], name=t["name"]) for t in tests["suite"]["tests"]]
    index = json.loads(subprocess.check_output([WORK / "index", "--arguments", *files], cwd=path))
    assert len(index["declarations"]) == len(actual["declarations"])
    refs = []
    requests = [dict(mode="tests"), dict(mode="effect", name="stdout"), dict(mode="effect", name="missing")]
    for d, ref in zip(actual["declarations"], index["declarations"]):
        i, f = d["id"], d["file"]
        source = ctx.sources[f]
        base = index["files"][f]["start"]
        assert ref["id"] == i
        assert d["start"] == ref["start"] - base and d["end"] == ref["end"] - base
        assert d["bodyStart"] == ref["bodyStart"] - base
        for key in ("parameters", "fields", "variants", "typeParameters", "effects", "returns", "private"):
            if key in ref:
                if key in ("parameters", "fields", "variants", "typeParameters"):
                    for member in ref[key]:
                        member["location"].pop("combinedByte")
                assert d[key] == ref[key]
        location = d["location"]
        assert source[location["byte"]:location["endByte"]] == d["name"].encode()
        check_line(source, location["byte"], location["line"], location["column"])
        selected = ctx.query(dict(mode="refs", name=d["qualified"], sampleBytes=2097152))
        assert selected["root"] == i and selected["declarations"] == [d]
        sample, = selected["samples"]
        assert sample == dict(id=i, file=f, start=d["start"], end=d["end"],
                              source=source[d["start"]:d["end"]].decode(), omittedBytes=0)
        assert ctx.query(dict(mode="refs", file=f, byte=location["byte"]))["root"] == i
        requests.extend([dict(mode="impact", id=i), dict(mode="deps", id=i)])
        for call in ref["calls"]:
            loc = call["location"]
            start, end = loc["byte"], loc["endByte"]
            assert loc["file"] == f and source[start:end].decode() == call["name"]
            check_line(source, start, loc["line"], loc["column"])
            row = dict(owner=i, target=call["target"], kind=call["kind"], name=call["name"],
                       file=f, start=start, end=end, line=loc["line"], column=loc["column"])
            if "callEnd" in call:
                row["callEnd"] = call["callEnd"] - base
                row["arguments"] = [[a - base, b - base] for a, b in call["arguments"]]
                assert source[row["callEnd"] - 1] == ord(")")
            refs.append(row)
            editor = ctx.query(dict(mode="refs", file=f, line=row["line"], column=row["column"]))
            assert editor["root"] == row["target"] and row in editor["references"]
    assert refs == actual["references"]

    # Compare the Python walk against the original Oil session for every root.
    data = "".join(encode(q) + "\n" for q in requests).encode()
    lines = subprocess.check_output([WORK / "session", *files], input=data, cwd=path).splitlines()
    assert len(lines) == len(requests)
    for query, raw in zip(requests, lines):
        expected = json.loads(raw)
        assert expected["ok"] and expected["snapshot"] == state["sessionSnapshot"]
        result = ctx.query(query)
        assert len(result["declarations"]) == expected["matched"]
        for row, oracle in zip(result["declarations"], expected["declarations"]):
            if "source" in oracle:
                assert oracle["source"].encode() == ctx.sources[row["file"]][row["start"]:row["end"]][:4096]
                oracle.pop("source")
            assert all(row[k] == v for k, v in oracle.items())
        assert [t["name"] for t in result["tests"]] == expected["tests"]
    for query in (dict(mode="tests"), dict(mode="effect", name="missing"),
                  dict(mode="deps", name="main"), dict(mode="impact", id=0), dict(mode="all")):
        check_pages(ctx, query, 512)
    print(path.name, "matched", len(index["declarations"]), "declarations,", len(refs), "references,",
          len(actual["tests"]), "tests")
    return ctx


def check_cli(project, ctx):
    with subprocess.Popen([CLI, project], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        def exchange(line):
            proc.stdin.write(line + b"\n")
            proc.stdin.flush()
            return proc.stdout.readline()

        def fetch(request):
            raw = exchange(encode(request).encode())
            assert len(raw) <= request["budget"]
            assert raw == (encode(ctx.page(request)) + "\n").encode()
            return json.loads(raw)

        for raw, code in [(b'{"mode":"all","mo\\u0064e":"all"}', "invalid_request"),
                          (b'{"mode":"refs","id":false}', "missing_root"),
                          (b'{"mode":"tests","name":"test"}', "invalid_request"),
                          (b'{"mode":"all","budget":1}', "budget_too_small"),
                          (b"\xff", "invalid_json"), (b"{" + b" " * 16000, "request_limit")]:
            assert json.loads(exchange(raw))["error"]["code"] == code
        for query in (dict(mode="impact", name="stock::order"), dict(mode="refs", name="Receipt"),
                      dict(mode="tests"), dict(mode="deps", name="main"), dict(mode="all")):
            result = read_pages(fetch, dict(query, budget=512))
            assert result == ctx.query(query)
        proc.stdin.write(b'{"mode":"effect","name":"stdout"}')
        proc.stdin.close()
        assert json.loads(proc.stdout.readline())["ok"] and proc.stdout.read() == b""
        assert proc.wait() == 0


def write_lock(path):
    (path / "Oil.lock").write_bytes(subprocess.check_output([WORK / "pack", "lock", path]))


def check_edits():
    path = WORK / "utf8 project"
    path.mkdir()
    (path / "Oil.pack").write_text("root app\npackage app\n dep core\n source main.oil\n"
                                   "package core\n source lib.oil\n")
    lib = path / "lib.oil"
    app = path / "main.oil"
    lib.write_bytes(b"record Reading<T>(sample: option<T>);\r\n"
                    b"fn read(r: Reading<bool>) -> bool { match r.sample { none { false } some(v) { v } } }\r\n"
                    b"private fn test_hidden() -> bool { true }\r\n")
    moved = b"fn test_read() -> bool { read(Reading(some(true))) }\r\n"
    app.write_bytes(('fn main() -> unit needs { stdout } {\r\n\twrite("π🚌"); write(if read(Reading(some(true))) { 1 } else { 0 });\r\n'
                     '// ' + '🚌"\\' * 1200 + '\r\n}\r\n').encode() + moved)
    write_lock(path)
    ctx = Context(path)
    before = ctx.before
    assert ctx.query(dict(mode="tests"))["tests"] == [dict(file="main.oil", name="test_read")]
    assert ctx.query(dict(mode="impact", name="core::Reading"))["tests"] == before["tests"]
    source = ctx.sources[1]
    at = source.index(b"read(")
    column = at - source.rfind(b"\n", 0, at)
    site = dict(mode="refs", file=1, line=2, column=column)
    assert ctx.query(site) == ctx.query(dict(mode="refs", file=1, byte=at + 2))
    ref = ctx.query(site)["references"][0]
    arg, = ref["arguments"]
    assert source[slice(*arg)] == b"Reading(some(true))"
    assert ctx.query(dict(mode="refs", file=0, byte=lib.read_bytes().index(b"sample")))["root"] == 0
    for bad in (dict(file=1, line=1, column=at + 1), dict(file=1, byte=len(source) + 1),
                dict(file=1, line=0, column=1), dict(file=True, byte=0)):
        reject("invalid_position", ctx.query, dict(mode="refs", **bad))
    for offset in (at + 4, len(source), source.index("π".encode()), source.index(b"//") + 4):
        reject("no_symbol", ctx.query, dict(mode="refs", file=1, byte=offset))
    reject("unresolved_reference", ctx.query, dict(mode="refs", file=1, byte=source.index(b"write")))
    stop = source.index("🚌".encode())
    for limit in range(stop, stop + 4):
        sample, = ctx.query(dict(mode="deps", name="main", sampleBytes=limit))["samples"]
        assert sample["end"] == stop and sample["source"].encode() == source[:stop]
    query = dict(mode="deps", name="main", sampleBytes=len(source))
    pages = check_pages(ctx, query, 512)
    assert sum("fragment" in p for p in pages) > 20
    cursor = pages[0]["next"]
    # Other clients can query the same snapshot between page requests.
    ctx.page(dict(mode="tests"))
    assert ctx.page(dict(query, cursor=cursor, budget=512)) == pages[1]
    assert ctx.query(dict(mode="refs", name="read", sampleBytes=0))["samples"] == []
    assert ctx.query(dict(mode="refs", name="read"))["tests"] == before["tests"]
    reject("invalid_cursor", ctx.page, dict(query, mode="impact", cursor=cursor))
    reject("invalid_cursor", ctx.page, dict(query, cursor=cursor + "0"))
    reject("stale_snapshot", ctx.page, dict(query, snapshot=before["sessionSnapshot"]))
    assert Context(path, before).before == before
    edited = ctx.query(query)
    edited["declarations"][0]["fields"].clear()
    assert ctx.query(query)["declarations"][0]["fields"]
    app.write_bytes(source[:-len(moved)])
    reject("lock", Context, path)
    lib.write_bytes(lib.read_bytes() + moved)
    write_lock(path)
    updated = Context(path)
    assert updated.before["tests"] == [dict(file="lib.oil", name="test_read")]
    assert ctx.before == before and ctx.sources[1] == source
    reject("stale_snapshot", Context, path, before)
    reject("stale_snapshot", updated.query, dict(query, snapshot=before["snapshot"]))
    reject("invalid_cursor", updated.page, dict(query, cursor=cursor))
    # A body-only edit preserves membership but invalidates all old IDs.
    lib.write_bytes(lib.read_bytes().replace(moved, b"fn test_read() -> bool { true }\n"))
    write_lock(path)
    weakened = Context(path)
    assert weakened.before["tests"] == updated.before["tests"]
    assert weakened.before["snapshot"] != updated.before["snapshot"]
    assert not weakened.query(dict(mode="impact", name="read"))["tests"]


def check_many():
    path = WORK / "many"
    path.mkdir()
    (path / "Oil.pack").write_text("root many\npackage many\n source main.oil\n")
    (path / "main.oil").write_text("fn active() -> bool { true }\nfn main() -> unit {}\n" +
                                   "".join("fn test_%d() -> bool { active() }\n" % i for i in range(256)))
    write_lock(path)
    ctx = Context(path)
    query = dict(mode="impact", name="active")
    result = ctx.query(query)
    assert len(result["declarations"]) == 257 and len(result["tests"]) == len(result["references"]) == 256
    assert len(check_pages(ctx, query, 4096)) > 16
    # A token counter may assign a different price than the UTF-8 byte bound.
    def count(text):
        return len(text.encode("utf-16-le")) // 2

    counter = Context(path, token_count=count)
    assert read_pages(counter.page, dict(query, budget=2048)) == result


def main():
    for name in ("project", "tiles", "frames", "inventory", "events"):
        path = EXAMPLES / name
        ctx = check_project(path)
        if name == "project":
            check_cli(path, ctx)
            q = dict(mode="impact", name="stock::order")
            assert ctx.query(q) == ctx.query(dict(mode="impact", file=2, line=4, column=24))
            assert len(ctx.query(q)["tests"]) == 3
        if name == "tiles":
            reject("ambiguous_name", ctx.query, dict(mode="deps", name="edge"))
            left, right = [d for d in ctx.query(dict(mode="all"))["declarations"] if d.get("private")]
            for item in (left, right):
                ref, = ctx.query(dict(mode="refs", id=item["id"]))["references"]
                assert ref["file"] == item["file"]
    check_edits()
    check_many()
    print("ocontext03 byte mapping, pagination, CLI, test membership and stale guards passed")
    if EMULATOR:
        print("Native and emulated collectors produced identical bytes")
    if TX.exists():
        print("otransaction describe matched all five example states")


if __name__ == "__main__":
    main()
