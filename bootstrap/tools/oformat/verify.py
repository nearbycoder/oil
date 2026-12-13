"""Exercise both adapters against the real ofmt CLI from the bootstrap directory."""
import hashlib
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys

sys.path.insert(0, "tools/ofmt/tests")
from oil_tokens import tokens

formatter, native, emulator, other = sys.argv[1:]
commands = [[native]] + ([[emulator, other]] if emulator else [])
uri = 'file:///work/"α"/🌱.oil'
schema = "oil.format.v1"
limit = 1 << 21


def request(source, path=uri, version=17):
    doc = dict(uri=path, version=version)
    return dict(textDocument=dict(doc, text=source.decode()),
                snapshot=dict(doc, sha256=hashlib.sha256(source).hexdigest()))


def encode(value, ascii=False):
    return json.dumps(value, ensure_ascii=ascii, separators=(",", ":")).encode()


def compare(programs, data=b"", flags=(), status=0):
    wire = None
    for cmd in programs:
        result = subprocess.run([*cmd, *flags], input=data, capture_output=True, timeout=45)
        assert (result.returncode, result.stderr) == (status, b""), (
            cmd, result.returncode, result.stderr, result.stdout[:512])
        if wire is not None:
            assert wire == result.stdout, (cmd, "target responses differ")
        wire = result.stdout
    return wire


def run(data, flags=(), status=0):
    wire = compare(commands, data, flags, status)
    assert wire.endswith(b"\n") and wire.count(b"\n") == 1
    reply = json.loads(wire)
    assert reply["schema"] == schema and reply["ok"] is (status == 0)
    return reply


def minimal(source, edit):
    """Treat each CRLF as one indivisible unit in both ofmt gap strings."""
    start, end = edit["start"], edit["end"]
    old = source[start:end].replace(b"\r\n", b"\0")
    new = edit["text"].encode().replace(b"\r\n", b"\0")
    first = 0
    while first < min(len(old), len(new)) and old[first] == new[first]:
        first += 1
    last = 0
    while last < min(len(old), len(new)) - first and old[-last-1] == new[-last-1]:
        last += 1
    return (start + first + old[:first].count(0),
            end - last - old[len(old)-last:].count(0),
            new[first:len(new)-last].replace(b"\0", b"\r\n"))


