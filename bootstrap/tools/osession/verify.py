"""Compare one ordered stream with independent ocontext and oindex processes."""

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from select import select
import subprocess
import sys
import tempfile


SESSION, CONTEXT, INDEX, *RUNNER = sys.argv[1:]
STOCK = ["examples/project/" + p for p in ("vendor/stock/order.oil", "src/receipt.oil", "src/main.oil")]
FRAMES = ["examples/frames/src/protocol.oil", "examples/frames/src/main.oil"]
SNAPSHOT = {"mode": "snapshot"}
TESTS = {"mode": "tests"}


def digest(files):
    h = hashlib.sha256()
    for path in files:
        h.update(os.fsencode(path) + b"\0" + Path(path).read_bytes() + b"\0")
    return h.hexdigest()


def encode(request):
    return request if isinstance(request, bytes) else json.dumps(request, separators=(",", ":")).encode()


def run(binary, *args, data=b"", exit_code=0):
    result = subprocess.run([*RUNNER, binary, *args], input=data, capture_output=True, timeout=30)
    assert result.returncode == exit_code and not result.stderr, (args, result.returncode, result.stderr, result.stdout[:500])
    return result.stdout


def decode(line, snapshot):
    assert line.endswith(b"\n") and len(line) <= 65536, line[:200]
    doc = json.loads(line)
    assert doc.pop("schema") == "oil.session.v1" and doc.pop("snapshot") == snapshot, doc
    if not doc["ok"]:
        assert doc == {"ok": False, "error": {"code": doc["error"]["code"]}}, doc
    return doc


def batch(files, requests, eof=False):
    expected = digest(files)
    data = b"\n".join(map(encode, requests)) + (b"" if eof else b"\n")
    lines = run(SESSION, "--", *files, data=data).splitlines(keepends=True)
    assert len(lines) == len(requests), (len(lines), len(requests))
    return [decode(line, expected) for line in lines]


def named(name, mode="impact"):
    return {"mode": mode, "name": name}


def position(file, line, column, mode="deps"):
    return {"mode": mode, "file": file, "line": line, "column": column}


def compare(files, cases):
    """Check every context field or the error code, in the same live process."""
    requests = [dict(query, snapshot=digest(files)) if i % 2 else query
                for i, (query, _) in enumerate(cases)]
    docs = batch(files, requests, eof=True)
    for (query, error), doc in zip(cases, docs):
        selector = [query["name"]] if "name" in query else [
            "--position", str(query["file"]), str(query["line"]), str(query["column"])]
        ref = json.loads(run(CONTEXT, "--" + query["mode"], *selector, "--", *files, exit_code=2 if error else 0))
        if error:
            assert not doc["ok"] and doc["error"]["code"] == ref["error"]["code"] == error, (query, doc, ref)
        else:
            assert ref.pop("schema") == "oil.context.v1" and ref.pop("files") == list(map(str, files))
            assert doc == ref, (query, doc, ref)
    return docs


def paged(files, request, selector, size):
    ref = json.loads(run(CONTEXT, "--" + request["mode"], *selector, "--", *files))
    assert ref.pop("schema") == "oil.context.v1"
    assert ref.pop("files") == list(map(str, files))
    rows, tests = ref.pop("declarations"), ref.pop("tests")
    offsets = list(range(0, len(rows), size)) + [len(rows)]
    frames = [dict(request, offset=i, limit=size, snapshot=digest(files)) for i in offsets]
    result = batch(files, frames)
    collected = []
    for offset, page in zip(offsets, result):
        assert page.pop("offset") == offset
        assert page.pop("nextOffset") == (offset + size if offset + size < len(rows) else None)
        assert page.pop("declarations") == rows[offset:offset + size]
        collected.extend(page.pop("tests"))
        assert page == ref
    assert collected == tests


