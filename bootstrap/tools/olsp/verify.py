"""Black-box stdio tests. Run from bootstrap through verify.sh."""
from bisect import bisect_right
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys

uri = 'file:///work/"α"/🌱.oil'
outline = "documentSymbol"
mib = 1 << 20


def frame(body):
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


def rpc(method, id=None, params=None, *, ascii=False):
    msg = {"jsonrpc": "2.0", "method": method}
    if id is not None:
        msg["id"] = id
    if params is not None:
        msg["params"] = params
    return frame(json.dumps(msg, ensure_ascii=ascii, separators=(",", ":")).encode())


def opened(text, path=uri, version=1):
    doc = dict(uri=path, languageId="oil", version=version, text=text)
    return rpc("textDocument/didOpen", params={"textDocument": doc}, ascii=True)


def changed(text, version, path=uri, *, ascii=False):
    changes = text if isinstance(text, list) else [{"text": text}]
    return rpc("textDocument/didChange", params={
        "textDocument": {"uri": path, "version": version}, "contentChanges": changes}, ascii=ascii)


def closed(path=uri):
    return rpc("textDocument/didClose", params={"textDocument": {"uri": path}})


def query(id, method=outline, pos=None, path=uri):
    params = {"textDocument": {"uri": path}}
    if pos is not None:
        params["position"] = pos
    return rpc("textDocument/" + method, id, params)


init = rpc("initialize", 0, {"capabilities": {}, "rootUri": None})
shutdown = rpc("shutdown", 99)
exit_notice = rpc("exit")
finish = shutdown + exit_notice


def parse(data, diagnostics=False):
    replies = []
    while data:
        header = re.match(rb"Content-Length: ([0-9]+)\r\n\r\n", data)
        assert header, data[:100]
        end = header.end() + int(header[1])
        assert end <= len(data)
        reply = json.loads(data[header.end():end].decode())
        assert reply["jsonrpc"] == "2.0", reply
        if diagnostics and "method" in reply:
            assert reply["method"] == "textDocument/publishDiagnostics"
            assert set(reply) == {"jsonrpc", "method", "params"}
        else:
            assert "id" in reply and ("result" in reply) != ("error" in reply), reply
        replies.append(reply)
        data = data[end:]
    return replies


def run(data, status=0):
    wire = None
    for cmd in commands:
        p = subprocess.run(cmd, input=data, capture_output=True, timeout=40)
        assert (p.returncode, p.stderr) == (status, b""), (cmd, p.returncode, p.stderr, p.stdout[-100:])
        if wire is not None:
            assert wire == p.stdout, "response bytes differ between targets"
        wire = p.stdout
    return parse(wire)


def session(data):
    start, *rows, stop = run(init + data + finish)
    assert start["id"] == 0 and "result" in start, start
    assert stop == {"jsonrpc": "2.0", "id": 99, "result": None}, stop
    return rows


def error(row, id, code):
    assert row["id"] == id and row["error"]["code"] == code and row["error"]["message"], row


def interactive(cmd):
    # Verify the response arrives before EOF. Force partial reads in
    # the header, between CR and LF, and inside the final JSON value.
    with subprocess.Popen(cmd, stdin=-1, stdout=-1, stderr=-1, bufsize=0) as p:
        try:
            msg = init.replace(b"Content-Length: ",
                               b"Content-Type: application/vscode-jsonrpc; charset=utf-8\r\ncOnTeNt-LeNgTh:\t")
            for piece in [msg[:4], msg[4:msg.index(b"\n")], msg[msg.index(b"\n"):-1]]:
                p.stdin.write(piece)
                assert not select.select([p.stdout], [], [], 0.025)[0]
            p.stdin.write(msg[-1:])
            data = b""
            while True:
                assert select.select([p.stdout], [], [], 5)[0], "initialize stalled"
                block = os.read(p.stdout.fileno(), 4096)
                assert block
                data += block
                header = re.match(rb"Content-Length: ([0-9]+)\r\n\r\n", data)
                if header and len(data) >= header.end() + int(header[1]):
                    break
            reply, = parse(data)
            caps = reply["result"]["capabilities"]
            assert caps["positionEncoding"] == "utf-16"
            assert caps["textDocumentSync"] == {"openClose": True, "change": 1}
            for key in ["definition", "documentSymbol", "hover"]:
                assert caps[key + "Provider"] is True
            out, err = p.communicate(finish, timeout=5)
            assert p.returncode == 0 and not err
            assert parse(out) == [{"jsonrpc": "2.0", "id": 99, "result": None}]
        finally:
            if p.poll() is None:
                p.kill()


