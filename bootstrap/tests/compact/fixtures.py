"""Compiler fixtures for the compact formatter. No program images are run."""

APP = "main.oil"
OFMT = [f"tools/ofmt/{name}.oil" for name in ("io", "lex", "groups", "layout", "main")]
IMPORTS = "tests/generic-records/pass/imports"
PROTOCOL = "tests/const/protocol"


def bundle(root, *paths):
    return {path: (root / path).read_bytes() for path in paths}


def accepted(root):
    # Paths for import cases after the first argument describe the resolved files.
    for name, paths in [
        ("compiler", ["oil.oil"]),
        ("formatter", OFMT),
        ("interleave", ["tests/option/pass/interleave.oil"]),
        ("generic", ["tests/generics/pass/mixed.oil"]),
        ("callbacks", ["tests/portable/callbacks.oil"]),
        ("signed", ["tests/portable/signed.oil"]),
        ("signed-guards", ["tests/portable/signed-guards.oil"]),
        ("imports", [f"{IMPORTS}/{f}.oil" for f in ("main", "boxes")]),
        ("protocol", [f"{PROTOCOL}/{f}.oil" for f in ("main", "frame", "checksum", "units")]),
        ("telemetry", ["examples/telemetry/main.oil", "examples/telemetry/events.oil"]),
        ("refund", [f"lib/{f}.oil" for f in (
            "checked/checked", "int/core", "decimal/decimal", "decimal/sum",
            "decimal-signed/signed", "int/decimal", "decimal/text", "decimal-signed/examples/refund")]),
    ]:
        args = paths[:1] if name in ("imports", "protocol", "telemetry") else paths
        yield name, bundle(root, *paths), args

    for name, data in [
        ("minus", b"fn f(n: i64[-4..=-1]) -> i64 { n / // keep division\r\n -2 - -1 }\n"
                  b"fn main() -> unit { let n = f(-2); } // tail"),
        ("minimum", b"fn main()->unit{let a: i64 = -9223372036854775808; let z = a - -1;}"),
        ("bytes", b'// bytes \xff\r\nfn main()->unit{let s: bytes = "x\\\" // hi \xff\xfe \\\\ \\t";}'),
        ("angles", b"fn main()->unit{let a: option<u64> // keep boundary\n = none; "
                   b"let b: option<u64>=none;}"),
    ]:
        yield name, {APP: data}, [APP]


def rejected(root):
    for name, path, kind, message in [
        ("strict", "composed/alias", "check", "cannot write to slice while borrowed"),
        ("option", "option/fail/call", "check", "option argument mismatch"),
        ("generic", "generics/fail/conflict", "check", "type argument mismatch"),
        ("record", "generic-records/fail/argument", "check", "record argument mismatch"),
        ("update", "updates/fail/range", "range", "field outside declared range"),
        ("field", "field-guards/fail/update", "range", "possible division by zero"),
    ]:
        path = f"tests/{path}.oil"
        yield name, bundle(root, path), path, kind, message
    for name, source, kind, message in [
        ("closure", b"fn apply(f:fn(u64)->u64)->u64{f(1)}\n"
                    b"fn main()->unit{let n = 1; let x = apply(|x| x+n);}",
                    "check", "expected callback name"),
        ("negative", b"// signed\r\nfn main()->unit{let x = -9223372036854775809;}",
                     "range", "i64 literal out of range"),
        ("bound", b"// constrained value\nfn main()->unit{let y: i64[-7..=-1] = -8;}",
                  "range", "binding outside declared range"),
        ("divisor", b'fn main()->unit{let s="\\\" // \xc3\xa9";let n = 8 / // divisor\r\n 0;}',
                    "range", "possible division by zero"),
    ]:
        yield name, {APP: source}, APP, kind, message
    main, boxes = (f"{IMPORTS}/{f}.oil" for f in ("main", "boxes"))
    files = bundle(root, main, boxes)
    files[boxes] = files[boxes].replace(b"x.item", b"x.missing")
    yield "import", files, main, "check", "unknown field"
    # A repeated spelling cannot be resolved correctly with a substring search.
    files = {main: b"// shifted root\r\n" + files[main],
             boxes: b"// \xff\r\n" + files[boxes].replace(b"fn unpack", b"fn missing()->unit{}\nfn unpack")}
    yield "repeated-import", files, main, "check", "unknown field"


def fragments():
    yield b""
    yield b" \r\n\t// \xff\r\n// eof"
    yield b'"//literal"//comment\n"\\\" // > = / \\\\"'
    yield b"aa // separated words\n bb _0 0 1 a2 3x"
    yield b"foo( . // update\n . orig ) . // projection\n x"
    yield b"f(x / // comment\n / y) / /"
    yield b"x: i64[-9..=-1] = -4 - -1"
    yield b"x: option<result<u64, bool>> // split\n = none"
    yield b"a > = b >= c - > d ! = e = = f < = g & & h | | i"
    yield b"0..==1 0..= =1"
    # All ordinary punctuation pairs, both directly and across deleted comments.
    terms = b"! = < > & | / - -> != == <= >= || && 1 foo _".split()
    for gap in (b" ", b" // splice\r\n"):
        yield b";".join(left + gap + right for left in terms for right in terms)


INVALID = [
    (b"// \xff\r\n\0", "lex", "ofmt NUL at byte", 6),
    (b'  "unclosed\\', "lex", "ofmt unterminated string at byte", 2),
    (b'// hi\r\n"\\z"', "lex", "ofmt unsupported escape at byte", 9),
    (b'"bad\n"', "lex", "ofmt invalid string byte at byte", 4),
    (b"f(]", "groups", "ofmt mismatched closer at byte", 2),
    (b"u64[0..=255", "groups", "ofmt unclosed delimiter at byte", 3),
    (b"x:result<u64,bool", "groups", "ofmt unclosed delimiter at byte", 8),
]