def project_cases():
    order = named("order")
    docs = compare(STOCK, [
        (order, None), (position(2, 4, 24, "impact"), None), (named("main", "deps"), None),
        (position(1, 6, 16), None), (position(0, 1, 12), "no_symbol"),
        (position(2, 6, 18, "impact"), None), (named("absent"), "missing_root"),
        (position(5, 1, 1), "invalid_position"), (position(2, 1, 15), "invalid_position"),
        (position(2, 100, 1), "invalid_position"), (order, None),
    ])
    assert docs[0] == docs[-1] and docs[0]["matched"] == 5
    assert docs[0]["tests"] == ["test_exact_stock", "test_shortfall", "test_remaining"]
    assert docs[1]["cursor"]["name"] == "order" and docs[3]["root"] == "Order"
    assert docs[5]["root"] == "Receipt"
    compare(FRAMES, [(named("decode", "deps"), None), (named("validate"), None)])
    # Large responses exercise multiple writes and transitions between
    # complete and partial closures on the compiler itself.
    compare(["oil.oil"], [(named("emit"), None), (named("lex"), None)])
    paged(["oil.oil"], named("main", "deps"), ["main"], 64)
    paged(STOCK, position(2, 4, 24, "impact"), ["--position", "2", "4", "24"], 1)

    effect = named("stdout", "effect")
    info, matches, tests, empty, again = batch(STOCK, [SNAPSHOT, effect, TESTS, named("network", "effect"), order])
    index = json.loads(run(INDEX, "--effect", "stdout", *STOCK))
    assert info == {"ok": True, "mode": "snapshot", "files": STOCK,
                    **{key: index[key] for key in ("total", "bytes", "tokens")}}
    assert matches["effect"] == "stdout" and matches["matched"] == index["matched"] == 1
    assert matches["declarations"][0]["effects"] == index["declarations"][0]["effects"] == ["stdout"]
    assert empty["matched"] == 0 and empty["omitted"] == 8 and empty["declarations"] == []
    entries = json.loads(run(INDEX, "--unreachable", *STOCK))["entryPoints"]
    assert tests["tests"] == [e["name"] for e in entries if e["kind"] == "test"] == docs[0]["tests"]
    for filtered, names in ((matches, ["main"]), (tests, tests["tests"])):
        expected = [{k: v for k, v in row.items() if k != "distance"} for row in docs[0]["declarations"]
                    if row["name"] in names]
        assert filtered["declarations"] == expected and filtered["matched"] == len(expected)
    assert again == docs[0]

    private = ["tests/private-functions/" + name + ".oil" for name in ("main", "right", "left")]
    right, _, left, _ = compare(private, [
        (position(1, 5, 33), None), (named("adjust", "deps"), "ambiguous_name"),
        (position(2, 7, 32), None), (named("pick"), "ambiguous_name"),
    ])
    assert [r["id"] for r in right["declarations"]] == [1, 3, 4]
    assert [r["id"] for r in left["declarations"]] == [7, 8]
    assert batch(private, [{"mode": "deps", "file": 1, "byte": 67},
                           {"mode": "deps", "file": 2, "byte": 245}]) == [right, left]


def constant_cases():
    files = ["tests/const/protocol/" + name + ".oil" for name in ("units", "frame", "checksum", "main")]
    root = named("MAX_BODY", "deps")
    # A definition, another constant's initializer and a function's return
    # bound all select the same root. Interleave directions and a bad cursor.
    docs = compare(files, [
        (root, None), (position(1, 5, 8), None), (position(3, 4, 22), None),
        (named("MAX_BODY"), None), (position(0, 2, 19), "no_symbol"),
        (position(1, 8, 38), None), (root, None),
    ])
    assert docs[0] == docs[-1]
    rows = docs[0]["declarations"]
    assert [(r["name"], r["distance"]) for r in rows] == [
        ("WORD", 1), ("HEADER", 1), ("CAPACITY", 1), ("MAX_BODY", 0)]
    assert all(r["kind"] == "const" and not r["effects"] for r in rows)
    assert rows[-1]["signature"] == rows[-1]["source"] == (
        "const MAX_BODY: u64[WORD..=CAPACITY - HEADER] = CAPACITY - (HEADER + WORD);")
    for i in (1, 2, 5):
        assert docs[i].pop("cursor")["kind"] == ("definition" if i == 1 else "reference")
        assert docs[i] == docs[0]
    assert {r["name"] for r in docs[3]["declarations"]} == {"MAX_BODY", "payload", "LIMIT", "main", "words"}