def protocol():
    for cmd in commands:
        interactive(cmd)
    assert run(b"") == []
    assert run(exit_notice, 1) == []
    assert run(init + exit_notice, 1)[0]["id"] == 0
    before, ready, again, unknown, long, stop, after = run(
        opened("fn hidden()->unit{}") + query(4) + init + rpc("initialized") + init
        + rpc("$/cancelRequest", params={"id": 7}) + rpc("ignored")
        + rpc("notKnown", '⚓"\\\n') + rpc("x" * 500, -2147483648) + shutdown
        + query(2147483647) + exit_notice + b"ignored after exit")
    error(before, 4, -32002)
    assert "result" in ready and stop["result"] is None
    error(again, 0, -32600)
    error(unknown, '⚓"\\\n', -32601)
    error(long, -2147483648, -32601)
    error(after, 2147483647, -32600)
    bad, valid = session(rpc("shutdown", 1, {"error": True}) +
                         rpc("exit", params=42) + query(2))
    error(bad, 1, -32602)
    assert valid["result"] is None

    for data in [
        b"\r\n", b"X: y\r\n\r\n", b"Content-Length: 1\n\nx",
        b"Content-Length: 2\r\nCONTENT-LENGTH: 2\r\n\r\n{}",
        b"Content-Length: 3\r\n\r\n{}", b"Content-Length: 5\r",
        b"Bad\x00Header: x\r\n" + init, b"X:" + b"a" * 8192 + b"\r\n" + init,
        b"X:" + b"a" * 4100 + b"\r\nY:" + b"b" * 4100 + b"\r\n" + init,
        *(b"Content-Length: " + n + b"\r\n\r\n" + init for n in
          [b"", b"-2", b"2 3", b"4.0", b"4194305", b"18446744073709551616"]),
    ]:
        assert run(data, 2) == []

    # Valid framing isolates parse errors from the next request.
    invalid_json = [b"", b"{", b'"\xff"', b'"\\ud800"', b"[]" * 2, b"[" * 129 + b"]" * 129]
    invalid_json.append(b"[" + b"0," * 32767 + b"0]")
    invalid_rpc = [
        b"[]", b"{}", b'{"jsonrpc":"2.0","method":false}',
        rb'{"jsonrpc":"2.0","method":"x","id":1,"\u0069d":2}',
        b'{"jsonrpc":"2.0","method":"x","id":null}',
        b'{"jsonrpc":"2.0","method":"x","id":1.5}',
        b'{"jsonrpc":"2.0","method":"x","id":2147483648}',
        b'{"jsonrpc":"2.0","method":"x","id":"' + b"a" * 65535 + b'"}',
    ]
    rows = session(b"".join(map(frame, invalid_json + invalid_rpc)) +
                   query(2, "hover") + query(3, "definition", {"line": -1, "character": 0})
                   + query(4, "definition", {"line": 0, "character": 2.5}) + query("valid"))
    assert len(rows) == len(invalid_json) + len(invalid_rpc) + 4
    for i, row in enumerate(rows[:-4]):
        error(row, None, -32700 if i < len(invalid_json) else -32600)
    for i, row in enumerate(rows[-4:-1]):
        error(row, i + 2, -32602)
    assert rows[-1]["id"] == "valid" and rows[-1]["result"] is None