def apply(source, edits):
    """Resolve LSP positions in a UTF-16 buffer and reconstruct UTF-8 bytes."""
    text = source.decode()
    utf16 = text.encode("utf-16-le")
    lines = []
    byte = char = 0
    for br in re.finditer(r"\r\n?|\n|\Z", text):
        size = len(text[char:br.start()].encode("utf-16-le"))
        lines.append((byte, size // 2))
        byte += size + 2 * len(br.group())
        char = br.end()

    def offset(point):
        line, col = point["line"], point["character"]
        assert set(point) == {"line", "character"}
        assert type(line) is type(col) is int and 0 <= line < len(lines)
        start, width = lines[line]
        assert 0 <= col <= width
        return start + 2 * col

    cursor = local = 0
    patches = []
    result = bytearray()
    for edit in edits:
        assert set(edit) == {"range", "newText"} and set(edit["range"]) == {"start", "end"}
        a, b = (offset(edit["range"][key]) for key in ("start", "end"))
        assert cursor <= a <= b and (not patches or cursor < a)
        # Strict decoding fails at an endpoint inside a surrogate pair.
        kept = utf16[cursor:a].decode("utf-16-le").encode()
        old = utf16[a:b].decode("utf-16-le").encode()
        new = edit["newText"].encode()
        assert old != new and not old.strip(b" \t\r\n") and not new.strip(b" \r\n")
        local += len(kept)
        patches.append((local, local + len(old), new))
        local += len(old)
        result.extend(kept)
        result.extend(new)
        cursor = b
    result.extend(utf16[cursor:].decode("utf-16-le").encode())
    return bytes(result), patches


def check(source, *flags, version=17, path=uri, ascii=False, again=False):
    message = request(source, path, version)
    reply = run(encode(message, ascii), flags)
    expected = subprocess.check_output([formatter, *flags], input=source, timeout=30)
    report = subprocess.run([formatter, "--edits", *flags], input=source, capture_output=True, timeout=30)
    assert report.returncode == int(expected != source) and not report.stderr
    gaps = json.loads(report.stdout)["edits"]
    edits = reply["edit"]["edits"]
    assert reply == dict(schema=schema, ok=True, sha256=message["snapshot"]["sha256"],
                         inputBytes=len(source), outputBytes=len(expected), changed=bool(edits),
                         positionEncoding="utf-16",
                         edit=dict(textDocument=dict(uri=path, version=version), edits=edits))
    actual, patches = apply(source, edits)
    assert patches == [minimal(source, gap) for gap in gaps]
    assert actual == expected and bool(edits) == (source != actual)
    assert tokens(source) == tokens(actual)
    if again:
        clean = run(encode(request(actual)), flags)
        assert clean["changed"] is False and clean["edit"]["edits"] == []
    return actual, edits


def examples():
    for source in (
        b"a+b", b"a ..= = x", b"a  -  > b", b"x ..=== b",
        b"", b"\r\n \t", b"x\n", b"x\r\n", b"x\r", b"\t\r\nx  +   y \r\n",
        b"// keep trailing \t \r\r\n  x\ry\r  //no LF\r",
        b"fn a(){\r\n\t   f( x, // comment  \r\n y )  ; \r\n  }\r\n",
        'fn view()->bytes{"é中💡𝄞e\u0301"+ "👩\u200d🔬"}// π🙂  \t\r\n'.encode(),
        '"A\\n//\\\"🌱"+  "é"\r+ "中"// 🍵\r\n  "🎈"'.encode(),
        'record Pair<T>(x:T,y:T);fn f(p:Pair<u8>)->Pair<u8>{Pair(x:2,. //🌻\r\n. p)}'.encode(),
        b"fn invoke(f:fn(u64,u64)->u64,n:u8[1..=127])->u64{f(n,n)}",
        ('fn flip(a: [u64 // 🌱 ; ]  \r\n; WIDTH])->[u64;// π\nWIDTH]{[a[WIDTH-1],a[0],]}'
         'fn f()->u64{let a:[u64;\n\n2]=[1,2];[flip(a) // index 🧮\r\n[0],'
         '[3,4] [1],] // select\n[ WIDTH -// last\r\n1 ]}').encode(),
        ('write("🌱");let r:result<[u64;// width π\r\nN],u64>=// update\n'
         'match array_set(a,i,wrap_add(a[0],1)){ok(b){ok(b)}err(i){err(i)}};'
         'let b=try(r);show("🍵",array_set(b,0,b[1]))').encode(),
        ('enum Key < T > {Value(T), End}on_exit done(x);let y=Key < u64 > :: Value(3);'
         'print(f"  🧭 {{ {if x{write(f"  {n} "); "🍵"}else{"}"}} // {1 + // 🌻\r\n 2}   ");'
         'format(1,4,f" {try (x)}  {{  }}");print(f"")').encode(),
        b"match e{E.V(n)if n<p.y{some(n)}E// fallback\n.V(n){none}}",
    ):
        check(source, version=-(1 << 31), again=True)
        check(source, "--width", "40", "--crlf", version=(1 << 31)-1, ascii=True, again=True)
    check(b"a+b", "--crlf", "--width", "240", version=0, path="x" * 4096)
    for name in ("arrays", "array-set", "native"):
        arrays = Path("tools/ofmt/tests", name + ".oil").read_bytes()
        compact = subprocess.check_output([formatter, "--compact"], input=arrays, timeout=10)
        restored, edits = check(compact, again=True)
        assert restored == arrays and edits
        _, edits = check(compact, "--width", "40", "--crlf", ascii=True, again=True)
        assert edits
    # Escapes in identity fields and keys must compare by decoded value.
    raw = encode(request(b"x", version=0)).replace(b'"uri"', b'"ur\\u0069"', 1)
    raw = raw.replace("🌱".encode(), b"\\ud83c\\udf31", 1).replace(b'"version":0', b'"version":-0', 1)
    assert run(raw)["edit"]["textDocument"] == dict(uri=uri, version=0)

    rng = random.Random(273)
    gaps = [" ", "  ", "", "\t", "\r", "\r\n", "\n", "  \r\n ", "\r\r\n", "\n\n", "\n\t  "]
    samples = ['"🙂"', "+", '"ℝ🌻"', ";", "x", "=", "1", ";"] * 500
    shuffled = "".join(rng.choice(gaps) + token for token in samples).encode()
    check(shuffled, again=True)
    check(shuffled, "--crlf", again=True)
    print("Verified minimal LSP edits, UTF-16 boundaries, CRLF, trivia and empty second passes")


def refused(data, code, *flags):
    reply = run(data if isinstance(data, bytes) else encode(data), flags, status=2)
    assert reply["code"] == code and "edit" not in reply and "edits" not in reply, reply
    return reply


def utf16_point(prefix):
    lines = re.split(r"\r\n?|\n", prefix)
    return len(lines) - 1, len(lines[-1].encode("utf-16-le")) // 2


def move_point(point, edits):
    """Translate a token interior through the original LSP ranges, last edit first."""
    for edit in reversed(edits):
        start, end = [(p["line"], p["character"]) for p in
                      (edit["range"]["start"], edit["range"]["end"])]
        if point < start:
            continue
        assert point >= end
        lines, chars = utf16_point(edit["newText"])
        line, col = point
        if line == end[0]:
            col += chars - end[1] + (0 if lines else start[1])
        point = line + lines + start[0] - end[0], col
    return point


def diagnostics():
    work = Path(native).parent / "diagnostics"
    work.mkdir()
    compilers = [[*cmd[:-1], cmd[-1] + "-oil"] for cmd in commands]
    mappers = [[*cmd[:-1], cmd[-1] + "-ounmap"] for cmd in commands]
    original, rewritten, compact = (work / (name + ".oil") for name in ("original", "rewritten", "compact"))
    table, report = work / "map.json", work / "report.json"
    strict = ("--must-use", "--strict-borrows")

    for name in ("lookup", "contexts", "order"):
        source = Path("tests/result-options", name + ".oil").read_bytes()
        small = subprocess.check_output([formatter, "--compact"], input=source, timeout=10)
        after, edits = check(small, "--width", "40", "--crlf", again=True)
        assert edits
        rewritten.write_bytes(after)
        assert compare(compilers, flags=("check", *strict, rewritten)) == b""

    def diagnose(path, data, detail):
        path.write_bytes(data)
        flags = ("check", "--json", "--detail" if detail else "--all", *strict, path)
        raw = compare(compilers, flags=flags, status=2)
        issue, = json.loads(raw)["diagnostics"]
        rows = [issue]
        if detail:
            assert (issue["code"], issue["callee"], issue["argumentIndex"], issue["parameter"],
                    issue["expectedType"], issue["actualType"]) == (
                "call.type", "take", 1, "item", "result<option<bool>,u64>", "result<option<u64>,u64>")
            rows.append(issue["declaration"])
        else:
            assert issue["code"] == "check"
        offsets = []
        for row in rows:
            at = row["byte"]
            assert (row["file"], row["combinedByte"], row["line"], row["column"]) == (
                str(path), at, data.count(b"\n", 0, at) + 1, at - data.rfind(b"\n", 0, at))
            offsets.append(at)
            if detail:
                # The exclusive end can sit in a deleted gap. Use the last
                # included byte of each nonempty argument and parameter.
                assert row["endByte"] > at
                offsets.append(row["endByte"] - 1)
        return raw, issue["message"], offsets

    def case(source, message, expected, detail=False):
        after, edits = check(source, "--width", "40", "--crlf", ascii=True, again=True)
        small = subprocess.check_output([formatter, "--compact"], input=source, timeout=10)
        raw, error, offsets = diagnose(compact, small, detail)
        assert error == message, raw
        report.write_bytes(raw)
        points = []
        for path, data in ((original, source), (rewritten, after)):
            _, error, direct = diagnose(path, data, detail)
            assert error == message
            table.write_bytes(subprocess.check_output([formatter, "--compact", "--json"], input=data, timeout=10))
            args = [path, compact, table]
            if detail:
                args.extend(map(str, offsets))
            else:
                args = ["--all", report, *args]
            flags = ["--expect-input", hashlib.sha256(data).hexdigest(), *args]
            rows = json.loads(compare(mappers, flags=flags))["results"]
            assert [row["byte"] for row in rows] == direct, rows
            if path == original:
                assert direct == expected, direct
            points.append([utf16_point(data[:byte].decode()) for byte in direct])
        assert [move_point(p, edits) for p in points[0]] == points[1], points

    source = 'fn main()->unit needs{stdout}{print(f"🧭  // {{ { //🧵\r\n true  } tail")}'.encode()
    case(source, "expected bytes or u64 or i64", [source.index(b"true")])
    source = b"enum R<T>{V(T),M}fn main()->unit{let x=R<u64>: // separated\n:M;}"
    case(source, "expected ::", [source.rindex(b":")])

    # Two '=' characters following '>' can start different compiler tokens.
    head = 'fn main()->unit{let label="🌱π";let x:result<option<bytes>,u64'.encode()
    for suffix, message in [(b">= @=ok(none)", "expected expression"),
                            (b"> // bind\r\n @==ok(none)", "="),
                            (b">=ok(@some(false))", "result payload type mismatch"),
                            (b"> =@try lookup(0)", "try binding cannot have a type annotation")]:
        left, right = (head + suffix + b";}").split(b"@")
        case(left + right, message, [len(left)])
    source = b"fn f(x:result<option<bytes>=,u64>)->unit{}fn main()->unit{}"
    case(source, ">", [source.index(b">=")])
    source = b"fn main()->unit{let t:result<option<option<u64>>,u64>=ok(none);}"
    case(source, "invalid option payload type", [source.index(b"option<u64>")])
    head = ('fn take(a:result<option<bytes>,u64>, // parameter 🌻\r\nitem:result<option<bool>,u64>)->unit{'
            'let _discard_a=a;let _discard_b=item;}fn source(i:u64,b:bool)->result<option<u64>,u64>{'
            'if b{ok(some(i))}else{ok(none)}}fn main()->unit{take(ok(some("🌱")),').encode()
    bad = 'source( // call 🌟\r\nwrap_add(20,22),1>=0)'.encode()
    param = head.index(b"item:")
    case(head + bad + b" // end\n)}", "argument type mismatch",
         [len(head), len(head + bad) - 1, param, param + 3], detail=True)
    print("Matched compiler and ounmap bytes with UTF-16 ranges across annotation and call edits")


def errors():
    message = request('x\r\n// 🌱 '.encode())
    body = encode(message)
    for data in (b"", b"{", body + body, b"\xef\xbb\xbf" + body, b"[[[[]]]]", b"[0," * 40 + b"0" + b"]" * 40,
                 b"[" + b"0," * 32 + b"0]", b'{"version":01}'):
        refused(data, "invalid_json")
    for bad in (b"\xff", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xc0\x80", b"\x00",
                b"\\ud800", b"\\udc00", b"\\udfff\\ud800", b"\\uFFFF\\u", b"\\x"):
        refused(body.replace("🌱".encode(), bad), "invalid_json")
    for data in ([], None, {}, {"textDocument": message["textDocument"]}, dict(message, extra=True),
                 dict(message, snapshot=None), dict(message, textDocument="not an object"),
                 body.replace(b'"text":', b'"t\\u0065xt":"x","text":'),
                 body.replace(b'"snapshot":', b'"snap\\u0073hot":{},"snapshot":'),
                 body.replace(b'"text":', b'"ver\\u0073ion":')):
        refused(data, "invalid_request")
    for key in message:
        for field in message[key]:
            data = request(b"abc")
            del data[key][field]
            refused(data, "invalid_request")
        for field, code, values in (
            ("uri", "invalid_uri", [None, True, "", "\0", "x" * 4097, "中" * 1366]),
            ("version", "invalid_version", [None, True, "1", 0.5, -1.0, 1 << 31, -(1 << 31)-1, 10**80]),
            ("uri", "stale_snapshot", [uri + "x", uri.replace("α", "β")]),
            ("version", "stale_snapshot", [16, 18]),
        ):
            for value in values:
                data = request(b"abc")
                data[key][field] = value
                refused(data, code)
    refused(body.replace(b'"version":17', b'"version":17e0'), "invalid_version")
    for digest in (None, 17, "a" * 63, "f" * 65, "Z" * 64, "A" * 64, "0" * 63 + "\0"):
        refused(dict(message, snapshot=dict(message["snapshot"], sha256=digest)), "invalid_snapshot")
    for stale in ("x\n// 🌱 ", "y\r\n// 🌱 ", "x\r\n// 🌱", "x\r\n// 🌲 ", "x("):
        refused(dict(message, textDocument=dict(message["textDocument"], text=stale)), "stale_snapshot")
    for text in (None, True, [], 4):
        refused(dict(message, textDocument=dict(message["textDocument"], text=text)), "invalid_text")
    for source, code in ((b'"bad\\x"', "lex"), (b'"unterminated', "lex"), (b"//\0", "lex"),
                         (b"@", "lex"), (b"(}", "groups"), (b"fn foo(){", "groups"),
                         (b"f(a,b);" * 6000 + b"(", "groups")):
        problem = refused(request(source), code)
        assert 0 <= problem["byte"] <= len(source)
    source = 'write(f"🌱 {{ {n}  }")'.encode()
    assert refused(request(source), "lex")["byte"] == source.rindex(b"}")
    source = "let a:[u64;2]=[[1,2] // 🌱 ]\r\n[0),3];".encode()
    assert refused(request(source), "groups")["byte"] == source.index(b")")
    source = 'write("🌱");let r:result<[u64;2],u64>=array_set([1,2],0,wrap_add(4,2]);'.encode()
    assert refused(request(source), "groups")["byte"] == source.rindex(b"]")
    prefix = 'write("🌱");\r\nlet r:result<option<// π\n'.encode()
    for suffix, code in [(b"bytes@],u64>=ok(none);", "groups"),
                         (b"bytes>,u64>=ok(some(lookup(1@]));", "groups"),
                         (b'bytes>,u64> =ok(some(@"unfinished', "lex")]:
        left, right = (prefix + suffix).split(b"@")
        source = left + right
        problem = refused(request(source), code)
        assert problem["byte"] == len(left)
        for mode in ("--edits", "--compact"):
            raw = compare([[formatter]], source, (mode, "--json"), status=2)
            row = json.loads(raw)
            assert (row["code"], row["byte"], row["message"]) == (code, len(left), problem["message"])
            assert "edits" not in row and "tokens" not in row
    usage = b"Usage: oformat [--width N] [--crlf] < request.json\n"
    for cmd in commands:
        for flags in (["--check"], ["file"], ["--width"], ["--width", "039"], ["--width", "241"],
                      ["--width", "4x"], ["--width", "80"] * 2, ["--crlf", "--crlf"]):
            p = subprocess.run([*cmd, *flags], input=body, capture_output=True, timeout=10)
            assert (p.returncode, p.stdout, p.stderr) == (2, b"", usage), p
        # A failed usage write must leave the JSON channel empty.
        with open(os.devnull, "rb") as readonly:
            p = subprocess.run([*cmd, "--width", "241"], input=body, stdout=subprocess.PIPE,
                               stderr=readonly, timeout=5)
            assert (p.returncode, p.stdout) == (2, b""), p
    print("Rejected stale snapshots, malformed JSON, invalid source and unsupported flags even with unwritable stderr")


def bounds():
    raw = encode(request(b"x"))
    exact = raw.ljust(2 * limit, b" ")
    assert run(exact) == run(raw)
    refused(exact + b" ", "request_limit")
    check(b"//" + b"x" * (limit - 3) + b"\n")
    check(b"x" * (limit - 1))  # seven-digit UTF-16 column
    refused(request(b"x" * (limit + 1)), "source_limit")
    assert refused(request(b"x" * (limit - 1)), "output", "--crlf")["limit"] == limit
    refused(request(b"{" * 800 + b"}" * 800), "output")
    check(b"(" * 2048 + b"x" + b")" * 2048)
    refused(request(b"(" * 2049 + b")" * 2049), "groups")
    check(b"!" * (1 << 20))
    refused(request(b"!" * ((1 << 20) + 1)), "lex")
    print("Verified request, source, output, token and nesting limits")


def corpus():
    paths = sorted(Path(".").rglob("*.oil"))
    assert Path("oil.oil") in paths
    count = 0
    for path in paths:
        try:
            _, edits = check(path.read_bytes(), path=path.resolve().as_uri())
            count += len(edits)
        except Exception as exc:
            raise AssertionError(path) from exc
    print(f"Reconstructed ofmt bytes and checked {count} edits across {len(paths)} bootstrap sources")


if __name__ == "__main__":
    examples()
    diagnostics()
    errors()
    bounds()
    corpus()