def option_result_cases(tmp):
    # Scalar spellings are also legal constant names. Only the value read
    # in payload should link to a constant, even in a compact >= binding.
    cases = [("word", "u64", "u64", "value==42"), ("flag", "bool", "bool==1", "value"),
             ("text", "bytes", 'if bytes==2{"ok"}else{""}', "len(value)==2")]
    files = [tmp / "values.oil"] + [tmp / (name + ".oil") for name, *_ in cases]
    files[0].write_bytes(b"const u64:u64=42;\nconst bool:u64=1;\nconst bytes:u64=2;\n")
    for path, (name, item, read, test) in zip(files[1:], cases):
        ty = f"result<option<{item}>,u64>"
        path.write_bytes((f'fn test_{name}()->bool{{\r\n'
                          '    let label="é"; match lookup(){ok(opt){match opt{'
                          f'some(value){{{test}}}'
                          'none{false}}}err(code){false}}\r\n'
                          '}\r\n'
                          f'private fn lookup()->{ty}{{\r\n'
                          f'    let r:{ty}=ok(some(payload()));\r\n'
                          '    let opt=try relay(r); ok(opt)\r\n'
                          '}\r\n'
                          f'private fn relay(r:{ty})->{ty}{{r}}\r\n'
                          f'private fn payload()->{item}{{{read}}}\r\n').encode())

    # Identical call offsets in all three files must select different roots.
    site = files[1].read_bytes().index(b"lookup()")
    with live_session(files) as (_, ask, guard):
        def query(mode, **fields):
            return ask(dict(mode=mode, snapshot=guard, **fields))

        for i, (name, item, _, _) in enumerate(cases, 1):
            data = files[i].read_bytes()
            lines = data.splitlines()

            def at(line, marker, mode="deps"):
                return position(i, line, lines[line - 1].index(marker) + 1, mode)

            deps, relay, payload, *_ = compare(files, [
                (at(2, b"lookup"), None), (at(6, b"relay", "impact"), None),
                (at(5, b"payload", "impact"), None), (named("lookup"), "ambiguous_name"),
                (at(5, item.encode() + b">,"), "no_symbol"), (at(5, b"u64>="), "no_symbol"),
                (at(2, b"some"), "no_symbol"), (at(2, b"value"), "no_symbol"),
                (at(2, b"none"), "no_symbol"), (at(5, b"ok("), "no_symbol"),
            ])
            assert query("deps", file=i, byte=site) == deps
            caller = len(cases) + (i - 1) * 4
            cursor = deps.pop("cursor")
            assert cursor["kind"] == "reference" and cursor["owner"] == caller
            assert cursor["location"]["file"] == i and cursor["location"]["byte"] == site
            rows = deps["declarations"]
            assert [(r["id"], r["distance"]) for r in rows] == [
                (i - 1, 2), (caller + 1, 0), (caller + 2, 1), (caller + 3, 1)]
            assert rows[0]["name"] == item and rows[0]["kind"] == "const"
            root = rows[1]
            assert root["file"] == i and root["source"].encode() == data[root["start"]:root["end"]]
            ty = f"result<option<{item}>, u64>"
            assert root["signature"] == f"private fn lookup() -> {ty}"
            assert rows[2]["signature"] == f"private fn relay(r: {ty}) -> {ty}"
            definition = query("deps", file=i, byte=data.rindex(b"lookup()"))
            assert definition.pop("cursor")["kind"] == "definition" and definition == deps
            assert query("deps", id=root["id"]) == deps
            for hit, target in ((relay, caller + 2), (payload, caller + 3)):
                assert hit["cursor"]["owner"] == root["id"] and hit["tests"] == ["test_" + name]
                assert [(r["id"], r["distance"]) for r in hit["declarations"]] == [
                    (caller, 2), (caller + 1, 1), (target, 0)]

        # An equal-length edit drops the payload call without moving the
        # cursor or changing IDs. Only a fresh snapshot sees the shorter walk.
        before = query("deps", file=1, byte=site)
        call = b"ok(some(payload()))"
        files[1].write_bytes(files[1].read_bytes().replace(call, b"ok(none)".ljust(len(call))))
        new = digest(files)
        cursor = dict(mode="deps", file=1, byte=site, snapshot=new)
        stale, after = batch(files, [dict(mode="deps", id=4, snapshot=guard), cursor])
        assert stale["error"]["code"] == "stale_snapshot"
        assert ask(cursor)["error"]["code"] == "stale_snapshot"
        assert query("deps", file=1, byte=site) == before
        assert after["cursor"] == before["cursor"]
        assert [r["id"] for r in after["declarations"]] == [4, 5]
        assert "ok(none)" in after["declarations"][0]["source"]


def option_callback_cases(path):
    docs = compare(["tests/option/pass/mixed.oil"], [
        (named("report", "deps"), None), (position(0, 15, 20), "no_symbol"),
        (position(0, 15, 38), "no_symbol"), (position(0, 20, 12, "impact"), None),
    ])
    rows = docs[0]["declarations"]
    assert [row["name"] for row in rows] == ["convert", "report"]
    assert rows[1]["signature"] == ("fn report(value: option<u64>, status: result<u64, u64>, "
                                    "flag: option<bool>, typed: result<u64, bool>, text: option<bytes>) -> unit")
    assert docs[-1]["root"] == "convert"

    # Preserve the full prototype across effects filtering and generic
    # signatures with nested commas. Named targets are edges from main.
    source = ["tests/callbacks/mixed.oil"]
    main, effects, impact = batch(source, [
        named("main", "deps"), named("stdout", "effect"), named("join"),
    ])
    rows = {row["name"]: row for row in main["declarations"]}
    assert rows["dispatch"]["signature"] == (
        "fn dispatch<T>(tag: T, format: fn(u64) -> bytes, input: result<Pair, bytes>, "
        "combine: fn(u64, u64) -> u64, flag: u8, finish: fn() -> unit) -> T")
    assert all(rows[name]["distance"] == 1 for name in ("numeric", "join", "done", "message", "nonempty", "narrow"))
    assert [row["signature"] for row in effects["declarations"]] == [
        rows["main"]["signature"], rows["dispatch"]["signature"]]
    assert [row["name"] for row in impact["declarations"]] == ["main", "join"]

    # A named target in a later argument follows a nested call. In the
    # receiver, a call through the parameter stays local despite a global
    # declaration of the same name.
    path.write_bytes(b"fn apply(x:u64,f:fn(u64)->u64)->u64{f(x)}\n"
                     b"fn f(x:u64)->u64{x}\nfn inc(x:u64)->u64{wrap_add(x,1)}\n"
                     b"fn test_ok()->bool{apply(wrap_add(40,1),inc)==42}\n"
                     b"fn broken()->u64{apply(1,absent)}\nmodel inc{}")
    deps = named("test_ok", "deps")
    docs = compare([path], [
        (deps, None), (named("inc"), "ambiguous_name"), (position(0, 1, 37), "no_symbol"),
        (position(0, 4, 42, "impact"), None), (position(0, 5, 28), "unresolved_reference"),
        (deps, None),
    ])
    assert docs[0] == docs[-1]
    rows = docs[0]["declarations"]
    assert [r["name"] for r in rows] == ["apply", "inc", "test_ok"]
    assert rows[0]["signature"] == "fn apply(x: u64, f: fn(u64) -> u64) -> u64"
    assert docs[3]["root"] == "inc" and docs[3]["tests"] == ["test_ok"]