def point(text, i, encoding="utf-16"):
    lines = re.split(r"\r\n|\r|\n", text[:i])
    codec, unit = {"utf-8": ("utf-8", 1), "utf-16": ("utf-16-le", 2),
                   "utf-32": ("utf-32-le", 4)}[encoding]
    return {"line": len(lines) - 1, "character": len(lines[-1].encode(codec)) // unit}


def span(text, token, at=0, encoding="utf-16"):
    begin = text.index(token, at)
    return {"start": point(text, begin, encoding), "end": point(text, begin + len(token), encoding)}


def encodings():
    text = 'fn tag()->bytes{"λ🌱中"} fn start()->unit{let s="α🍋β";start()}'
    for offered, encoding in [(["unknown", "utf-8", "utf-16"], "utf-8"),
                              (["utf-32", "utf-8"], "utf-32"),
                              (["utf-16", "utf-8"], "utf-16"),
                              ([], "utf-16"), (["unsupported"], "utf-16"), ("utf-8", "utf-16")]:
        caps = {"general": {"positionEncodings": offered},
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}}}
        definition = span(text, "start", encoding=encoding)
        site = span(text, "start", text.rindex("start"), encoding)
        # Standalone mode must stay silent on open, even for a cycle.
        ready, symbols, target, hover, stopped = run(
            rpc("initialize", 0, {"capabilities": caps}) + opened(text) + query(1)
            + query(2, "definition", site["start"]) + query(3, "hover", site["start"]) + finish)
        assert ready["result"]["capabilities"]["positionEncoding"] == encoding
        assert symbols["result"][1]["selectionRange"] == definition
        assert target["result"] == {"uri": uri, "range": definition}
        assert hover["result"]["range"] == site
        assert stopped["id"] == 99


def navigation():
    head = 'export fn cost( // "α" \\🌱\r\n    x:u64) -> u64 needs { stdout }'
    lead = 'fn label()->bytes{"漢e\u0301🐋"}\t'
    body = ' { print("😀"); x }'
    text = ("use helpers;\rrecord Pair(x:u8, y:u64);\r\nenum Event { Data(Pair), Num(u64) }\n"
            + lead + head + body + '\rfn first<T>(a:T)->T{a}\n'
            + 'fn use_it(p:Pair)->unit{print("🤔cost"); print(cost(p.y)); Event.Data(p); missing()}\n'
            + '// cost(0)\nmodel Example { run cost; }')
    site = text.index("cost(p")
    rows = session(opened(text) + query("symbols") +
                   query("hover", "hover", point(text, site + 1)) +
                   b"".join(query(i, "definition", point(text, off)) for i, off in enumerate([
                       site + 2, text.index("p.y") + 2, text.index("Event.Data") + 6,
                       text.index("a:T") + 2, text.rindex("cost"), text.index("p:Pair") + 2,
                       text.index('cost"'), text.index("missing"), text.index("// cost") + 3, site + 4,
                   ])) + query("split", "definition", point(text, text.index("🤔"))) +
                   query("large", "hover", {"line": 2147483647, "character": 2147483647}))
    symbols, hover, *defs = rows
    pairs, event, label, cost, first, use_it, model = symbols["result"]
    assert [(s["name"], s["kind"]) for s in symbols["result"]] == [
        ("Pair", 23), ("Event", 10), ("label", 12), ("cost", 12), ("first", 12),
        ("use_it", 12), ("Example", 2)]
    assert cost["selectionRange"] == span(text, "cost")
    assert cost["range"] == span(text, head + body)
    assert label["range"] == span(text, lead.rstrip())
    assert pairs["children"][1]["selectionRange"] == span(text, "y", text.index("x:u8"))
    assert event["children"][0]["range"] == span(text, "Data(Pair)")
    assert hover["result"] == {"contents": {"kind": "plaintext", "value": head},
                               "range": span(text, "cost", site)}
    for i, target in enumerate(["cost", "y", "Data", "T", "cost", "Pair"]):
        assert defs[i]["id"] == i
        assert defs[i]["result"] == {"uri": uri, "range": span(text, target)}, defs[i]
    assert len(defs) == 12 and all(row["result"] is None for row in defs[6:]), defs[6:]

    # At a high/low surrogate boundary the next token must not be selected.
    unusual = "fn f()->unit{🌱f()}"
    split = point(unusual, unusual.index("🌱"))
    split["character"] += 1
    half, whole = session(opened(unusual) + query(1, "definition", split)
                          + query(2, "definition", point(unusual, unusual.rindex("f"))))
    assert half["result"] is None and whole["result"]["range"] == span(unusual, "f", 2)


