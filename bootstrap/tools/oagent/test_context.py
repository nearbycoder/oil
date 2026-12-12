"""Run test_context.py CONTEXT [OINDEX [EMULATOR]] from any directory."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile


bootstrap = Path(__file__).resolve().parents[2]
project = bootstrap / "examples/project"
frames = bootstrap / "examples/frames"
stock_files = [project / name for name in ("vendor/stock/order.oil", "src/receipt.oil", "src/main.oil")]
frame_files = [frames / "src/protocol.oil", frames / "src/main.oil"]


def run(*args, error=None, env=None):
    result = subprocess.run([*sys.argv[3:], *args], capture_output=True, timeout=10, env=env)
    assert result.returncode == (2 if error else 0) and not result.stderr, result
    doc = json.loads(result.stdout)
    assert doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error, doc
    return doc, len(result.stdout)


def query(mode, root, paths):
    args = ["--" + mode, root, *paths]
    doc, size = run(sys.argv[1], *args)
    assert (doc["schema"], doc["mode"], doc["root"]) == ("oil.context.v1", mode, root)
    assert doc["files"] == list(map(str, paths))
    rows = doc["declarations"]
    assert doc["matched"] == len(rows) == doc["total"] - doc["omitted"]
    files = [path.read_bytes() for path in paths]
    for row in rows:
        data = files[row["file"]]
        assert 0 <= row["start"] < row["end"] <= len(data)
        span = data[row["start"]:row["end"]]
        assert row["name"].encode() in span and row["name"] in row["signature"]
        if row["distance"] == 0:
            assert row["name"] == root
            length = len(span) - row.get("sourceOmittedBytes", 0)
            assert row["source"] == span[:length].decode("utf-8", "replace")
        else:
            assert "source" not in row and "sourceOmittedBytes" not in row
    if len(sys.argv) > 2:
        full, full_size = run(sys.argv[2], "--calls", *args)
        assert size < full_size, (mode, root, size, full_size)
        assert doc["total"] == full["total"] and doc["matched"] == full["matched"]
        assert len(rows) == len(full["declarations"])
        for row, ref in zip(rows, full["declarations"]):
            for key in ("id", "kind", "name", "distance"):
                assert row[key] == ref[key], (key, row, ref)
            assert row["effects"] == ref.get("effects", [])
            assert row["file"] == ref["location"]["file"]
            base = full["files"][row["file"]]["start"]
            assert (row["start"], row["end"]) == (ref["start"] - base, ref["end"] - base)
    return doc, {row["name"]: row for row in rows}


def position(mode, paths, file, line, column, error=None):
    args = ["--position", str(file), str(line), str(column), "--", *paths]
    doc, _ = run(sys.argv[1], "--" + mode, *args, error=error)
    if error:
        return doc["error"]
    assert (doc["schema"], doc["mode"]) == ("oil.context.v1", mode)
    root, = [row for row in doc["declarations"] if row["distance"] == 0]
    assert doc["root"] == root["name"] and "source" in root
    loc = doc["cursor"]["location"]
    assert (loc["file"], loc["line"]) == (file, line)
    assert loc["column"] <= column < loc["column"] + loc["endByte"] - loc["byte"]
    if len(sys.argv) > 2:
        index, _ = run(sys.argv[2], *args)
        target, = index["declarations"]
        assert root["id"] == target["id"] and doc["cursor"] == index["cursor"]
    return doc


def position_cases(path):
    # A model and function can share a spelling. Follow one declaration ID
    # even when the other is reachable through two real edges.
    path.write_bytes(b"fn score()->u64 { 1 }\nfn work()->u64 { score() }\nmodel score { step work; }\n")
    for mode in ("impact", "deps"):
        problem, _ = run(sys.argv[1], "--" + mode, "score", path, error="ambiguous_name")
        assert problem["error"]["line"] == 3
    fn = position("impact", [path], 0, 2, 22)
    model = position("deps", [path], 0, 3, 7)
    assert [r["distance"] for r in fn["declarations"]] == [0, 1, 2]
    assert [r["distance"] for r in model["declarations"]] == [2, 1, 0]
    assert position("deps", [path], 0, 3, 20)["root"] == "work"

    # Tabs, CR and UTF-8 bytes count individually. A label and a projection
    # with identical text can target different records on the same line.
    body = '\tlet s = "😀é"; A(x: p.x).x'.encode()
    path.write_bytes(b"record A(x: u64);\r\nrecord B(x: u64);\r\nfn value(p: B)->u64 {\r\n"
                     + body + b"\r\n}\r\nfn choose<T>(x:T)->T { x }")
    for col, owner in [(body.index(b"x:") + 1, "A"), (body.index(b"p.x") + 3, "B"), (len(body), "A")]:
        assert position("deps", [path], 0, 4, col)["root"] == owner
    assert position("impact", [path], 0, 2, 10)["root"] == "B"
    for col in (11, 16, 20):
        assert position("deps", [path], 0, 6, col)["root"] == "choose"
    for col in (1, body.index(b'"') + 2, len(body) + 1, len(body) + 2):
        issue = position("impact", [path], 0, 4, col, "no_symbol")
        assert (issue["line"], issue["column"]) == (4, col)
    for file, line, col in [(1, 1, 1), (0, 7, 1), (0, 0, 1), (0, 2, 0), (0, 4, len(body) + 3),
                            (-1, 1, 1), (0, "?", 1), (0, 1, "00000001")]:
        position("deps", [path], file, line, col, "invalid_position")

    # The base of a record update can start with a call or a local.
    body = b"fn copy(p:A)->A { let q = A(..p); A(..base(q)) }"
    path.write_bytes(b"record A(x:u64);\nfn base(p:A)->A { p }\n" + body)
    position("deps", [path], 0, 3, body.index(b"..p") + 3, "no_symbol")
    assert position("deps", [path], 0, 3, body.index(b"base") + 1)["root"] == "base"

    # Neither an unknown receiver nor a local read links to a same-named
    # declaration. Builtins have no declaration in the supplied files.
    body = b"fn f(p: Missing)->u64 { unknown(p.x); print(p); A(y: 1).z }"
    path.write_bytes(b"record A(x: u64);\nfn x()->u64 { 0 }\n" + body)
    for spelling in (b"Missing", b"unknown", b"x", b"print", b"y", b"z"):
        col = body.index(spelling) + 1
        issue = position("impact", [path], 0, 3, col, "unresolved_reference")
        assert (issue["file"], issue["line"], issue["column"]) == (str(path), 3, col)
    position("deps", [path], 0, 3, body.index(b"p.x") + 1, "no_symbol")
    position("deps", [path], 0, 3, len(body) + 1, "no_symbol")


def constant_cases(definitions, users):
    # MIN occurs only in a range. UNIT occurs both in a bound and the
    # initializer. Neither a comment nor a field named LIMIT is a read.
    source = (b"const MIN:u64=1;\r\nconst UNIT:u64=4;\r\n"
              b"const LIMIT:u64[MIN..=UNIT*8]= // \"unused\"\r\n (UNIT+2)*3;")
    definitions.write_bytes(source)
    users.write_bytes(b"record Span(n:u64[0..=LIMIT]);\n"
                      b"record Independent(LIMIT:u64); // MIN\n"
                      b"fn size()->u64[0..=LIMIT]{LIMIT}\n"
                      b"fn test_size()->bool{size()==18}")
    paths = [definitions, users]
    deps, rows = query("deps", "LIMIT", paths)
    assert [(r["name"], r["distance"]) for r in rows.values()] == [("MIN", 1), ("UNIT", 1), ("LIMIT", 0)]
    assert all(r["kind"] == "const" and not r["effects"] for r in rows.values())
    assert rows["LIMIT"]["signature"] == "const LIMIT: u64[MIN..=UNIT * 8] = (UNIT + 2) * 3;"
    assert rows["LIMIT"]["source"].encode() == source[source.index(b"const LIMIT"):]
    impact, rows = query("impact", "MIN", paths)
    assert {name: row["distance"] for name, row in rows.items()} == {
        "MIN": 0, "LIMIT": 1, "Span": 2, "size": 2, "test_size": 3}
    assert impact["tests"] == ["test_size"]
    for file, line, col, kind in [(0, 3, 8, "definition"), (1, 1, 24, "reference"),
                                  (1, 3, 21, "reference"), (1, 3, 28, "reference")]:
        doc = position("deps", paths, file, line, col)
        assert doc.pop("cursor")["kind"] == kind and doc == deps
    assert position("impact", paths, 0, 3, 18)["root"] == "MIN"
    assert position("impact", paths, 0, 4, 4)["root"] == "UNIT"
    assert position("impact", paths, 1, 2, 22)["root"] == "Independent"
    position("deps", paths, 0, 4, 8, "no_symbol")
    definitions.write_bytes(b"const A:u64[0..=missing]=absent;")
    position("deps", [definitions], 0, 1, 10, "no_symbol")
    for col in (17, 26):
        position("impact", [definitions], 0, 1, col, "unresolved_reference")


def private_cases(left, right):
    # Native queries can see incomplete bundles. A reference in another
    # file must not jump to the only declaration with that spelling.
    helper = b"private fn test_ok()->bool{true}\n"
    left.write_bytes(helper + b"fn test_left()->bool{test_ok()}")
    right.write_bytes(b"fn test_right()->bool{test_ok()}")
    paths = [left, right]
    position("impact", paths, 1, 1, 24, "unresolved_reference")
    doc, rows = query("impact", "test_ok", paths)
    assert doc["tests"] == ["test_left"] and rows["test_ok"]["source"] == helper.decode().strip()
    right.write_bytes(helper + right.read_bytes())
    run(sys.argv[1], "--impact", "test_ok", *paths, error="ambiguous_name")
    for file, test in enumerate(("test_left", "test_right")):
        doc = position("impact", paths, file, 2, 24)
        assert doc["tests"] == [test]
        assert [(r["file"], r["name"]) for r in doc["declarations"]] == [(file, "test_ok"), (file, test)]


def option_cases(path):
    files = [bootstrap / "tests/option/pass/find.oil"]
    _, rows = query("deps", "main", files)
    assert set(rows) == {"main", "starts_with", "find", "describe", "show"}
    assert rows["describe"]["signature"] == "fn describe(flag: option<bool>) -> option<bytes>"
    assert rows["find"]["signature"] == "fn find(input: bytes, target: u64) -> option<u64>"
    assert position("impact", files, 0, 34, 13)["root"] == "describe"
    # An option annotation, a pattern, its binding and constructor syntax
    # have no global targets. A call inside a constructor still does.
    for line, col in ((18, 20), (20, 10), (20, 15), (20, 24), (21, 10), (38, 32)):
        position("deps", files, 0, line, col, "no_symbol")
    # A matching record name cannot turn an unsupported option payload
    # into a nominal dependency in partially checked source.
    path.write_bytes(b"record Missing(x:u64);\nfn get()->u64{2}\n"
                     b"fn read(x:option<Missing>)->option<u64>{some(get())}")
    position("impact", [path], 0, 3, 19, "unresolved_reference")
    assert position("impact", [path], 0, 3, 46)["root"] == "get"
    assert set(query("deps", "read", [path])[1]) == {"read", "get"}


def callback_cases(path):
    # The global f shares its spelling with the local callback. A model
    # shares a name with a real target, so only a cursor selects it exactly.
    lines = [
        b"fn invoke(f:fn(u64,bool,)->u64,n:u64)->u64{f(n,true)}",
        b"fn relay(f:fn(u64,bool)->u64,seed:fn()->u64)->u64{invoke(f,seed())}",
        b"fn answer()->u64{relay(add,base)}",
        b"fn test_answer()->bool{answer()==42}",
        b"fn f(x:u64,b:bool)->u64{x}",
        b"fn add(x:u64,b:bool)->u64{if b{wrap_add(x,1)}else{x}}",
        b"fn base()->u64{41}",
        b"fn broken()->u64{relay(absent,base)}",
        b"model add{}",
    ]
    path.write_bytes(b"\n".join(lines))
    _, rows = query("deps", "answer", [path])
    assert {name: row["distance"] for name, row in rows.items()} == {
        "answer": 0, "relay": 1, "invoke": 2, "add": 1, "base": 1}
    assert rows["relay"]["signature"] == "fn relay(f: fn(u64, bool) -> u64, seed: fn() -> u64) -> u64"
    assert rows["invoke"]["signature"] == "fn invoke(f: fn(u64, bool,) -> u64, n: u64) -> u64"
    run(sys.argv[1], "--impact", "add", path, error="ambiguous_name")
    target = position("impact", [path], 0, 3, lines[2].index(b"add") + 1)
    assert target["root"] == "add" and target["cursor"]["kind"] == "reference"
    assert target["tests"] == ["test_answer"]
    assert all(row["kind"] == "function" for row in target["declarations"])
    for line, marker in [(1, b"f(n"), (2, b"f,seed"), (2, b"seed()")]:
        position("deps", [path], 0, line, lines[line - 1].index(marker) + 1, "no_symbol")
    position("deps", [path], 0, 8, lines[7].index(b"absent") + 1, "unresolved_reference")
    for annotation, code in [(b'option<"bad">', "expected_option_type"),
                             (b'fn("bad")->u64', "expected_callback_type")]:
        path.write_bytes(b"fn bad(f:" + annotation + b")->unit{}")
        run(sys.argv[1], "--deps", "bad", path, error=code)


def main():
    help_doc, _ = run(sys.argv[1], "--help")
    assert "--position" in help_doc["usage"] and help_doc["coordinates"]["columnUnit"] == "byte"
    for args in [[], ["--impact", "order", "--"], ["--deps", "--position", "0", "1", "1"],
                 ["--position", "0", "1", "1", *stock_files], ["--impact", "bad!", *stock_files]]:
        issue, _ = run(sys.argv[1], *args, error="usage")
        assert issue["schema"] == "oil.context.v1" and "ocontext" in issue["error"]["message"]

    doc, rows = query("impact", "order", stock_files)
    assert (doc["total"], doc["matched"], doc["omitted"]) == (8, 5, 3)
    assert doc["tests"] == ["test_exact_stock", "test_shortfall", "test_remaining"]
    assert set(rows) == {"order", "main", *doc["tests"]}
    assert rows["order"]["signature"] == "fn order(stock: u64, requested: u64) -> Order"
    assert rows["main"]["effects"] == ["stdout"] and rows["main"]["file"] == 2
    by_call = position("impact", stock_files, 2, 4, 24)
    assert by_call.pop("cursor")["name"] == "order" and by_call == doc
    assert position("deps", stock_files, 1, 6, 16)["root"] == "Order"
    assert position("impact", stock_files, 2, 6, 18)["root"] == "Receipt"
    position("impact", stock_files, 0, 1, 12, "no_symbol")
    if not sys.argv[3:]:
        standalone, _ = run(Path(sys.argv[1]).resolve(), "--impact", "order", "--", *stock_files, env={"PATH": ""})
        assert standalone == doc

    doc, rows = query("deps", "decode", frame_files)
    assert set(rows) == {"Header", "FrameError", "validate", "octet", "decode"}
    assert not doc["tests"]
    assert rows["Header"]["signature"] == "record Header(channel: u64[1..=15], size: u64[0..=255]);"
    assert rows["FrameError"]["kind"] == "enum" and "MissingByte(u64)" in rows["FrameError"]["signature"]
    assert rows["decode"]["signature"] == "fn decode(borrow frame: slice) -> result<Header, FrameError>"
    assert rows["decode"]["effects"] == ["native"]
    doc, rows = query("impact", "validate", frame_files)
    assert rows["main"]["distance"] == 2
    assert doc["tests"] == ["test_empty_payload", "test_maximum_payload", "test_wrong_length"]

    missing, _ = run(sys.argv[1], "--impact", "absent", *stock_files, error="missing_root")
    assert missing["schema"] == "oil.context.v1" and missing["error"]["name"] == "absent"

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'café "quoted"\\\t\n.oil'
        path.write_bytes(
            '// 😀é\r\nfn choose<T>(a: T, // "in signature"\r\n\tb: T) -> T {\r\n'
            '\t// 😀 "\\ \x01\r\n\tlet s = "a\\"b\\\\c\\n"; a\r\n}\r\n'
            'fn test_args(x: bool) -> bool { choose(x, false) }\n'
            'fn test_effect() -> bool needs { stdout } { choose(true, false) }\n'
            'fn test_ok() -> bool { choose(true, false) }'.encode()
        )
        doc, rows = query("impact", "choose", [path])
        assert doc["tests"] == ["test_ok"]
        assert rows["choose"]["signature"] == "fn choose<T>(a: T, b: T) -> T"
        path.write_bytes(b"fn f()->unit { // \xff\n}")
        row = run(sys.argv[1], "--deps", "f", path)[0]["declarations"][0]
        assert row["source"] == "fn f()->unit { // \ufffd\n}"

        # A cut in the middle of a four-byte scalar must omit the whole scalar.
        prefix = b"fn large()->unit { // "
        for n in range(4093, 4097):
            path.write_bytes(prefix.ljust(n) + "😀".encode() + b"x" * 65536 + b"\n}")
            large, _ = run(sys.argv[1], "--deps", "large", path)
            row, = large["declarations"]
            assert row["source"].encode() == prefix.ljust(n)
            assert row["sourceOmittedBytes"] == path.stat().st_size - n
            assert row["end"] == path.stat().st_size

        other = Path(tmp) / "other.oil"
        path.write_bytes(b"fn split()->unit {")
        other.write_bytes(b"}")
        run(sys.argv[1], "--deps", "split", path, other, error="cross_file_declaration")
        position_cases(path)
        constant_cases(path, other)
        private_cases(path, other)
        option_cases(path)
        callback_cases(path)

    # Compare a large transitive closure as well as the small project fixtures.
    doc, rows = query("impact", "emit", [bootstrap / "oil.oil"])
    assert doc["omitted"] and len(rows) > 30
    print("oagent context tests passed")


if __name__ == "__main__":
    main()