def protocol_cases():
    # Each bad record is followed by the same guarded request. Unknown
    # fields, even if spelled with escapes, must never weaken a guard.
    guard = digest(STOCK)
    good = dict(named("order"), snapshot=guard)
    bad = {
        "invalid_json": [b"", b"{", b'{"mode":"tests"}{}', b'"\xff"', b'{"mode":"\0"}',
                         b'[[[[[]]]]]', b"[" + b"0," * 32 + b"1]", br'"\ud800"'],
        "invalid_request": [None, [], 1, {}, {"mode": "bogus"}, {"mode": 0}, {"mode": "deps"},
                            dict(TESTS, extra=False), dict(TESTS, limit=1), dict(TESTS, offset=0),
                            dict(SNAPSHOT, offset=0, limit=1), dict(TESTS, offset=-1, limit=1),
                            dict(TESTS, offset=16385, limit=1), dict(TESTS, offset=0, limit=0),
                            dict(TESTS, offset=0, limit=129), dict(TESTS, offset=0, limit=1.5),
                            br'{"mode":"tests","limit":1,"offset":0,"o\u0066fset":1}',
                            dict(good, file=1), dict(position(0, 1, 1), name="f"), dict(good, id=0),
                            dict(position(0, 1, 1), byte=0), dict(good, file=0, byte=0),
                            {"mode": "deps", "byte": 1}, {"mode": "impact", "file": 0, "id": 0},
                            {"mode": "effect", "id": 0}, dict(TESTS, id=0), dict(SNAPSHOT, file=0, byte=0),
                            br'{"mode":"impact","id":0,"\u0069d":1}',
                            br'{"mode":"deps","file":0,"byte":1,"b\u0079te":2}',
                            br'{"mode":"tests","m\u006fde":"tests"}',
                            br'{"mode":"deps","name":"order","na\u006de":"main"}',
                            br'{"mode":"tests","snapshot":null,"snap\u0073hot":null}'] +
                           [{"mode": "deps", "id": x} for x in (None, True, "1", -1, 1.0, 10000000)],
        "missing_root": [{"mode": "impact", "id": 8}],
        "invalid_name": [named(x) for x in ("", 3, True, "3a", "x!", "x\0", "é", "x" * 257)],
        "invalid_position": [position(0, 1, x) for x in (None, "1", -1, 0, 1.0, 10000000)] +
                            [{"mode": "deps", "file": 0, "byte": x} for x in (None, True, -1, 1.0, 10000000)] +
                            [position(0, 0, 1), position(9999999, 1, 1), {"mode": "deps", "file": 3, "byte": 0},
                             b'{"mode":"deps","file":0,"line":1e0,"column":1}'],
        "invalid_snapshot": [dict(good, snapshot=x) for x in (None, 0, "", "a" * 63, "b" * 65, "A" * 64, "z" * 64)],
        "stale_snapshot": [dict(good, snapshot="0" * 64), dict(SNAPSHOT, snapshot=digest(STOCK[::-1]))],
        "request_limit": [encode(good).ljust(4097), b"x" * 100000 + encode(good)],
    }
    sequence = [good]
    errors = []
    for code, cases in bad.items():
        for case in cases:
            sequence.extend([case, good])
            errors.append(code)
    docs = batch(STOCK, sequence)
    assert all(doc == docs[0] and doc["ok"] for doc in docs[::2])
    for q, doc, code in zip(sequence[1::2], docs[1::2], errors):
        assert not doc["ok"] and doc["error"]["code"] == code, (q, doc, code)
    exact = encode(good).ljust(4096)
    escaped = br'{"m\u006fde":"imp\u0061ct","name":"\u006frder"}' + b"\r"
    assert batch(STOCK, [escaped, exact, exact], eof=True) == [docs[0]] * 3
    assert not run(SESSION, *STOCK)
    assert batch(STOCK, [b"!" * 4097], eof=True)[0]["error"]["code"] == "request_limit"


@contextmanager
def live_session(files):
    old = digest(files)
    with subprocess.Popen([*RUNNER, SESSION, *files], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=dict(os.environ, PATH="")) as proc:
        def ask(q):
            proc.stdin.write(encode(q) + b"\n")
            proc.stdin.flush()
            assert select([proc.stdout], [], [], 10)[0], "reply not flushed"
            return decode(proc.stdout.readline(), old)

        try:
            yield proc, ask, old
            proc.stdin.close()
            assert proc.wait(timeout=10) == 0 and not proc.stdout.read() and not proc.stderr.read()
        finally:
            if proc.poll() is None:
                proc.kill()