def declarations():
    text = ("const BASE: u64 = 4;\n"
            "const LIMIT: u64 = 2 * BASE;\n"
            "record Box<T>(maybe:option<T>,value:T);\n"
            "fn identity(x:u64)->u64 { x }\n"
            "fn apply(f:fn(u64)->u64,x:u64)->u64 { f(x) }\n"
            "fn read(x:u64[0..=LIMIT])->option<u64> { some(apply(identity,x)) }\n"
            "fn read_limit()->option<u64> { read(LIMIT) }")
    sites = [("BASE;", "BASE"), ("LIMIT]", "LIMIT"), ("LIMIT)", "LIMIT"),
             ("T>,value", "T"), ("T);", "T"), ("identity,x", "identity"), ("f(x)", None)]
    rows = session(opened(text) + query("symbols") +
                   b"".join(query(i, "definition", point(text, text.index(at)))
                            for i, (at, _) in enumerate(sites)) +
                   b"".join(query(i, "hover", point(text, text.index(at)))
                            for i, at in enumerate(["LIMIT]", "apply(identity", "read(LIMIT"])))
    assert [(s["name"], s["kind"]) for s in rows[0]["result"]] == [
        ("BASE", 14), ("LIMIT", 14), ("Box", 23), ("identity", 12),
        ("apply", 12), ("read", 12), ("read_limit", 12)]
    assert len(rows) == len(sites) + 4
    for (site, target), reply in zip(sites, rows[1:-3]):
        start = text.index("Box<") if target == "T" else 0
        expected = {"uri": uri, "range": span(text, target, start)} if target else None
        assert reply["result"] == expected, (site, reply)
    assert [r["result"]["contents"]["value"] for r in rows[-3:]] == [
        "const LIMIT: u64 = 2 * BASE;", "fn apply(f:fn(u64)->u64,x:u64)->u64",
        "fn read(x:u64[0..=LIMIT])->option<u64>"]


def readings():
    # Include adjacent empty and typed variants, and put a multibyte
    # literal before the hole that calls the same-named user function.
    text = readings_source().replace("next {format", "🌱 {{format}} {format")
    cases = [("Data)", "Data"), ("bytes>::Found", "Found"),
             ("Stop, bytes>::", "Stop"), ("Missing if", "Missing"),
             ("s.active", "active"), ("s.count", "count"), ("try passengers", "passengers"),
             ("on_exit finish", "finish"), ("{format(on_exit)", "format")]
    # Offsets for declaration targets are independent of the CLI. The
    # header comments deliberately contain the public declaration names.
    start = text.index("record Stop")
    sites = [(text.index(name, text.index(marker)), name) for marker, name in cases]
    sites.extend((text.index(at), None) for at in ("on_exit finish", "format(100", "format}}"))
    at = text.index("Missing if")
    enum = "enum Reading<Data, Problem> { Missing, Found(Data), Fault(Problem), Closed }"
    for encoding in ("utf-8", "utf-16", "utf-32"):
        caps = {"general": {"positionEncodings": [encoding]}}
        _, outline_row, hover, *rest = run(
            rpc("initialize", 0, {"capabilities": caps}) + opened(text) + query("outline")
            + query("hover", "hover", point(text, at, encoding))
            + b"".join(query(i, "definition", point(text, pos, encoding))
                       for i, (pos, _) in enumerate(sites)) + finish)
        children = outline_row["result"][1]["children"]
        assert [child["range"] for child in children] == [
            span(text, item, text.index(enum), encoding)
            for item in ("Missing", "Found(Data)", "Fault(Problem)", "Closed")]
        assert hover["result"] == {"contents": {"kind": "plaintext", "value": enum},
                                   "range": span(text, "Missing", at, encoding)}
        for (pos, name), reply in zip(sites, rest[:-1], strict=True):
            begin = text.index(enum) if name in ("Data", "Found", "Missing") else start
            if name == "format":
                begin = text.index("fn format")
            expected = dict(uri=uri, range=span(text, name, begin, encoding)) if name else None
            assert reply["result"] == expected, (pos, reply, expected)