def live_edits(path):
    # Force a split record, wait for each reply before EOF, then edit
    # and remove the file between queries. Only an explicit restart sees it.
    path.write_bytes(b"fn value()->u64 { 1 }")
    query = named("value")
    with live_session([path]) as (proc, ask, old):
        proc.stdin.write(b'{"mode":')
        proc.stdin.flush()
        assert not select([proc.stdout], [], [], 0.05)[0]
        assert ask(b'"snapshot"}')["files"] == [str(path)]
        before = ask(query)
        assert before["declarations"][0]["source"].encode() == path.read_bytes()
        path.write_bytes(b"fn value()->u64 { 2 }")
        new = digest([path])
        assert new != old
        assert ask(dict(query, snapshot=new))["error"]["code"] == "stale_snapshot"
        assert ask(dict(query, snapshot=old)) == before
        stale, after = batch([path], [dict(query, snapshot=old), dict(query, snapshot=new)])
        assert stale["error"]["code"] == "stale_snapshot"
        assert after["declarations"][0]["source"].encode() == path.read_bytes()
        path.unlink()
        assert ask(query) == before


def private_cases(tmp):
    # The same callback starts at the same byte in both files. Its caller
    # looks like a runnable test but is itself private.
    sides = [(1, "west", 3), (2, "east", 7)]
    files = [tmp / name for name in ("suite.oil", "west.oil", "east.oil")]
    parts = [b"fn test_both()->bool { west() && east() }\n"
             b"fn apply(f:fn()->bool)->bool { f() }\n"
             b"fn outside()->bool { local() }\n"]
    for i, side, _ in sides:
        parts.append((f'fn {side}()->bool {{ test_bridge() }}\r\n'
                      'private fn test_bridge()->bool { let s = "é"; apply(local) }\r\n'
                      f'private fn local()->bool {{ {i} == {i} }}\r\n'
                      f'fn test_{side}()->bool {{ {side}() }}\r\n').encode())
    for path, data in zip(files, parts):
        path.write_bytes(data)
    site = parts[1].index(b"local")
    column = site - parts[1].rindex(b"\n", 0, site)
    with live_session(files) as (_, ask, guard):
        def query(mode, **fields):
            return ask(dict(mode=mode, snapshot=guard, **fields))

        assert query("snapshot")["files"] == list(map(str, files))
        suite = query("tests")
        assert suite["tests"] == ["test_both", "test_west", "test_east"]
        assert [r["id"] for r in suite["declarations"]] == [0, 6, 10]
        both = query("deps", id=0)
        assert both == query("deps", name="test_both")
        assert [r["id"] for r in both["declarations"]] == [0, 1, 3, 4, 5, 7, 8, 9]
        assert query("deps", name="outside")["matched"] == 1
        assert query("deps", file=0, byte=parts[0].index(b"local"))["error"]["code"] == "unresolved_reference"
        assert query("deps", file=0, byte=len(parts[0]))["error"]["code"] == "no_symbol"
        # Without a file-local bounds check this would point at west's callback.
        assert query("deps", file=0, byte=len(parts[0]) + 1 + site)["error"]["code"] == "invalid_position"

        impacts = {}
        for i, side, first in sides:
            hit = query("impact", file=i, byte=site + 1)
            assert hit == query("impact", file=i, line=2, column=column + 1)
            cursor = hit.pop("cursor")
            assert cursor["owner"] == first + 1 and cursor["kind"] == "reference"
            assert cursor["location"]["file"] == i and cursor["location"]["byte"] == site
            assert cursor["combinedByte"] == sum(len(p) + 1 for p in parts[:i]) + site + 1
            rows = hit["declarations"]
            assert [(r["id"], r["file"], r["name"], r["distance"]) for r in rows] == [
                (0, 0, "test_both", 3), (first, i, side, 2), (first + 1, i, "test_bridge", 1),
                (first + 2, i, "local", 0), (first + 3, i, "test_" + side, 3)]
            assert hit["matched"] == 5 and hit["omitted"] == 6
            assert hit["tests"] == ["test_both", "test_" + side]
            root = rows[3]
            assert root["source"].encode() == parts[i][root["start"]:root["end"]]
            assert root["signature"] == "private fn local() -> bool"
            definition = query("impact", file=i, byte=parts[i].rindex(b"local"))
            assert definition.pop("cursor")["kind"] == "definition" and definition == hit
            assert query("impact", id=root["id"]) == hit
            deps = query("deps", id=first + 3)
            assert [r["id"] for r in deps["declarations"]] == [1, first, first + 1, first + 2, first + 3]
            assert deps["tests"] == ["test_" + side]
            impacts[root["id"]] = hit

        # Switch sides between pages, even after the files change on disk.
        # Rejected queries must not leave either graph marked.
        files[1].write_bytes(parts[2])
        assert ask(dict(mode="impact", id=5, snapshot=digest(files)))["error"]["code"] == "stale_snapshot"
        for offset in (0, 2, 4):
            for symbol, hit in impacts.items():
                for mode, name in (("deps", "test_bridge"), ("impact", "local")):
                    bad = query(mode, name=name, offset=offset, limit=1)
                    assert bad["error"]["code"] == "ambiguous_name"
                page = query("impact", id=symbol, offset=offset, limit=2)
                rows = hit["declarations"][offset:offset + 2]
                tests = [r["name"] for r in rows if r["name"] in hit["tests"]]
                assert page == dict(hit, offset=offset, nextOffset=offset + 2 if offset < 4 else None,
                                    declarations=rows, tests=tests)


def array_set_cases(tmp):
    # Compare against one-shot context on the compiler's checked update example.
    example = ["tests/array-set/update.oil"]
    revise, _, _, width = compare(example, [
        (named("revise", "deps"), None), (position(0, 14, 20), "unresolved_reference"),
        (named("array_set"), "missing_root"), (named("SIZE"), None),
    ])
    assert [r["name"] for r in revise["declarations"]] == ["SIZE", "mark", "trace", "revise"]
    assert [(r["name"], r["distance"]) for r in width["declarations"]] == [
        ("SIZE", 0), ("trace", 1), ("revise", 1), ("main", 1)]

    # Three distinct operands, a qualified variant and a compact local result
    # annotation. The other files give array_set two different private targets.
    native = """const WIDTH:u64=2;
enum Slot { At(u64) }
fn base()->[u64;2]{[10,20]}
fn offset(s:Slot)->u64{match s{Slot.At(i){i}}}
fn value()->u64{42}
fn revise()->result<[u64;(WIDTH+0)],u64>{
    let label="é😀"; let r:result<[u64;WIDTH],u64>=array_set(base(),offset(Slot.At(1)),value(),);
    r
}
fn check(r:result<[u64;WIDTH],u64>)->bool{match r{ok(a){a[1]==42}err(i){false}}}
fn test_update()->bool{check(revise())}
fn test_other()->bool{let array_set=[1,2,3,4,5,6,7,8];array_set[7]==8}
""".encode()
    files = [tmp / name for name in ("checked.oil", "west.oil", "east.oil")]
    parts = [native]
    for side, delta in (("west", 2), ("east", 3)):
        expected = 40 + delta
        parts.append((f'fn test_{side}()->bool{{\r\n'
                      f'    let label="é😀"; array_set(40)=={expected} && apply(array_set)=={expected}\r\n'
                      '}\r\nprivate fn apply(array_set:fn(u64)->u64)->u64{array_set(40)}\r\n'
                      f'private fn array_set(n:u64)->u64{{wrap_add(n,{delta})}}\r\n').encode())
    for path, data in zip(files, parts):
        path.write_bytes(data)

    with live_session(files) as (_, ask, guard):
        def query(mode, **fields):
            return ask(dict(mode=mode, snapshot=guard, **fields))

        def reference(file, start, name, owner, mode="impact"):
            # Select the last byte of the token after multibyte text. The
            # cursor records both the requested byte and the full token span.
            data = parts[file]
            line = data.count(b"\n", 0, start) + 1
            column = start - data.rfind(b"\n", 0, start)
            base = sum(len(p) + 1 for p in parts[:file])
            end = start + len(name)
            doc = query(mode, file=file, byte=end - 1)
            assert doc == query(mode, file=file, line=line, column=column + len(name) - 1)
            assert doc.pop("cursor") == {
                "kind": "reference", "name": name, "owner": owner, "combinedByte": base + end - 1,
                "location": {"file": file, "byte": start, "endByte": end, "combinedByte": base + start,
                             "line": line, "column": column}}
            root, = [r for r in doc["declarations"] if r["distance"] == 0]
            assert query(mode, id=root["id"]) == doc
            return doc

        def graph(doc):
            rows = doc["declarations"]
            root, = [r for r in rows if "source" in r]
            assert root["distance"] == 0 and root["name"] == doc["root"]
            assert root["source"].encode() == parts[root["file"]][root["start"]:root["end"]]
            return [(r["id"], r["distance"]) for r in rows]

        assert query("snapshot")["files"] == list(map(str, files))
        deps = query("deps", name="test_update")
        assert graph(deps) == [(0, 2), (1, 2), (2, 2), (3, 2), (4, 2), (5, 1), (6, 1), (7, 0)]
        assert deps["declarations"][5]["signature"] == "fn revise() -> result<[u64; (WIDTH + 0)], u64>"
        assert deps["declarations"][6]["signature"] == "fn check(r: result<[u64; WIDTH], u64>) -> bool"
        revise = reference(0, native.rindex(b"revise"), "revise", 7, "deps")
        assert graph(revise) == [(0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (5, 0)]
        expected = native[native.index(b"fn revise"):native.index(b"\nfn check")]
        assert revise["declarations"][-1]["source"].encode() == expected
        assert graph(query("deps", name="test_other")) == [(8, 0)]
        assert query("deps", file=0, byte=native.rindex(b"array_set"))["error"]["code"] == "no_symbol"
        builtin = native.index(b"array_set")
        assert query("deps", file=0, byte=builtin)["error"]["code"] == "unresolved_reference"
        for i, name in enumerate(("base", "offset", "value"), 2):
            hit = reference(0, native.index(name.encode(), builtin), name, 5)
            assert graph(hit) == [(i, 0), (5, 1), (7, 2)] and hit["tests"] == ["test_update"]
        slot = reference(0, native.index(b"Slot.At", builtin), "Slot", 5)
        assert reference(0, native.index(b"At(", builtin), "At", 5) == slot
        assert graph(slot) == [(1, 0), (3, 1), (5, 1), (7, 2)]
        width = query("impact", name="WIDTH")
        assert graph(width) == [(0, 0), (5, 1), (6, 1), (7, 2)]
        for marker, owner in ((b"WIDTH+", 5), (b"WIDTH],u64>=", 5), (b"WIDTH],u64>)", 6)):
            assert reference(0, native.index(marker), "WIDTH", owner) == width

        for file, side, caller in ((1, "west", 9), (2, "east", 12)):
            data = parts[file]
            for mode in ("deps", "impact"):
                assert query(mode, name="array_set", offset=0, limit=1)["error"]["code"] == "ambiguous_name"
            # Direct and callback argument sites select the same private
            # function. The parameter call in apply has no global target.
            hit = reference(file, data.index(b"array_set"), "array_set", caller)
            assert reference(file, data.index(b"array_set)"), "array_set", caller) == hit
            assert graph(hit) == [(caller, 1), (caller + 2, 0)] and hit["tests"] == ["test_" + side]
            assert hit["declarations"][-1]["source"].encode() == data.splitlines()[-1]
            assert graph(reference(file, data.index(b"apply"), "apply", caller, "deps")) == [(caller + 1, 0)]
            assert query("impact", file=file, byte=data.rindex(b"array_set(40)"))["error"]["code"] == "no_symbol"
            assert graph(query("deps", id=caller)) == [(caller, 0), (caller + 1, 1), (caller + 2, 1)]

        # Swapping the two files reuses the same IDs and positions for
        # different helpers. Neither process should accept the other's guard.
        swapped = [files[0], files[2], files[1]]
        other = digest(swapped)
        stale, fresh = batch(swapped, [dict(mode="impact", id=11, snapshot=s) for s in (guard, other)])
        assert stale["error"]["code"] == "stale_snapshot" and fresh["tests"] == ["test_east"]
        assert ask(dict(mode="impact", id=11, snapshot=other))["error"]["code"] == "stale_snapshot"
        assert query("impact", id=11)["tests"] == ["test_west"]
        assert query("deps", name="test_update") == deps

    # The same three-argument call binds to a later shared declaration.
    # The unrelated local array and its subscript are still ordinary values.
    shared = tmp / "shared.oil"
    shared.write_bytes(b"fn array_set(a:[u64;2],i:u64,x:u64)->result<[u64;2],u64>{ok(array_with(a,1,x))}")
    impact, call, local = batch([files[0], shared], [
        named("array_set"), {"mode": "impact", "file": 0, "byte": builtin},
        {"mode": "deps", "file": 0, "byte": native.rindex(b"array_set")},
    ])
    assert call.pop("cursor")["owner"] == 5 and call == impact
    assert [(r["name"], r["distance"]) for r in impact["declarations"]] == [
        ("revise", 1), ("test_update", 2), ("array_set", 0)]
    assert impact["declarations"][-1]["source"].encode() == shared.read_bytes()
    assert local["error"]["code"] == "no_symbol"


def source_cases(tmp):
    path = tmp / 'café "quotes"\\\t\n.oil'
    live_edits(path)
    path.write_bytes(b"const A:u64[0..=missing]=absent;")
    compare([path], [(position(0, 1, 17), "unresolved_reference"), (position(0, 1, 10), "no_symbol"),
                     (position(0, 1, 26), "unresolved_reference"), (named("A"), None)])
    path.write_bytes(b"fn score()->u64 { 1 }\nfn work()->u64 { score() }\nmodel score { step work; }")
    compare([path], [(named("score"), "ambiguous_name"), (position(0, 2, 22, "impact"), None),
                     (position(0, 3, 7), None), (named("score", "deps"), "ambiguous_name"),
                     (position(0, 3, 20), None)])
    body = '\tlet s = "😀é"; A(x: p.x).x'.encode()
    path.write_bytes(b"record A(x:u64);\r\nrecord B(x:u64);\r\nfn field(p:B)->u64 {\r\n" +
                     body + b"\r\n}\r\nfn choose<T>(a:T)->T { a }\r\nfn read(b:Missing)->unit { print(b.x) }")
    compare([path], [(position(0, 4, body.index(b"x:") + 1), None),
                     (position(0, 4, body.index(b"p.x") + 3, "impact"), None),
                     (position(0, 4, len(body) + 1), "no_symbol"), (position(0, 6, 11), None),
                     (position(0, 7, 11), "unresolved_reference"), (position(0, 7, 29), "unresolved_reference"),
                     (position(0, 7, 36), "unresolved_reference"), (position(0, 7, 34), "no_symbol")])
    path.write_bytes(b"fn left()->bool { right() }\nfn right()->bool { left() }\n"
                     b"fn test_x()->bool { left() }\nfn test_arg(x:bool)->bool { right() }\n"
                     b"fn test_effect()->bool needs { stdout } { left() }")
    docs = compare([path], [(named("left"), None), (named("right", "deps"), None),
                            (named("test_x", "deps"), None), (named("right"), None)])
    assert docs[0]["tests"] == docs[-1]["tests"] == ["test_x"] and docs[1]["tests"] == []
    assert batch([path], [TESTS])[0]["tests"] == ["test_x"]
    path.write_bytes(b'fn text()->unit { // \xff\xf0\x01\t\r\n "a\\"b\\\\c" }')
    compare([path], [(named("text"), None)])
    path.write_bytes(b"fn split()->unit {")
    other = tmp / "tail.oil"
    other.write_bytes(b"}\nfn okay()->unit {}")
    compare([path, other], [(named("split"), "cross_file_declaration"), (named("okay", "deps"), None)])
    assert json.loads(run(SESSION, "--help"))["requestBytes"] == 4096
    for args in ([], ["--"], ["-"], ["--unknown", path]):
        assert json.loads(run(SESSION, *args, exit_code=2))["error"]["code"] == "usage"
    assert json.loads(run(SESSION, "x" * 4097, exit_code=2))["error"]["code"] == "path_limit"
    path.unlink()
    assert json.loads(run(SESSION, path, exit_code=2))["error"]["code"] == "read_source"
    for source in (b"fn bad()->unit {", b"fn f()->unit {}\0", b"fn f()->unit {} fn f()->unit {}",
                   b"fn f(x:option<>)->unit{}", b"fn f(x:fn(Missing)->u64)->unit{}",
                   b"fn f()->result<[u64;8],u64>{}", b"fn f(r:result<[u64;2],bool>)->unit{}",
                   b"private fn f()->result<option<u64>,bool>{}",
                   b"private fn f(r:result<u64,option<bool>>)->unit{}",
                   b"private fn f()->unit{let r:result<option<bytes>,u64>>=ok(none);}"):
        path.write_bytes(source)
        expected = run(CONTEXT, "--deps", "f", path, exit_code=2)
        assert run(SESSION, path, data=encode(SNAPSHOT), exit_code=2) == expected


def limits(tmp):
    path = tmp / "large.oil"
    path.write_bytes(b"fn " + b"x" * 256 + b"()->bool { true }")
    compare([path], [(named("x" * 256), None)])
    path.write_bytes(b"fn f()->unit { // ".ljust(4094) + "😀".encode() + b"x" * 65536 + b"\n}")
    query = named("f")
    ref, = compare([path], [(query, None)])
    row, = ref["declarations"]
    assert len(row["source"]) == 4094 and row["sourceOmittedBytes"] == path.stat().st_size - 4094
    # More than 8 MiB of returned roots would exhaust the string arena
    # if requests used the one-shot bytes_from_cells conversion.
    if not RUNNER:
        assert all(doc == ref for doc in batch([path], [query] * 2100))
    path.write_bytes(b"fn f()->bool { true }\n" + b"".join(
        b"fn test_%d()->bool{f()}\n" % i for i in range(700)))
    good = named("f", "deps")
    first, large, tests, again = batch([path], [good, query, TESTS, good])
    assert large["error"]["code"] == tests["error"]["code"] == "response_limit"
    assert first["ok"] and first == again
    pages = batch([path], [dict(TESTS, offset=i, limit=128) for i in range(0, 700, 128)])
    assert [x for page in pages for x in page["tests"]] == [f"test_{i}" for i in range(700)]
    assert [page["nextOffset"] for page in pages] == [128, 256, 384, 512, 640, None]
    for page in pages:
        assert page["matched"] == 700 and page["omitted"] == 1
        assert [row["name"] for row in page["declarations"]] == page["tests"]
    paged([path], query, ["f"], 117)
    one = dict(TESTS, offset=699, limit=1)
    last, overflow, repeat = batch([path], [one, TESTS, one])
    assert last == repeat and last["tests"] == ["test_699"]
    assert overflow["error"]["code"] == "response_limit"
    # A single huge name can bypass the regular 64 KiB output buffer.
    path.write_bytes(b"fn f()->bool { true }\nfn " + b"x" * 70000 + b"()->bool { f() }")
    large, small = batch([path], [query, good])
    assert large["error"]["code"] == "response_limit" and small["ok"]
    # The loader stages the digest in the token area. Exercise the last
    # legal token record and EOF after that space has been reused.
    for field, size, source, extra, code in [
        ("bytes", 2097152, b"fn f()->bool { true }\n".ljust(2097152), b" ", "source_limit"),
        ("tokens", 524288, b"fn f()->unit {" + b";" * (524288 - 8) + b"}", b";", "token_limit"),
        ("total", 16384, b"".join(b"fn a%d()->unit{}" % i for i in range(16384)),
         b"fn last()->unit{}", "declaration_limit"),
    ]:
        path.write_bytes(source)
        assert batch([path], [SNAPSHOT])[0][field] == size
        path.write_bytes(source + extra)
        assert json.loads(run(SESSION, path, exit_code=2))["error"]["code"] == code


if __name__ == "__main__":
    project_cases()
    constant_cases()
    protocol_cases()
    with tempfile.TemporaryDirectory() as directory:
        source_cases(Path(directory))
        private_cases(Path(directory))
        array_set_cases(Path(directory))
        option_result_cases(Path(directory))
        option_callback_cases(Path(directory) / "callbacks.oil")
        limits(Path(directory))
    print("osession stream, snapshot, private navigation, array_set, option results, limits and one-shot parity tests passed")