def readings_source():
    return "\r\n".join(Path("tools/oindex/examples/readings", n + ".oil").read_text()
                       for n in ("library", "main"))


def edits():
    a = "fn original()->unit{}"
    b = "fn replacement()->unit{}"
    c = "record Kept(z:bool);"
    alt = "untitled:another"
    data = (changed(a, 1) + query(1) + opened(a, version=-2) + opened(c, alt)
            + changed([{"text": ""}, {"text": b}], -1) + query(2)
            + changed(a, -2) + changed(a, -1) + query(3)
            + changed([{"text": a}, {"range": {}, "text": ""}], 0) + query(4)
            + changed([], 0) + changed([{"text": 5}], 0) + query(5)
            + query(6, path=alt) + changed("", 0) + query(7) + query(8, path=alt)
            + closed(alt) + query(9, path=alt) + changed(a, 1) + query(10)
            + closed() + query(11) + opened(b) + query(12))
    rows = session(data)
    assert [row["id"] for row in rows] == list(range(1, 13))
    assert [None if r["result"] is None else [s["name"] for s in r["result"]] for r in rows] == [
        None, *[["replacement"]] * 4, ["Kept"], [], ["Kept"], None, ["original"], None, ["replacement"]]


def recovery():
    malformed = [
        "fn", "fn foo(", "fn bad(a:u64, a:u64)->u64{}", "use bad", 'fn x()->unit{"',
        'fn x()->bytes{"bad\\q"}', 'fn x()->bytes{"bad\\', "//\0", "fn x()->u64{(}",
        "record Broken(", "record Bad(x:u64,x:u64);", "enum E{A(u64),A(u64)}",
        "enum E<T>{Empty}", "enum E<T>{Value(T)}fn a(e:E<unit>)->unit{}",
        'fn bad()->unit{print(f"{1")}', 'fn bad()->unit{print(f"{}")}',
        'fn bad()->unit{print(f"{n:02}")}', "fn bad()->unit{on_exit close()}",
        "const BAD:u64 = (4 + );", "const LIMIT: u64 = 2 *", "record Box<T>(x:u64);",
        "fn bad(x:option<>)->unit{}", "fn bad()->option<u64{none}",
        "fn bad(x:i64[-2..=])->bool{true}", "fn f()->unit{let n:i64[-1..=]=0;}",
        "fn bad(f:fn(u64)->)->unit{}", "fn bad(f:fn(u64)->u64 needs{})->unit{}",
        "fn ok()->unit{}fn ok()->unit{}", "fn foo<T,U>(x:T)->T{x}", "model Incomplete {",
        "fn z()->unit needs{stdout,stdout}{}", "fn x()->unit{" + "(" * 8192,
        "fn z(" + ",".join(f"a{i}:u64" for i in range(17)) + ")->unit{}",
        "record R(a:bool);fn z()->unit{" + "!" * 262144 + "}",
    ]
    data = opened("")
    for i, text in enumerate(malformed):
        data += (changed(text, 2 * i + 2) + query("bad")
                 + changed("fn ok()->unit{}", 2 * i + 3) + query("good"))
    rows = session(data)
    assert len(rows) == 2 * len(malformed)
    for i, (bad, good) in enumerate(zip(rows[::2], rows[1::2])):
        assert bad["result"] is None and good["result"][0]["name"] == "ok", i
    # Simulate a sequence of single-key edits through every signature,
    # delimiter and string boundary. A fresh valid edit must always work.
    text = 'record R(x:u8);enum E{V(R)}fn val<T>(v:T)->T{v}fn f()->bytes{"a\\"b"}'
    rows = session(opened("") + b"".join(
        changed(text[:i], i + 2) + query(i) for i in range(len(text) + 1)))
    assert [row["id"] for row in rows] == list(range(len(text) + 1))
    assert [s["name"] for s in rows[-1]["result"]] == ["R", "E", "val", "f"]


def corpus():
    for path in ["oil.oil", "tools/oindex/examples/signals.oil", "tests/portable/packet.oil",
                 "tests/const/protocol/frame.oil", "tests/option/pass/find.oil",
                 "tests/callbacks/apply.oil", "tests/signed-native/temperature.oil",
                 "tools/olsp/prepare.oil"]:
        source = Path(path).read_bytes()
        starts = [0] + [m.end() for m in re.finditer(rb"\r\n|\r|\n", source)]

        def position(byte):
            line = bisect_right(starts, byte) - 1
            prefix = source[starts[line]:byte].decode()
            return {"line": line, "character": len(prefix.encode("utf-16-le")) // 2}

        cli = json.loads(subprocess.check_output([index, path]))
        reply, = session(opened(source.decode()) + query(path))
        actual = reply["result"]
        assert len(actual) == len(cli["declarations"]) > 0
        for symbol, decl in zip(actual, cli["declarations"]):
            assert symbol["name"] == decl["name"]
            loc = decl["location"]
            assert symbol["selectionRange"] == {"start": position(loc["byte"]), "end": position(loc["endByte"])}
            assert symbol["range"] == {"start": position(decl["start"]), "end": position(decl["end"])}


def limits():
    # A complete 4 MiB frame, followed immediately by another request.
    request = query(1).split(b"\r\n\r\n")[1]
    rows = session(frame(request.ljust(4 * mib)) + query(2))
    assert [r["id"] for r in rows] == [1, 2]
    text = "fn full()->unit{}".ljust(2 * mib)
    data = (opened(text) + query(0) + opened(text, "second") + opened("fn third()->unit{}", "third")
            + query(1, path="third") + changed(text + " ", 2) + query(2) + query(3, path="second")
            + changed("fn fit()->unit{}", 2, "third") + query(4, path="third"))
    rows = session(data)
    assert [r["result"] and r["result"][0]["name"] for r in rows] == ["full", None, None, "full", "fit"]
    # The token budget includes all source tokens except the EOF sentinel.
    tokens = "fn exact()->unit{" + ";" * (262144 - 8) + "}"
    huge = "".join(f"fn f{i}()->unit{{}}\n" for i in range(12000))
    exact, over, big, valid = session(opened(tokens) + query(1) + changed(tokens + ";", 2) + query(2)
                                     + changed(huge, 3) + query(3) + query(4, "definition", point(huge, 3)))
    assert exact["result"][0]["name"] == "exact" and over["result"] is None
    error(big, 3, -32603)
    assert valid["result"]["range"] == span(huge, "f0")
    paths = [f"untitled:{i}" for i in range(33)]
    data = b"".join(opened("fn doc()->unit{}", p) for p in paths)
    result = session(data + query(1, path=paths[-1]) + closed(paths[0]) +
                     opened("", paths[-1]) + query(2, path=paths[-1]))
    assert [r["result"] for r in result] == [None, []]


if __name__ == "__main__":
    index, native, emulator, other = sys.argv[1:]
    commands = [[native]] + ([[emulator, other]] if emulator else [])
    for test in [protocol, encodings, navigation, declarations, readings, edits, recovery, corpus, limits]:
        test()
        print(f"olsp {test.__name__} passed on {len(commands)} target(s)", flush=True)
