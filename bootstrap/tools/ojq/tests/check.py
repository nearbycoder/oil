"""Exercise freestanding Oil binaries on byte streams, including embedded NUL."""
import json
import os
import random
import select
import subprocess
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
ARCH = sys.argv[2]
RUNNER = sys.argv[3:]
ENV = dict(os.environ, LC_ALL="C", NO_COLOR="1")


def execute(program, data, *args, error=None):
    run = subprocess.run(
        [*RUNNER, OUT / f"{program}-{ARCH}", *args], input=data,
        capture_output=True, timeout=30, env=ENV,
    )
    status = 2 if error else 0
    if error and program == "ojq" and not error.startswith("J6"):
        status = 3 if error.startswith("J4") and not error.startswith("J408") else 5
    assert run.returncode == status, (args, data[:80], run)
    expected = b"" if not error else (error + "\n").encode()
    assert run.stderr == expected, (args, data[:80], expected, run.stderr)
    return run.stdout


def scan(tokens):
    data = b"\n".join(tokens)
    expected = bytearray()
    for token in tokens:
        # Strings are decoded using a separate parser as the oracle.
        decoded = json.loads(token).encode() if token.startswith(b'"') else token
        expected.extend(str(len(decoded)).encode() + b":" + decoded + b"\n")
    assert execute("scan", data) == expected


def test_strings():
    rng = random.Random(2718)
    values = [
        "", "\x00", "A\x00B", "quote \" backslash \\ slash /",
        "\b\f\n\r\t", "abcd" * 1800, "声𝄞🇯🇵", "🥥" * 1025,
    ]
    scalars = [0, 1, 31, 32, 127, 128, 2047, 2048, 55295, 57344, 65535, 65536, 1114111]
    scalars.extend(rng.randrange(1114112) for _ in range(1000))
    values.extend(chr(n) for n in scalars if not 55296 <= n <= 57343)
    tokens = [json.dumps(s, ensure_ascii=a).encode() for s in values for a in (False, True)]
    tokens += [br'"\/"', br'"\uD800\uDC00"', br'"\uDBFF\uDFFF"', br'"\u00aA"']
    scan(tokens)
    failures = [
        (b'"" "bad', "J101 unterminated string at byte 7"),
        (br'"\u12Z4"', "J102 expected four hex digits at byte 5"),
        (br'"\ud800"', "J103 expected low surrogate at byte 7"),
        (br'"\ud800\u1234"', "J103 expected low surrogate at byte 9"),
        (br'"\udc00"', "J104 unexpected low surrogate at byte 3"),
        (br'"\x00"', "J106 invalid escape at byte 2"),
        (b'"\x00"', "J107 control character at byte 1"),
        (b'"\n"', "J107 control character at byte 1"),
    ]
    for invalid, offset in [
        (b"\x80", 1), (b"\xc0\x80", 1), (b"\xe0\x9f\x80", 2),
        (b"\xed\xa0\x80", 2), (b"\xf0\x80\x80\x80", 2),
        (b"\xf4\x90\x80\x80", 2), (b"\xf5", 1), (b"\xf1\xa0\xa1", 4),
    ]:
        failures.append((b'"' + invalid + b'"', f"J105 invalid UTF-8 at byte {offset}"))
    for data, error in failures:
        execute("scan", data, error=error)
    print(f"{ARCH}: {len(tokens)} string tokens and {len(failures)} rejection checks passed")


def test_numbers():
    tokens = [
        sign + integer + fraction + exponent
        for sign in (b"", b"-")
        for integer in (b"0", b"7", b"100", b"18446744073709551616")
        for fraction in (b"", b".0", b".1234567890")
        for exponent in (b"", b"e0", b"e+01", b"E-33", b"E9223372036854775808",
                         b"e-18446744073709551617")
    ]
    tokens.append(b"-0.7e+" + b"9" * 8192)
    scan(tokens)
    failures = [
        (b"-", "J203 expected digit at byte 1"),
        (b"+1", "J203 expected digit at byte 0"),
        (b".1", "J203 expected digit at byte 0"),
        (b"1.", "J203 expected digit at byte 2"),
        (b"1.e0", "J203 expected digit at byte 2"),
        (b"1e", "J203 expected digit at byte 2"),
        (b"1e-", "J203 expected digit at byte 3"),
        (b"1e+0.1", "J201 invalid token suffix at byte 4"),
        (b"1-1", "J201 invalid token suffix at byte 1"),
        (b"01", "J204 leading zero at byte 1"),
        (b"-00", "J204 leading zero at byte 2"),
    ]
    for data, error in failures:
        assert execute("scan", data, error=error) == b""
    for lead in range(4082, 4097):
        data = b" " * lead + br'"\ud800\udc00" -2.34e+567'
        assert execute("scan", data) == b"4:" + chr(65536).encode() + b"\n10:-2.34e+567\n"
    for lead in range(4086, 4097):
        assert execute("scan", b" " * lead + b"-2.34e+567") == b"10:-2.34e+567\n"
    bad = b" " * 4093 + b"1e+X"
    execute("scan", bad, error="J203 expected digit at byte 4096")
    print(f"{ARCH}: {len(tokens)} number tokens, {len(failures)} rejection and 27 boundary checks passed")


def test_page_tokens():
    # Keep the same mixed scalar stream both within and across input pages.
    # Include escaped and UTF-8 suffixes after long plain string prefixes.
    row = (b'["' + b"x" * 500 + br'\u0000","' + b"x" * 500 +
           '🌱",1e+2,-0.00,2.30e-7,9007199254740993,true,null,""]'.encode())
    stream = (row + b"\n") * 72
    source = OUT / "page-tokens.jsonl"
    source.write_bytes(b" " * (65536 - 499) + stream)
    compare(b"", "-c", ".", str(source))
    compare(stream, "-c", ".[2] > .[3]")
    # Invalid suffixes and incomplete fractions must preserve previous
    # output and point to the first invalid byte even at a page split.
    for token, error, offset in (
        (b"01", "J204 leading zero", 1), (b"12.", "J203 expected digit", 3),
        (b"-1.5E+", "J203 expected digit", 6), (b"1.0e2x", "J201 invalid token suffix", 5),
        (b'"plain\\z"', "J106 invalid escape", 7),
    ):
        for start in (32, 65536 - offset, 65535):
            source.write_bytes(b"7" + b" " * (start - 1) + token)
            message = f"{error} at byte {start + offset}"
            assert execute("ojq", b"", "-c", ".", str(source), error=message) == b"7\n"
    print(f"{ARCH}: page-local tokens, split reads and exact suffix diagnostics passed")


def test_reader():
    topics = [
        (b"null", 0, 0), (b"false", 1, 0), (b"true", 2, 0), (b"-2.4e+3", 3, 0),
        (b'""', 4, 0), (b"[]", 5, 0), (b"{}", 6, 0),
        (b'[false,null,{"inner":[1, 2, "3"]}]', 5, 3),
        (br'{"name":2,"n\u0061me":{"name":7},"other":4}', 6, 2),
        (br'{"a":[],"a":{"b":[]},"a":{},"a":null}', 6, 1),
        (b"[" * 256 + b"1" + b"]" * 256, 5, 1),
        (b'{"a":' * 256 + b"1" + b"}" * 256, 6, 1),
    ]
    data = b" \n\t ".join(value for value, *_ in topics) + b" \r\n"
    expected = "".join(f"{tag} {count}\n" for _, tag, count in topics).encode()
    assert execute("read", data) == expected
    # Generation changes must hide stale buckets after each reused arena.
    many = b'{"same":42,"same":null,"ok":true}\n' * 20000
    assert execute("read", many) == b"6 2\n" * 20000
    assert not execute("read", b" \r\n\t")
    largest = 4194304 - 49152 - 3
    assert execute("read", b'"' + b"x" * largest + b'"') == b"4 0\n"
    failures = [
        (b'"' + b"x" * (largest + 1) + b'"', f"J001 document exceeds workspace at byte {largest + 3}"),
        (b"[" * 257 + b"]" * 257, "J301 nesting limit at byte 256"),
        (b'{"x":' * 257, "J301 nesting limit at byte 1280"),
        (b"[,]", "J302 expected JSON value at byte 1"),
        (b"[1,]", "J302 expected JSON value at byte 3"),
        (b"[1", "J304 expected comma or closing delimiter at byte 2"),
        (b"[1 2]", "J304 expected comma or closing delimiter at byte 3"),
        (b"{", "J100 expected string at byte 1"),
        (b'{"a":1,}', "J100 expected string at byte 7"),
        (b'{"a":}', "J302 expected JSON value at byte 5"),
        (b'{"a" 1}', "J303 expected colon at byte 5"),
        (b'{"a":2 "b":3}', "J304 expected comma or closing delimiter at byte 7"),
        (b'nul', "J202 invalid literal at byte 3"),
        (b'truefalse', "J201 invalid token suffix at byte 4"),
        (b'\x00', "J302 expected JSON value at byte 0"),
    ]
    for data, error in failures:
        assert not execute("read", data, error=error)
    print(f"{ARCH}: iterative containers, arena reuse, exact capacity and {len(failures)} invalid cases passed")


def native(data, *args):
    return subprocess.run(
        ["jq", *args], input=data, env=ENV, capture_output=True, timeout=30
    )


def roundtrip(data):
    expected = native(data, "-c", ".")
    assert expected.returncode == 0, expected.stderr
    actual = execute("output", data)
    assert actual == expected.stdout, (data[:120], actual[:120], expected.stdout[:120])


def numeric_documents():
    rng = random.Random(6841)
    for _ in range(3000):
        yield (
            rng.choice(["", "-"])
            + str(rng.choice([0, rng.randrange(10**35)]))
            + rng.choice(["", "." + str(rng.randrange(10**24))])
            + rng.choice(["", "E" + str(rng.randrange(-90, 90))])
        ).encode()


def documents():
    rng = random.Random(988)
    options = ["", "a", "a.b", "å", "한글", "\x00", "x\x00y", "💧", "⛅", "\n\t", '"', "\\"]

    def value(depth):
        t = rng.randrange(9 if depth else 7)
        if t == 0:
            return None
        if t <= 2:
            return t == 2
        if t == 3:
            return rng.randrange(10**20)
        if t == 4:
            return rng.random() * 10**rng.randrange(-15, 25)
        if t <= 6:
            return rng.choice(options)
        if t == 7:
            return [value(depth - 1) for _ in range(rng.randrange(7))]
        return {rng.choice(options): value(depth - 1) for _ in range(rng.randrange(6))}

    for _ in range(1500):
        yield json.dumps(value(10), ensure_ascii=bool(rng.randrange(2))).encode()


def test_output():
    roundtrip(b"\n".join(numeric_documents()))
    roundtrip(b"\n".join(documents()))
    values = [
        b'{"first":1,"nested":{"a":"bad"},"first":2,"nested":{"a":3}}',
        br'{"a":0,"\u0061":1,"\u0000":"\u0000","\u0000":{}}',
        b'{"arrays":[1,2,3],"empty":[],"ok":true,"other":null}',
        json.dumps("".join(chr(i) for i in range(128))).encode(),
        json.dumps("θ🌱\x00" * 2048).encode(),
        b'["1.200",0.0000000,-0,-0.0000001,0E-8,0.1200E+3,1.234e-7,1e-999999999]',
    ]
    roundtrip(b"\n".join(values))
    exact = b"1e" + b"9" * 8192
    assert execute("output", exact) == exact + b"\n"
    # Hundreds of object keys share hash buckets. Replacements keep the first
    # position and use the last value, even after an entire subtree is replaced.
    pairs = [f'"key-{i}":{i}' for i in range(4000)]
    pairs += [f'"key-{i}":{{"v":{i}}}' for i in reversed(range(0, 4000, 3))]
    roundtrip(("{" + ",".join(pairs) + "}").encode())
    print(f"{ARCH}: jq compact output matches 3000 numbers, 1500 documents and edge cases")


def compare(data, *args):
    ref = native(data, *args)
    assert not ref.stderr, (data[:100], args, ref.stderr)
    command = [*RUNNER, OUT / f"ojq-{ARCH}", *args]
    run = subprocess.run(command, input=data, capture_output=True, timeout=30, env=ENV)
    assert not run.stderr and run.returncode == ref.returncode, (args, run.returncode, ref.returncode, run.stderr)
    assert run.stdout == ref.stdout, (args, data[:80], run.stdout[:120], ref.stdout[:120])


def test_comparison():
    values = [
        None, False, True, -109.3, -2, -0.0, 0, 0.01, 0.0100, 1e-10,
        1, 1.0, 17, 42.2, 1e25, "", "α", "🫛", "x\x00y", [], [1],
        [1, 0], [None, {}], [1, "a"], [1, "a", []], {}, {"z": 1},
        {"b": [1], "a": False}, {"a": False, "b": [1]}, {"b": [1], "a": True},
        {"a": {"b": 0}, "🛢": "é"}, {"a": {"b": 1}, "🛢": "é"},
    ]
    pairs = [json.dumps([a, b], ensure_ascii=False).encode() for a in values for b in values]
    pairs += [b"[1.101000e-3, 0.001101]", b"[1.000000001, 1.0000000001]", b"[0.0e5, -0]"]
    # Keep literal spellings intact for decimal alignment, signed zeros
    # and values that would round to the same binary64 number.
    numbers = (
        b"0 -0 0.000 -0.00 -0e+1 1e-8 0.00000001 -0.00001 1 1.00 1e0 "
        b"1.2 1.200 1.20001 1.0200 12e-1 -1 -1.000 -1.0001 9 10 10.00 "
        b"1.2E1 9007199254740992 9007199254740993 -99999999999999999999999"
    ).split()
    pairs.extend(b"[" + a + b"," + b + b"]" for a in numbers for b in numbers)
    compare(b"[" + b",".join(numbers) + b"]", "-c", "[sort, unique, min, max, group_by(.)]")
    compare(b'["001","+.5","-.500","000.000","010.","1.00","000.0100","1e2","002"]',
            "-c", "map(tonumber) | sort")
    prefix = "/region/" * 64
    paths = ["", "a", "z", prefix, prefix + "\x00", prefix + "é", prefix + "ê", prefix + "😃"]
    compare(json.dumps(paths[::-1] + paths).encode(), "-c", "[sort, unique, min, max]")
    stream = b"\n".join(pairs)
    expected = native(stream, "-caS", "[(if .[0] < .[1] then -1 elif .[0] > .[1] then 1 else 0 end), (.[0] | tojson), .[1]]")
    got = execute("compare", stream).splitlines()
    for pair, left, right in zip(pairs, got, expected.stdout.splitlines(), strict=True):
        assert left == right, (pair, left, right)
    print(f"{ARCH}: {len(pairs)} structural comparisons, JSON captures and sorted ASCII outputs match jq")


def test_direct_access():
    rows = br'{"job":{"id":1,"user":"a\"b"},"ms":12,"tag":"x,y"}' + b'\n{"job":null}\n{}\nnull\n'
    for query in (
        '[.job.id, .job.user, .ms, .tag]', '[.job.id, .job.user, .ms, .tag] | @csv',
        '[.["ms"], .tag, .absent] | @tsv', '{ms: .ms, user: .job.user}',
        '[.job, .ms] | [.[1], .[0], .[2]]', '[.ms | [., input_line_number]]',
        'path(.job.user)', 'def project(f): [f, f]; project(.job.id)',
    ):
        compare(rows, "-c", query)
    for query in (
        '[.[1], .[0], .[10]]', '[.[(0,1)]]', '[.[-1], .[0]?]', 'path(.[1])',
        '.[0] as $k | [.[$k]]',
    ):
        compare(b'[0,1] [1,2,3]', "-c", query)
    bad = b'[0, null, [], {"x":2}, [3], "text"]'
    for query in ('map(.x?)', 'map(.[0]?)', 'map(try .x catch "error")',
                  'map(try .[0] catch "error")'):
        compare(bad, "-c", query)
    # An access needs an additional frame for its dot or literal index.
    for query in (".x", ".[0]"):
        assert execute("ojq", b"null", "-c", "(" * 1022 + query + ")" * 1022) == b"null\n"
        assert not execute("ojq", b"null", "-c", "(" * 1023 + query + ")" * 1023,
                           error="J701 expression depth exceeded at byte 4")
    print(f"{ARCH}: direct fields, array indices, dynamic streams and depth checks passed")


def test_optional_access():
    compare(b'[[],{}]', "-c", 'map(try [.a.b?] catch "error")')
    # A failed prefix escapes the optional selector. An incompatible final
    # step emits nothing, while a missing field or array position emits null.
    mixed = (b'[[],false,null,{},{"a":null},{"a":1},{"a":"abc"},{"a":[]},'
             b'{"a":[0,1]},{"a":{}},{"a":{"b":false}},{"a":{"b":{"c":2}}}]')
    for path in (
        '.a.b?', '.a."b"?', '.a["b"]?', r'.a."\("b")"?', '.a[0]?', '.a[-1]?',
        '.a[]?', '.a.[]?', '.a.[0]?', '.a[0:1]?', '.a[:1]?', '.a["bad":]?',
        '.a?.b', '.a?.b?', '.a.b?.c', '.a.b.c?', '.a[0].b?', '.a[].b?', '.a[]?.b?',
        '.a[("b",0)]?', '(.a).b?', '(.a.b)?', '[.a.b]?', '.a.b??', 'try .a.b',
    ):
        compare(mixed, "-c", f'map(try [{path}] catch "error")')

    # Errors raised while computing the base, key or bounds must reach the
    # enclosing catch. A question mark on a group still catches the whole term.
    for term in ('error("base").b?', '.[error("key")]?', '.[error("start"):]?',
                 '.[:error("end")]?', '(.[error("key")])?', 'error("term")?',
                 'error("base")[error("key")]?', 'error("base")[empty]?',
                 'error("base")[0:empty]?', 'error("base")[empty:error("end")]?'):
        compare(b'{}', "-c", f'try [{term}] catch .')
    for query in ('[(.a,.b)[(0,1)]?]', '[(.a,.b)[(0,1):(1,2)]?]', '[path(.a[:1]?)]'):
        compare(b'{"a":[1,2],"b":[3,4]} {"a":false,"b":"abc"}', "-c", query)
    for query in ('.?', '.a.b??', '.a.b? ?', '(.a.b)?'):
        compare(b'[] {} {"a":0} {"a":{"b":1}} []', "-ce", query)

    # Exercise static plans and the ordinary evaluator on the same inputs.
    # An optional step can shorten the array or empty a comparison stream.
    for query in (
        '[1, .a.b?, 2]', '[1, (.a.b?), 2]', '[.a?[0]?, .a?.b?]',
        '[.a.b? == 2]', '[2 == .a.b?]', '[.a.b? // "default"]', '[path(.a.b?)]',
    ):
        compare(mixed, "-c", f'map(try {query} catch "error")')

    for query in ('.a.b?', '(.a.b?)', '[.a.b?]', '.a.b? == 2'):
        for data in (b'{}', b'{"a":1}', b'{"a":{"b":2}}'):
            compare(data, "-ce", query)
        ref = native(b'[]', "-ce", query)
        assert ref.returncode == 5 and not ref.stdout and ref.stderr, (query, ref)
        message = ("J408 incompatible value for filter at byte 1" if query == '.a.b?'
                   else "ojq: error: invalid filter input")
        assert not execute("ojq", b'[]', "-ce", query, error=message)
    print(f"{ARCH}: optional selectors, prefix errors, grouped filters and path fallback passed")


def test_field_arrays():
    rows = (br'{"a":0,"\u0061":{"b":[9007199254740993,1.20]},"x.y":"z\u0000"}'
            + b'\n{"a":{"b":[false]}}\n{"a":null}\n{}\nnull\n')
    fields = '[.a.b[0], .["x.y"], .a.b[1], .a.b[0], .missing]'
    for query in (
        fields, fields + ' | @csv', fields + ' | .[] | [., input_line_number]',
        '[.a.b[1]]', '[., .a, "name", 0, .a.b]', '[[.a, .a.b], [.a.b[0], .a.b[1]]]',
        'def f: [.a.b[0], .a]; f, f', '.a |= [.b, .b]', '[.a, .a.b[]?, .a]',
        '[.a, (.a.b, .a), 2]', '[.a, empty, .a]', '[.a, .a.b[-1]]',
    ):
        compare(rows, "-c", query)

    # An incompatible final step must discard earlier elements before
    # re-entering the VM. A missing field, in contrast, produces null.
    mixed = b'[{"a":{"b":[1]}},{"a":2},{"a":{"b":false}},null,{},[],3]'
    for query in ('map(try [., 1, .a.b[0]] catch "caught")', 'map([., 1, .a.b[0]]?)',
                  'map(try [.a, .a.b, .] catch "caught")'):
        compare(mixed, "-c", query)
    # Just inside and outside the 512-token plan bound.
    for first in (".a", ".a.b"):
        compare(b'null', "-c", "[" + first + ",." * 254 + "]")
    query = "[.a,.b[1]]"
    assert execute("ojq", b"null", "-c", "(" * 1019 + query + ")" * 1019) == b"[null,null]\n"
    assert not execute("ojq", b"null", "-c", "(" * 1020 + query + ")" * 1020,
                       error="J701 expression depth exceeded at byte 4")
    full = b'{"k":"' + b'x' * 4145000 + b'"}'
    assert not execute("ojq", full, "-c", "[.a,.b]",
                       error=f"J001 document exceeds workspace at byte {len(full)}")
    print(f"{ARCH}: field arrays, stream fallback, failed paths and resource limits passed")


def test_comparison_operands():
    # Keep numeric tokens literal to exercise equality above binary64's
    # exact-integer range, signed zeros and decimal scale differences.
    pairs = (
        b'[0,-0.00] [1.000,1e0] [9007199254740992,9007199254740993] '
        b'["a","a\\u0000"] [null,false] [true,true] [[1,2],[1,2,3]] '
        b'[{"a":0,"b":2},{"b":2,"a":0}] [1] [] null'
    )
    for op in ("==", "!=", "<", ">", "<=", ">="):
        compare(pairs, "-ce", f".[0] {op} .[1]")
    records = [
        {"metrics": [{"value": x}, {"value": y}], "limit": y, "a.b": x}
        for x, y in ((0, 0), (7, 9), (9, 7), (False, True), (None, None))
    ] + [{"metrics": []}, {"limit": 1}, {}, None]
    data = json.dumps(records).encode()
    for query in (
        'map(.metrics[0].value >= .limit)', 'map(.["a.b"] == .metrics[0].value)',
        'map(select(.metrics[1].value == .limit))', '[.[] | select(.limit < 8) | .limit]',
        'map(if .limit != 7 then .limit else 0 end)', 'map("x" < .limit)',
        'map(.limit == (7, 9))', 'map((.limit, .["a.b"]) != .limit)',
        'map((.limit, 7) == (9, .limit))', 'map(.limit == .[.key // "limit"])',
        'map(.metrics[]?.value == .limit)', 'map(.metrics[-1].value == .limit)',
        'path(.[] | select(.limit == 7))', 'map(. == .)',
    ):
        compare(data, "-c", query)
    compare(b'{"v":3}\n{"v":4}\n', "-c", '.v == 3 | [., input_line_number]')
    # A failed lookup can mean an empty stream, a caught error or an
    # uncaught error. None may turn into a comparison with null.
    bad = b'[{"v":3},0,[],null,"text",{"v":0}]'
    compare(bad, "-c", 'map(try (.v == 3) catch "caught")')
    compare(bad, "-c", 'map(try (3 == .v) catch "caught")')
    compare(bad, "-c", 'map(.v? == 3)')
    compare(bad, "-c", 'map(try (.[0] < 5) catch "caught")')
    command = [*RUNNER, OUT / f"ojq-{ARCH}", "-ce", ".v == 3"]
    for data, status in ((b'{"v":3} 4', 5), (b'4 {"v":3}', 0), (b'4 {"v":0}', 1)):
        run = subprocess.run(command, input=data, capture_output=True, timeout=10, env=ENV)
        assert run.returncode == status, (data, run)
        assert run.stdout == (b"false\n" if status == 1 else b"true\n"), (data, run)
        assert run.stderr == b"ojq: error: invalid filter input\n", (data, run)
    # A 257th access falls back to the evaluator. At the depth limit,
    # count the comparison frame, the 256 fields and the root dot.
    query = ".a" * 256 + " == ."
    compare(b"null", "-c", ".a" + query)
    compare(b"null", "-c", "(" * 766 + query + ")" * 766)
    assert not execute("ojq", b"null", "-c", "(" * 767 + query + ")" * 767,
                       error="J701 expression depth exceeded at byte 4")
    # The document fits, but the normal comparison would run out of space.
    full = b'"' + b"x" * 4145050 + b'"'
    assert not execute("ojq", full, "-c", ". == .",
                       error=f"J001 document exceeds workspace at byte {len(full)}")
    print(f"{ARCH}: static comparison paths, key streams, precision and runtime errors passed")


def test_ordering():
    # Adjacent numbers can share all cached digits. Mix complete and
    # incomplete equal keys, and both sides of the decimal power cutoffs.
    numbers = (
        b"0 -0 0.00 -0.0000 1.23456789 1.2345678900 1.2345678901 1.2345678902 "
        b"123456789e-8 123456789000e-11 9007199254740992 9007199254740993 "
        b"1e-203 9e-202 1e-201 9e-200 9e198 1e199 9e199 1e200 2e220"
    ).split()
    numbers += [b"-" + n for n in numbers[4:]]
    rng = random.Random(36219)
    rows = []
    for size in (0, 1, 2, 3, 7, 8, 9, 31, 64, 127, 128, 129, 513):
        values = rng.choices(numbers, k=size)
        rows.append(b"[" + b",".join(values) + b"]")
    compare(b"\n".join(rows), "-c", "[sort, unique, group_by(.), (reverse | sort_by(.))]")

    # After a common run, a NUL can be indistinguishable from padding.
    common = "é/area/" * 8
    strings = [common + s for s in ("", "\0", "\0\0", "a", "a\0", "abcde1", "abcde0", "ë", "ê")]
    mixed = [*strings, False, None, -1, True, [], [1], [1, 0], {}, {"a": 1}, {"a": 0}]
    for items in (strings, mixed):
        compare(json.dumps(items[::-1] + items).encode(), "-c", "[sort, unique, group_by(.)]")
    compare(json.dumps(dict.fromkeys(strings)).encode(), "-c", "[keys, keys_unsorted]")
    compare(b"", "-nc", '[nan,1,-infinite,null,true,nan,0,false,infinite,"a",[],{}] | [sort, unique]')
    # The highest address bit must survive packing and unpacking.
    compare(b'["' + b'z' * (1 << 21) + b'",4,1,2]', "-c", "sort | map(type)")

    # Reverse allocation order and use payloads that expose unstable merges.
    # Exercise the first/last tie rules and empty or multi-value key streams.
    keys = [b"1", b"1.00", b"-0", b"0.0", b"null", b"[]", b'{"a":0,"b":1}', b'{"b":1,"a":0}']
    records = [b'{"k":' + rng.choice(keys) + b',"id":%d}' % i for i in range(257)]
    data = b"[]\n[null,{},null]\n[" + b",".join(records) + b"]"
    compare(data, "-c", "reverse | [sort_by(.k), unique_by(.k), group_by(.k), min_by(.k), max_by(.k)]")
    compare(data, "-c", "[sort_by(.k,.id), group_by(.k | select(. != null)), unique_by(empty)]")
    compare(b'[{},1,{"k":2},null,false]', "-c", '[sort_by(.k?), (try sort_by(.k) catch "caught")]')
    compare(b'[1,2,3]', "-c", 'def sort_by(f): map(f); sort_by(. + 1)')
    # Staged raw output and in-arena captures share a bulk copy path.
    spans = ["a" * n for n in (0, 1, 4094, 4095, 4096, 4097, 8193)]
    spans += ["end\x7f", "a" * 4095 + "\n", 'x"y', "💧"]
    compare(json.dumps(spans).encode(), "-c", "sort | ., tojson")
    compare(json.dumps(spans).encode(), "-r", "sort[]")
    print(f"{ARCH}: stable ordering, decimal and string collisions, key streams and output spans match jq")


def test_packed_ordering():
    # Keep decimal spellings intact so stable sort and first-wins unique
    # are visible for equal values, including negative zeros.
    values = (
        b"1 1.0 -0 0.00 0 -0.0 -1.2 -1.20 1.00 1.01 -0.02 0.5 9 10 "
        b"9999999 12345678 -123456789 999999999.99 -999999999.99 "
        b"1000000000 -1000000000 9007199254740993 -9007199254740992"
    ).split()
    rows = [b"[" + b",\r\n ".join(values) + b"]"]
    rng = random.Random(22249)
    for size in (1, 2, 7, 15, 16, 17, 128, 511):
        rows.append(b"[" + b",".join(rng.choices(values[:19], k=size)) + b"]")
    # Collisions on a long prefix must retain full precision. Exponents,
    # longer fractions, mixed arrays and escapes also exercise fallback.
    rows.extend([
        b"[9007199254740993,9007199254740992,-9007199254740992,-9007199254740993]",
        b'[1,1.0001,1e1,10.0,-0.00000001]', b'["x",null,1,[],{},false]',
        br'["a\u0000","a","a\n","a\\","\u00e9"]', b'["x\x7f","x"]', b'[]',
    ])
    common = "/api/" * 5
    # The same prefix can require a few shifts or a full stable merge.
    for words in (["x", "", "x ", "x!", "~", "x"] * 6,
                  [common + str(i // 2) for i in range(100)],
                  ["z"] + [f"abcde{i:03}" for i in reversed(range(100))],
                  ["", "a" * 253, "b" * 254]):
        rows.append(json.dumps(words).encode())
    stream = b"\n".join(rows)
    source = OUT / "packed-ordering.jsonl"
    # Named input reaches the 64 KiB page limit. The first result spans
    # both output batches and the second document crosses the page.
    source.write_bytes(b"[" + b"1,0," * 16380 + b"2]\n" + stream)
    command = [*RUNNER, OUT / f"ojq-{ARCH}"]
    for query in ("sort", "unique"):
        compare(stream, "-ce", query)
        compare(b"", "-ce", query, str(source))
        for bad in (b"[0,01]", b"[-,1]", b"[1.]", b"[2e+]", b"[2 3]", b"[2,]",
                    b'["a","b\x01"]', b'["a","\\uDD00"]', b'["a","\xff"]',
                    b"null [2,1]", b"[2,1] null"):
            data = b"[2,1,1.00]\n" + bad
            fast, slow = (
                subprocess.run([*command, *flags, "-ce", query], input=data, env=ENV,
                               capture_output=True, timeout=10)
                for flags in ([], ["--unbuffered"])
            )
            assert (fast.returncode, fast.stdout, fast.stderr) == (slow.returncode, slow.stdout, slow.stderr), bad
    print(f"{ARCH}: compact scalar ordering, stable ties, page splits and fallback diagnostics passed")


def test_cli():
    data = b"\n".join(documents())
    for options in (
        ["-rc", "."], ["-r", "."], ["-j", "."], ["-c", ".[]?"],
        ["-c", ".[]?[]?"], ["-c", ".[-1]?"], ["-c", '.["a.b"]?'],
        ["-c", r'.["x\u0000y"]?'], ["-c", ".a?"], ["-e", "-c", "."],
    ):
        compare(data, *options)
    records = b"\n".join([
        br'{"user":{"name":"reader"},"path":"/docs","x":false}',
        br'{"user":{"name":"\u00e4\uD83D\uDE03"},"p\u0061th":"esc\nape","x":null}',
        br'{"user":{"name":"a\u0000b"},"path":"\u0000","x":0}',
        br'{"user":{"name":"b"},"user":{"name":"c"}}',
        br'{"user":{"name":"d"},"user":{"other":"replacement"}}',
        br'{"user":null,"path":true,"x":[{"a":[2, [1, {}]]}]}',
        br'{}',
    ])
    for path in (".user.name", ".path", ".user", ".x", '.["user"]["name"]', '."path"', ".missing.inner"):
        compare(records, "-r", path)
    weird = {"": {"a.b": [{"x\x00y": [0, "end"]}]}, "🌱": "plant", "☺": "\n", 'x"y': 123}
    for path in (r'.[""]["a.b"][0]["x\u0000y"][-1]', r'.["\ud83c\udf31"]', '.["☺"]', r'.["x\"y"]'):
        compare(json.dumps(weird).encode(), "--raw-output", path)
    for path in (".[]", ".[0]", ".[1]", ".[-0]", ".[-1]", ".[-3]", ".[-4]", ".[999999999]"):
        compare(b'[0,1,"two"] []', "-r", path)
    compare(b'{"ok":false,"ok":true,"after":2,"first":0}', "-c", ".[]")
    compare(b'[{"x":[1,2]},{"x":[3]},{"x":[]},{"x":[4,5]}]', "-rc", ".[].x[]")
    compare(b'{"ok":[],"nested":{"data":[1,2]}}', "--compact-output", ".")
    compare(b'{"key":"\xc3\xa9"}', "--monochrome-output", "--", ".key")
    compare(b'[] [1] [null] [false]', "-re", ".[0]")
    compare(b'[]', "-e", ".[]")
    compare(b'', "-e", ".")
    compare(b'"a" "b" 42', "--join-output", ".")
    compare(b'"a" "b" 42', "--raw-output0", ".")
    compare(b'"a" "b" 42', "--raw-output0", "-j", ".")
    compare(b'"foo" "bar" null', "-c")
    compare(b"[" * 256 + b"1" + b"]" * 256, "-c", "." + "[0]" * 256)
    for length in (4095, 4096, 4097, 16385):
        compare(b'"' + b"a" * length + b'"', "-r", ".")
    for path in ("nested file.json", "second.json"):
        (OUT / path).write_bytes(records)
    compare(records, "-r", ".user.name", "-", str(OUT / "nested file.json"), str(OUT / "second.json"))
    print(f"{ARCH}: raw/compact projections, keys, iteration, files and exit statuses match jq")


def test_expressions():
    rng = random.Random(7931)
    rows = [
        {
            "id": i, "name": rng.choice(["Ada", "佐藤", "B", "🛢", "Oil", "🌿"]),
            "group": rng.randrange(8), "points": rng.randrange(-50, 51),
            "ok": rng.choice([True, False, None]), "tags": list(range(i % 7)),
        }
        for i in range(100)
    ]
    rows_data = json.dumps(rows).encode()
    checks = [
        ".[] | .name", ".[] | .name | length", "[.[1].name, .[-1].group, .[length]]",
        "[.[] | {id, status: (.ok // false), amount: (.points + 100)}]",
        "map(select(.ok)) | map(.name)", "map(.points) | add",
        "map({id, value: (.points * 5 - 2), pos: (.points > 0)})",
        "map(if .ok == null then 0 elif .ok then .id else -.id end)",
        ".[] | select(.id > 40 and (.ok or .points > 5)) | [.name,.points]",
        "map([.id, -.points, .tags[:1], .tags[1:-1], .tags[-2:]])",
        "map(.name[:1])", "map(.name[-1:])", "map(.name | [length, utf8bytelength])",
        "map(. as $r | .tags[] | {id: $r.id, tag: .})",
        ". as $rows | [range(0; length) as $i | $rows[$i].id]",
        "map(.id) | reverse | .[3:20]", "map_values(select(.ok) | .id)",
        "[.[] | (.id, .points) | select(. >= 30)]", ".[] | .tags | [.[], length]",
        "[.[] | .name, .tags[]]", "[.[0].id, .[1].id] | .[]",
        ".[] | select(any(.tags[]; . > 2)) | .name",
        ".[] | select(all(.tags[]; . > -1)) | .id",
        "group_by(.group) | map({id: .[0].group, total: (map(.points) | add), count: length})",
        "sort_by(-.points, .id) | map(.name)", "unique_by(.group) | map(.id)",
        "max_by(.points) | .id", "min_by(.group) | .id",
        "map(.name) | unique | join(\", \")",
        ".[] | {name, counts: .tags[].k?}", "map(.tags[]? | type)",
        "map(.name as $key | {($key):.id})", "map(.tags | [.[0], .[-2], .[10]])",
        "map(.id | if . % 3 == 0 then 2 else 1 end)", "[limit(10; .[] | .name)]",
        ".[0] | [getpath([\"name\"]), getpath([\"tags\", 0])]",
    ]
    for query in checks:
        compare(rows_data, "-c", query)
    for query in ("[input, [inputs]]", "[inputs | . * 2]", "input as $first | [inputs | . - $first]"):
        compare(b"2 9 12 300 1", "-nc", query)
    compare(b'{"x":{"y":1}}', "-c", ".x|.y")
    compare(b'[{"n":"32"},{"n":"oops"},{"n":21}]', "-c",
            "map(. as $row | try (.n | tonumber) catch {invalid:$row.n})")
    compare(b'[1,2,3]', "-c", "[.[] | if . == 2 then . else empty end]")
    compare(b'null', "-c", "[1+2*3, 4-1, 45/2, -5%2, -3 * -4, 6 * (2 + 3)]")
    compare(b'{"x":1,"y":false}', "-c", ". as $root | [$root.x, $root.y, $root.z]")
    compare(b'1 2 3', "-c", ". as $n | [$n, $n + 1, $n * $n]")
    compare(b'[{"tags":["A"]},{},{"tags":["c"]}]', "-c", "[.[].tags[]? | ascii_downcase]")
    compare(b'[]', "-c", "[.[] | select(.)]")
    compare(b'{}', "-c", "[.missing?, .missing // 2, (.missing | .nested)]")
    compare(b'{"n":3}', "-nc", "[input, (try input catch {reason:.})]")
    compare(b'null', "-ne", "false, halt, true")
    tree = b'{"name":"r","subs":[{"name":"a","subs":[{"name":"aa"}]},{"name":"b"}]}'
    for query in (
        "[.. | objects | .name]", "[recurse(.subs[]?) | .name]", "[paths]",
        "[paths(strings)]", "[path(.. | strings)]", "[path(.subs[].name)]",
        "def names: .. | objects | .name; [names]",
        "def collect(f): [.. | objects | f]; collect(.name)",
        'def branches($p): ($p + [.name]) as $q | ($q | join("/")), (.subs[]? | branches($q)); branches([])',
    ):
        compare(tree, "-c", query)
    compare(b'[[1,2],["a","b"],[false,null]]', "-c", "[combinations]")
    compare(b'[1,2,3]', "-c", "[combinations(3)]")
    compare(b'[2,9,10]', "-c", "def mark($before): . + 1 | [$before,.]; map(mark(. * 10))")
    # A call can use a different handler at each arity. Lexical bindings and
    # filter parameters still shadow the matching builtin on every document.
    for query in (
        "[first,first(.[]),last,last(.[]),add,add(.[]),all,all(.[];.),any,any(.[];.)]",
        "def first(f): [f]; [first, first(.[])]",
        "def range(n): [n]; [range(3), range(2;5)]",
        "def length(f): [f]; [length, length(.[])]",
        "def length: 7; def count: length; def length: 12; [count,length]",
        "def use(length): [length, length]; use(.[])",
        "def map(f): [f,f]; map(length)",
    ):
        compare(b"[1,2,3] [4,5]", "-c", query)
    compare(b'[1,[2,[3]]]', "-c", "[flatten, flatten(1), flatten(0)]")
    compare(b'"A,b" "aA"', "-c", '[split("a"), split("a";"i")]')
    for query in (
        "def pair($x;$y): [$x,$y]; pair((1,2);(3,4))",
        "def f($x): [$x, (5|x)]; f(.+1)",
        "def f($x): $x; f(empty)",
        "def f($x; y): [$x, y]; f(.+1; .+2)",
        "def f($x): $x; def f: 12; f(1),f",
        "def f: 12; def f(a): a * 2; f(1),f",
        "def f(a;b;c;d;e): [a,b,c,d,e]; f(.+1;.*2;11;3;.-3)",
        "def f($a;$b;$c;$d): [$a,$b,$c,$d]; f(1;2;3;(4,5))",
        "def outer(f): def inner: f*2; [inner,f]; outer(.+1)",
        "def outer(f): def g: def h: f+1; h*2; g+1; outer(.)",
    ):
        compare(b"1 2 3", "-c", query)
    for query in (
        "[range(5;0;-2)]", "[range(-1;2;0.5)]", "[range(1;5;0)]",
        "[range(1.1;3.4)]", "[range(2.25)]", "[range(0;1;0.1)]", "[range(2.00;4)]",
        "[range((0,1);(3,5);(1,2))]", "[range(1;empty)]", "[range(1;3;empty)]",
        "[while(. < 4; .+1)]", "[until(. >= 4; .+1)]", "[recurse(.+1; . < 4)]",
        "[while(. < 4; .+1,.+2)]", "[until(. >= 4; .+1,.+2)]", "[recurse((.+1,.+2); . < 4)]",
        "[until(empty; .+1)]", "[while(empty; .+1)]", "[while((true,false); empty)]",
        "[until((true,false); empty)]", "[recurse(.+1; empty)]", "[recurse(.+1; false)]",
        'try range("bad") catch false',
    ):
        compare(b"0 1 4 5", "-c", query)
    for query in (
        "[first(.[]), last(.[]), first(empty), last(empty)]",
        "[nth(0), nth(-1), nth(10), nth((1,3); .[]), nth(3; empty)]",
        "[skip(1; .[]), limit(2; .[])]", "[skip((1,2); .[]), limit((1,2); .[])]",
        "[isempty(empty), isempty(.[]), isempty(null)]",
        "[IN(.[]; 1,4), IN(empty; 3), IN(.[]; empty)]", "map(IN(1,2))",
        "[add(.[]), add(empty), add(.[],1)]", "pick(.[1], .[3])",
        "try nth(-1; .[]) catch false", "try limit(-1; .[]) catch false",
        "try skip(-1; .[]) catch false", 'map(format("json"))',
    ):
        compare(b"[2,3,4] [] [1] [2,3,4,5,6]", "-c", query)
    compare(b'{"a":{"x":1,"y":2},"b":3}', "-c", "pick(.a.y, .b, .c)")
    compare(b"0", "-c", "until(. == 5000; .+1)")
    compare(b"0", "-c", "[while(.<5000; .+1)] | length")
    compare(b'["ababHelloabab","ab","a","aba"]', "-c", 'map(trimstr("ab"))')
    compare(b'1 2 3', "-c", "def scale($v;f): $v * f; scale(2; .+1)")
    compare(b'[{"a":0},{"a":1}]', "-c", "def f(g): map(g); f(.a)")
    compare(b'[["x","x"], ["x","x"]]', "-c", "[path(.[][])]")
    record = b'{"a":1,"b":1,"rows":[{"v":1},{"v":1,"ok":true},{"v":2}]}'
    for query in (
        ".c = (.a, .b+1)", "(.a,.b) |= (.+2, 10)",
        ".rows[] | .v += 1", "(.rows[] | select(.ok) | .v) += 10",
        ".rows[] |= if .ok then empty else .v end",
        ".c = .a | .a *= 3 | del(.b)",
        'setpath(["extra", 2, "tags", 0]; false)',
        'delpaths([["rows",0], ["rows",2], ["missing","x"]])',
        'with_entries(select(.key != "rows") | .value += 1)',
        '.rows[1:2] = [0,1]', '.as_key = "z" | .[.as_key] = .a',
        '. as $old | .rows[1].v += 2 | [$old, .]',
    ):
        compare(record, "-c", query)
    compare(b'"a1 b2 cat"', "-c", r'[match("(?<word>[a-z]+)(?<n>[0-9])?";"g") | [.offset, .length, .captures[].string]]')
    compare(b'"Cat and cAt"', "-r", r'gsub("(?<word>cat)"; "[\(.word)]"; "i")')
    compare(b'["/home 1","bad","/test 2"]', "-c", r'[.[] | capture("^(?<name>[^ ]+) (?<n>[0-9]+)$") | [.name, (.n|tonumber)]]')
    compare(b'"Hi and others"', "-c", r'[test("hi";"i"), scan("[a-z]+"), splits(" +")]')
    compare(b'{"q":"hello / world","v":"a+b"}', "-r", r'@uri "/search?q=\(.q)&v=\(.v)"')
    compare(b'{"id":3,"name":"Ada"}', "-r", r'"\(.name)=\(.id*2)/\(.id+1) literal \\(.id)"')
    compare(b'{"id":3}', "-c", r'"a\(.)b"')
    compare(b'"2024-02-29T03:04:05Z"', "-c", "fromdateiso8601 | [., todateiso8601, (gmtime | .[:6])]")
    dynamic = br'{"id":2,"key":"id","k2":"X","k3":"Y","a":{"id":3,"k2":"Z"},"[]":"brackets","\\(.id)":true}'
    for query in (
        r'{"k\(.id)":.key}', r'{"k\(.id)"}', r'."k\(.id)"', r'.["k\(.id)"]',
        r'.a."k\(.id)"', r'."k\(.id)" |= ascii_downcase', r'.["k\(.id + 1)"]',
        r'.[ .key ]', r'.[.key]', r'.["[]"]', r'."\\(.id)"', r'.["\\(.id)"]',
    ):
        compare(dynamic, "-c", query)
    compare(b'[1,2,3]', "-c", ".[ length ]")
    compare(b'"one two"', "-c", "[@base64, (@base64 | @base64d)]")
    for query in (
        "reduce .[] as $row (0; . + $row.points)",
        "foreach .[] as $r (0; . + $r.points; [$r.id, .])",
        "reduce .[] as $r ({}; .[$r.name] += 1)",
        r'foreach .[] as $r (0; . + 1; "\($r.id)=\(.)")',
        "reduce range(0;5) as $i ({}; setpath([\"cols\",$i]; $i*$i))",
    ):
        compare(rows_data, "-c", query)
    compare(b'{"m":[1,null,3],"empty":{},"n":5}', "-nc", "--stream",
            "reduce (inputs | select(length == 2 and (.[1] | type == \"number\"))) as $pair (0; . + $pair[1])")
    compare(b'[1,[2,3]]', "-nc", "--stream", "[1 | truncate_stream(inputs)]")
    compare(b'', "-nc", "[0, infinite, -infinite, nan] | map([.,isfinite,isinfinite,isnan])")
    refs = b'{"items":[{"k":"a","v":1},{"k":"a","v":2},{"k":"b","v":3}],"use":[{"k":"b"},{"k":"c"}]}'
    for query in (
        "INDEX(.items[];.k)", ".items|INDEX(.v)",
        "INDEX(.items[];.k) as $index | .use[] | $index[.k].v",
        '[JOIN(INDEX(.items[];.k);.use[];.k;{k:.[0].k,value:.[1].v})]',
        '[JOIN(INDEX(.items[];.k);.use[];.k)]',
        'INDEX(.items[];.k) as $index | .use | JOIN($index;.k)',
        'walk(if type == "object" then del(.v) else . end)',
        'walk(if type == "number" then . + 1 else . end)',
        "fromstream(tostream)", ". * {items:[], extra:{b:2}}",
    ):
        compare(refs, "-c", query)
    compare(b'{"a":{"b":{"x":1,"y":2}}}', "-c", ". * {a:{b:{x:false},z:null}}")
    compare(b'[{"a":1,"b":[2]},{"a":null}]', "-nc", "--stream", "fromstream(1|truncate_stream(inputs))")
    compare(b'[1,2,3]', "-c", ". as [$a,$b] | [$b,$a]")
    compare(b'{"k":{"v":1},"a":2}', "-c", ". as {k:{$v},$a} | [$v,$a]")
    compare(b'[1] {"v":2}', "-c", ". as [$a] ?// {v:$b} | [$a,$b]")
    compare(b'[0,1,2,3]', "-c", "[label $stop | .[] | if . == 2 then break $stop else . end]")
    compare(b'[0,1,2]', "-c", "[label $x | .[] | if . == 9 then break $x else . end]")
    compare(br'["true","{\"k\":0}","bad"]', "-c", "map(try fromjson catch false)")
    compare(b'1\n{"k":}\n', "-nc", "[input, (try input catch type)]")
    for query in (
        r'gsub("(?<c>[ab])"; .c | ascii_upcase)',
        r'gsub("(?<c>[ab])"; "[\(.c | ascii_upcase)]")',
        r'gsub("(?<c>[ab])"; "\\(.c)")',
        r'sub("(?<c>[ab])"; .c | gsub("a"; "x"))',
        r'gsub("(?<c>[ab])"; if .c == "a" then ("A","Aa") else "B" end)',
        r'gsub("(?<c>[ab])"; empty)',
    ):
        compare(b'"aXbY"', "-c", query)
    for invalid in (". +", "(.missing", "{a:1, b = 2}", "[1,2}", "map("):
        run = subprocess.run([*RUNNER, OUT / f"ojq-{ARCH}", "-n", invalid], capture_output=True, timeout=5)
        assert run.returncode == 3 and not run.stdout, (invalid, run)
    for query in (
        "undeclared", "try undeclared catch .", "if false then missing else 1 end",
        "def f(x): x; f", "def name: .; name(1)", "length(1)", "map", "select(.;.)",
        'text', "sqrt(.)", "max_by", "regex(1;2;3;4;5)",
        "has", "split", "flatten(.;.)", "test(.;.;.)", "range(.;.;.;.)", "JOIN(.)",
    ):
        for data in (b"", b"{bad", b"null"):
            ref = native(data, "-c", query)
            run = subprocess.run([*RUNNER, OUT / f"ojq-{ARCH}", "-c", query], input=data,
                                 capture_output=True, timeout=5)
            assert ref.returncode == run.returncode == 3 and not run.stdout, (query, run, ref)
            assert run.stderr.startswith(b"J704 "), (query, run)
    print(f"{ARCH}: expressions, pipelines, bindings, collection operators and invalid programs passed")


def test_string_operators():
    compare(b'-1.5 -0.01 0 0.99 1 1.9 2.5 3e1', "-c", r'["水\u0000" * ., . * "xy"]')
    compare(b"", "-nc", '["" * infinite, "a" * -infinite, "x" * nan, (try ("x" * 1e99) catch .)]')
    compare(b"", "-nc", r'["a::b::::" / "::", "é💧" / "", "" / "x", "a\u0000b" / "\u0000"]')
    compare(b'{"s":"a:b:"}', "-c", '.s *= 2 | .s /= ":"')
    compare(b'null', "-c", '[try ("x" * "y") catch false, try ("s" / 1) catch false]')


def test_array_operators():
    compare(b'[2,3,1,2,3,1.0,false,0,"1",null] [] [1,1,1]', "-c", '[. - [1,2,2,null], . - [], . - .]')
    compare(b'[{"a":1,"b":[0]}, {"a":1}, [3], [3,4], [3]]', "-c",
            '. as $old | . -= [[3],{b:[0],a:1}] | [$old,.]')
    compare(b'[1,1,1,2,1,1] [1] []', "-c", '[.[[1,1]], .[[]], .[[1,2,1]], .[[2,3]]]')
    compare(b'[[1],{"x":2},[1],{"x":2}] null {}', "-c", 'try .[[[1],{x:2}]] catch "invalid"')
    compare(b"", "-nc", '[range(2000)] - [range(0; 2000; 2)]')


def test_assignments():
    compare(b'{} {"x":false} {"x":null} {"x":0} {"x":""} {"x":[]}', "-c", '.x //= (false, "default")')
    compare(b'{"a":null,"b":false,"default":8}', "-c", '(.a,.b,.nested.c) //= .default + 1')
    compare(b'{"a":19,"b":-12}', "-c", '(.a,.b) %= (4,5)')
    compare(b'{"a":1,"b":2}', "-c", '[(.a += empty), ((.a,.a,.b) += (1,2)), (.a //= empty)]')
    compare(b'{"a":1}', "-c", 'try (.a %= 0) catch "invalid"')
    compare(b'[0,1,2,3]', "-c", '(.[0:1],.[2:3]) += [8]')
    compare(b'[1,2,3] 0 1 2 3', "-nc", 'input | (.[input] += (1,2)), [inputs]')
    compare(b'[1,2,3] 0 1 2 3', "-nc", 'input | (.[input] = input), [inputs]')


def test_builtin_arguments():
    compare(b'{"a":0,"b":false}', "-c", '[has(("a","missing","b")), getpath((["a"],["b"],[]))]')
    compare(b'"aba"', "-c", '[split(("a","b","")), startswith(("a","b")), format(("json","base64"))]')
    compare(b'[1,2,3]', "-c", '[contains(([1],[4])), index((2,3,4)), join((",","|"))]')
    compare(b'{"a":1,"b":2}', "-c", 'setpath((["a"],["b"]); (3,4)), delpaths(([["a"]],[["b"]]))')
    compare(b'', "-nc", '[pow((2,3);(3,4)), pow(2;empty), pow(empty;1), getpath(empty), select((1,0,false))]')
    compare(b'2 3 4 5', "-nc", '[pow(input; (2,3)), pow(input; empty), inputs]')
    compare(b'[0] [1]', "-nc", '[setpath(input; ("a","b"))]')


def test_scalar_dispatch():
    # Mix equal-length names from different arities, including a local
    # definition shadowing just one overload, across document resets.
    compare(b'"aBa" "b" ""', "-c",
            'def endswith(x): [x, .]; [startswith("a"), endswith("a"), ltrimstr("a"), rtrimstr("a")]')
    compare(b'["X","X",1,null] [false,"y"]', "-c",
            "map([type, strings, numbers, objects, arrays, booleans, nulls, scalars, values])")
    compare(b'[["X"],["a","b"]] [[],["hi"]]', "-c",
            "def flatten(x): [x]; [flatten, flatten(1), has(0), all, any]")
    compare(b'{"x":1,"gone":false} {"aa":"value"}', "-c",
            r'with_entries(.key |= ascii_upcase) | [del(.GONE), "\(.X)"]')
    # Static, interpolated and dynamic formats share the same registry.
    compare(b'"A & b" "a/b" ""', "-c",
            r'[@uri, @html, @base64, @json, @text, @uri "q=\(.)", format(("html","uri","json"))]')
    compare(br'["a\"b",2,"a\nb"] []', "-c", '[@csv, @tsv, @sh, format("csv"), format("tsv")]')
    compare(b'"a + b" "a/b" ""', "-c",
            r'[format("uri\u0000tail"), (@base64 | format("base64d\u0000x")), '
            r'(try @base64x catch false), (try format("sv ") catch false), @uri]')


def test_branches():
    compare(b'{"a":0,"b":3}', "-c", '[if (false,.a,null,[]) then (.a,.b) else "fallback" end]')
    compare(b'1', "-c", '[if (1,false) then (1,2) elif (0,null) then 3 else 4 end]')
    compare(b'1', "-c", '[if (false,true) then .+1 end, if empty then error("wrong") else . end]')
    for op in ("and", "or"):
        for right in ("(true,null,0)", "empty", "input"):
            compare(b'false 0 null 1 2', "-nc", f'[((1,false,0,null) {op} {right}), inputs]')
    compare(b'null', "-c", '[empty and error("wrong"), (0,"") or error("wrong"), (null,false) and error("wrong")]')
    compare(b'{"x":1,"y":2}', "-c", '(if (true,false) then .x else .y end) += 1')


def test_strftime():
    compare(b'0 -1 1609459200 1709251199', "-c",
            '[strftime(("%F", "%H:%M:%S", "%G-W%V-%u")), (gmtime | strftime("%Y-%j"))]')
    compare(b'{"created":"2024-02-29T13:05:07Z"}', "-r",
            '.created | fromdate | strftime("%F %R %Z")')
    compare(b'null 0 [] [2024,1,29]', "-c", 'try strftime("%F") catch "invalid"')


def test_strptime():
    logs = [
        {"at": "29/Feb/2024:07:21:50 +0000", "bytes": 25},
        {"at": "29/Feb/2024:07:43:09 +0000", "bytes": 35},
        {"at": "01/Mar/2024:11:00:00 +0000", "bytes": 13},
    ]
    compare(json.dumps(logs).encode(), "-c",
            'map(.at |= (strptime("%d/%b/%Y:%T %z") | mktime | strftime("%F %H")))'
            ' | group_by(.at) | map({hour: .[0].at, bytes: (map(.bytes) | add)})')
    raw = "".join(row["at"] + "\n" for row in logs).encode()
    compare(raw, "-Rsc", 'split("\\n") | map(select(length > 0) | strptime("%d/%b/%Y:%T %z")'
            ' | mktime | strftime("%F %H")) | group_by(.) | map({hour: .[0], count: length})')
    compare(b'"1969-12-31" "2000-02-29" "2024-02-29" "2024-13-01" null', "-c",
            'try (strptime("%F") | mktime | todateiso8601) catch "invalid"')
    compare(b'"2024-02-29 03:00:00 request /docs"', "-c",
            'strptime("%F %T") | {day: .[7], message: (.[8] | ltrim)}')
    compare(b'"2024-04-05" "1980-12-01"', "-c", '[strptime(("%F", "%Y-%d-%m"))]')
    compare(b'{"pattern":"%Y-%j","at":"2000-060"}', "-r",
            '.pattern as $f | .at | strptime($f) | strftime("%A, %B %e")')
    compare(b'"2024-03-01"', "-c", 'def strptime(f): [., f]; strptime("local")')
    print(f"{ARCH}: log grouping, time conversion and dynamic strptime formats match jq")


def test_arithmetic():
    rng = random.Random(4590)
    pairs = [
        [rng.randrange(-100000, 100000) / 10 ** rng.randrange(7),
         rng.randrange(1, 100000) / 10 ** rng.randrange(7)]
        for _ in range(300)
    ]
    pairs.extend(
        [rng.random() * 10 ** rng.randrange(-40, 80), rng.random() * 10 ** rng.randrange(-40, 80)]
        for _ in range(100)
    )
    stream = b"\n".join(json.dumps(p).encode() for p in pairs)
    compare(stream, "-c", "[.[0]+.[1], .[0]-.[1], .[0]*.[1], .[0]/.[1]]")
    compare(stream, "-c", ".[1] | [floor, ceil, round, trunc, sqrt]")
    compare(b"", "-nc", "[0/-3, 1/3, 3/1.2, -2/10, 0.1+0.2, 3.7%2.0, 10000000000000001+0]")
    compare(b"", "-nc", "[pow(2;10), (1|log), (0|exp), (0|sin), (0|cos), (-9|abs)]")
    compare(b"10 0 -4", "-c", "try (2.5/.) catch false")
    compare(b"1.125 2.75 42", "-c", "(. / 3) as $r | [$r, $r*3, ($r/2 + $r/2)]")

    # The large text crosses the number engine's reserved workspace.
    # Vary its endpoint so that operand text, nodes and partial intermediate
    # results can all be live inside the scratch span.
    for length in (3350500, 3354000, 3450000):
        data = b'{"text":"' + b"a" * length + b'","v":1.125,"control":{"key":"test"}}'
        compare(data, "-c", "[(.v/3), .control.key, .v, .text[3349500:3362000], (.text|length)]")
    print(f"{ARCH}: binary64 arithmetic, decimal rendering and scratch overlap checks passed")


def test_examples():
    directory = Path(__file__).resolve().parents[1] / "examples"
    source = str(directory / "events.jsonl")
    for flags, script in (("-sc", "report"), ("-nc", "summary"), ("-c", "redact")):
        compare(b"", flags, "-f", str(directory / f"{script}.jq"), source)
    compare(b"", "-r", "--arg", "path", "/docs", "select(.path == $path) | .user.name", source)
    compare(b"", "-sc", "[.[].tags[]? | ascii_downcase] | unique", source)
    compare(b"", "-c", "--stream", "select(length == 2 and .[0][-1] == \"path\") | .[1]", source)
    print(f"{ARCH}: report, reduction, redaction and query examples match jq")


def test_filter_errors():
    cli = [*RUNNER, OUT / f"ojq-{ARCH}", "-c"]
    for data in (b"null", b"false", b"123", b'{"a":2}', br'"no newline"', br'"message\n"'):
        for query in ("halt_error", "halt_error(275)"):
            ref = native(data, "-c", query)
            run = subprocess.run([*cli, query], input=data, capture_output=True, timeout=5)
            assert (run.returncode, run.stdout, run.stderr) == (ref.returncode, ref.stdout, ref.stderr), (query, data, run, ref)
    for query, message in (
        ('error("oops")', b"oops"), ('error(null)', b"null"), ('error(false)', b"false"),
        ('error({bad:1})', b'{"bad":1}'), (r'error("x\u0000y")', br'"x\u0000y"'),
        ('@unknown', b"invalid format"), ('halt_error("bad")', b"halt_error requires a number"),
    ):
        run = subprocess.run([*cli, query], input=b"null", capture_output=True, timeout=5)
        assert run.returncode == 5 and not run.stdout, (query, run)
        assert run.stderr == b"ojq: error: " + message + b"\n", (query, run)
        compare(b"null", "-c", f'try ({query}) catch "caught"')
    print(f"{ARCH}: catchable errors, stderr output, and halt_error statuses passed")


def test_broken_pipes():
    cli = [*RUNNER, OUT / f"ojq-{ARCH}", "-c"]
    # Inherit Python's ignored SIGPIPE so the write returns EPIPE. Close the
    # reader before spawning ojq to make even a one-byte write fail reliably.
    reader, writer = os.pipe()
    os.close(reader)
    with os.fdopen(writer, "wb") as broken:
        def check(data, args, prefix, status, diagnostic, suffix=b""):
            run = subprocess.run([*cli, *args], input=data, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=5)
            assert (run.returncode, run.stdout) == (status, prefix + diagnostic + suffix), run
            # A failed diagnostic must stop recovery before the next input
            # can replace the failure status or produce more output.
            run = subprocess.run([*cli, *args], input=data, stdout=subprocess.PIPE,
                                 stderr=broken, restore_signals=False, timeout=5)
            assert (run.returncode, run.stdout) == (2, prefix), run

        check(b'\x1e1\n\x1e[1,]\n\x1e2\n', ["--seq", "."], b"\x1e1\n", 0,
              b"jq: ignoring parse error: Expected another array element at line 2, column 5 (need RS to resync)\n",
              b"\x1e2\n")
        check(b'[1,]', ["--stream", "."], b"[[0],1]\n", 5,
              b"jq: parse error: Expected another array element at line 1, column 4\n")
        check(b'1\n0\n2\n', ['if . == 0 then error("bad") else . end'], b"1\n", 0,
              b"ojq: error: bad\n", b"2\n")
        check(b'"stop"', ["halt_error(0)"], b"", 0, b"stop")
        check(b'{"x":1}\n{"x":2}\n[]\n{"x":3}\n', [".x"], b"1\n2\n", 0,
              b"J408 incompatible value for filter at byte 1\n", b"3\n")

        # Learn the template on a rejected row. The first stdout write
        # must come from packed projection replay on the following row.
        rows = b'{"live":false,"item":{"text":"drop"}}\n{"live":true,"item":{"text":"keep"}}\n'
        run = subprocess.run([*cli, "select(.live) | .item.text"], input=rows, stdout=broken,
                             stderr=subprocess.PIPE, restore_signals=False, timeout=5)
        assert (run.returncode, run.stderr) == (2, b"J003 output error, errno 32\n"), run
    print(f"{ARCH}: broken diagnostic and packed output pipes, recovery and flush order passed")


def test_cli_errors():
    errors = [
        (b"null", ["." + "a" * 4096], "J405 filter exceeds 4096 bytes at byte 0"),
        (b"null", ["." + "[0]" * 257], "J404 too many selectors at byte 769"),
        (b"null", [".bad."], "J401 expected field name at byte 5"),
        (b"null", [".[-]"], "J402 expected array index at byte 3"),
        (b"null", [".[0"], "J403 expected closing bracket at byte 3"),
        (b"1", [".x"], "J408 incompatible value for filter at byte 1"),
        (b"[]", [".x"], "J408 incompatible value for filter at byte 1"),
        (br'"\u0000"', ["--raw-output0", "."], "J501 raw output contains NUL at byte 8"),
        (b"null", ["--unknown"], "J601 unknown long option at byte 0"),
        (b"null", ["-z"], "J602 unknown short option at byte 0"),
        (b"", [".", str(OUT / "absent")], "J604 open failed, errno 2"),
        (b'{"x":"ok","y":01}', ["-r", ".x"], "J204 leading zero at byte 15"),
    ]
    for data, args, error in errors:
        assert not execute("ojq", data, *args, error=error)
    partial = b'{"x":"first"} {"x":"never",}'
    assert execute("ojq", partial, "-r", ".x", error="J100 expected string at byte 27") == b"first\n"
    print(f"{ARCH}: {len(errors) + 1} CLI errors checked with exact offsets and no partial values")


def test_reachable():
    # Validate every skipped subtree but reclaim it immediately. Its children
    # must never alias a later node that reuses their arena addresses.
    rows = [
        br'{"x":{"old":1},"other":{"x":{"a":3}},"x":{"a":[1,2,3]}}',
        br'{"x":{"a":[0]},"x":{"b":1},"x":{"a":[4,5]}}',
        br'{"x":{"a":[1,2,3]},"x":{"b":true}}',
        br'{"x":{"a":[1],"other":{"a":[2]},"a":[3]}}',
        br'{"x":{"a":[23],"a":[42]},"b":{"a":[9]}}',
        br'{"x":[1,2,3],"x":{"a":[12]}}',
        br'{"x":{"a":[9]},"\u0078":{"a":[77]}}',
        br'{"y":{"x":{"a":[9]}},"x":null}',
    ]
    for path in (".x", ".x.a", ".x.a[0]", ".x.a[]?", ".x.a[-1]"):
        compare(b"\n".join(rows), "-rc", path)
    ignored = b'{"payload":"' + b"z" * 8192 + b'"}'
    large = b'{"discard":[' + b",".join([ignored] * 520) + b'],"x":{"a":42}}'
    compare(large, "-r", ".x.a")
    malformed = b'{"x":{"a":42},"discard":[{"bad":01}]}'
    error = f"J204 leading zero at byte {malformed.index(b'01') + 1}"
    assert not execute("ojq", malformed, "-r", ".x.a", error=error)
    print(f"{ARCH}: skipped subtree validation, arena reuse and duplicate path replacement passed")


def test_pipe():
    command = [*RUNNER, OUT / f"ojq-{ARCH}", "-r", ".user.name"]
    with subprocess.Popen(command, env=ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as process:
        try:
            # No newline or EOF follows a completed root. Deliberately leave
            # the next root in progress while waiting for the previous result.
            for chunk, expected in (
                (br'{"user":{"name":"first"}}{"user":{"name":"\ud83d', b"first\n"),
                (br'\udca7"}}{"user":{"name":"tail"},"extra":1e-', "💧\n".encode()),
                (b"3}", b"tail\n"),
            ):
                assert process.stdin.write(chunk) == len(chunk)
                ready, _, _ = select.select([process.stdout], [], [], 5)
                assert ready, "streamed JSON result waited for EOF"
                assert os.read(process.stdout.fileno(), 256) == expected
            out, error = process.communicate(timeout=5)
            assert (out, error, process.returncode) == (b"", b"", 0)
        finally:
            if process.poll() is None:
                process.kill()
    print(f"{ARCH}: pipe output available before EOF across split Unicode and number tokens")


def test_gap_flush():
    command = [*RUNNER, OUT / f"ojq-{ARCH}", "-r", ".x"]
    with subprocess.Popen(command, env=ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as process:
        try:
            for prefix, gap in ((b"", b"\r"), (b"\n", b"\r\n"), (b"", b"\t  \r\n ")):
                chunk = prefix + b'{"x":"a"}\r\n{"x":"b"}' + gap
                assert process.stdin.write(chunk) == len(chunk)
                result = bytearray()
                while len(result) < 4:
                    ready, _, _ = select.select([process.stdout], [], [], 5)
                    assert ready, "pending results waited for input after whitespace"
                    fragment = os.read(process.stdout.fileno(), 64)
                    assert fragment, process.stderr.read()
                    result.extend(fragment)
                assert result == b"a\nb\n"
            out, error = process.communicate(timeout=5)
            assert (out, error, process.returncode) == (b"", b"", 0)
        finally:
            if process.poll() is None:
                process.kill()
    print(f"{ARCH}: packed output flushes before a refill across split CRLF and tabs")


def test_packed():
    # Establish a pattern on the first record, then repeatedly change token
    # widths, spelling, paths, nesting and key order. No offsets are assumed.
    rows = []
    for i in range(2050):
        text = "r" * (i % 37)
        row = {
            "meta": {"items": [i, None, i % 3 == 0, "safe"], "k": i * 43},
            "target": {"a.b": text},
            "end": i % 2 == 1,
        }
        if i % 53 == 0:
            row["target"]["a.b"] += ' "special"🌱\n'
        if i % 59 == 0:
            row["meta"]["items"] = [{"x": -0.001}, ["\\", "é", False]]
        if i % 67 == 0:
            row["target"] = {"other": "same byte count"}
        if i % 101 == 0:
            row["target"]["a.b"] = [i, {"one": None}]
        if i % 211 == 0:
            row = dict(reversed(list(row.items())))
        rows.append(json.dumps(row, ensure_ascii=i % 2 == 0, separators=(",", ":")).encode())
    stream = b"\n".join(rows)
    for flags in ([], ["-ce"], ["-r"], ["-rc"], ["-je"], ["--raw-output0"]):
        compare(stream, *flags, '.target["a.b"]')

    # Quoted projection keeps both quotes only for plain ASCII. DEL is
    # legal in input, but the printer must escape it. Exercise decoded
    # values, changing schemas and a final false value under -e.
    quoted = (b'{"s":"plain"}{"s":""}{"s":"a\x7fb"}{"s":"end\x7f"}'
              br'{"s":"\u007f"}{"s":"\u0000"}{"s":"q\"\\\n"}'
              + '{"s":"💧"}'.encode() + b'{"s":"x","s":"last"}')
    for flags in (["-ce"], ["--tab", "-S"], ["-r"]):
        compare(quoted * 512 + b'{"s":false}', *flags, ".s")
    for width in (32765, 32766, 32767):
        # The output limit includes the two quotes and the newline.
        compare(b'{"s":"a"}{"s":"' + b'b' * width + b'"}{"s":"c"}', "-c", ".s")

    # Replacing a duplicate selects the last decoded key, with no accidental
    # reference to discarded entries reusing the same arena position.
    duplicates = b"\n".join(
        ('{"k":{"a":"first"},"other":{"a":"irrelevant"},'
         '"\\u006b":{"a":"last-%d"}}' % i).encode()
        for i in range(100)
    )
    compare(duplicates, "-r", ".k.a")
    compare(b'{"x":""}' * 300, "-r", ".x")
    compare(b'{"x":""}' * 300, "-j", ".x")
    compare(b'{"x":"one"}\r\n' * 120, "-re", ".x")
    compare(b'{"x":"ok"}\n' * 100 + b'{"x":false}', "-re", ".x")
    compare(b'{"x":false}\n' + b'{"x":"ok"}\n' * 100, "-re", ".x")
    for width in [1, 7, 8, 9, 15, 16, 17, 19, 33, 75]:
        key = "k" * width
        sample = ('{"' + key + '":"a", "sub": [1,true,null]}').encode()
        # Records straddle the input page inside a key, token or closing brace.
        for split in [1, len(sample) // 2, len(sample) - 1]:
            data = b" " * (65536 - len(sample) - split) + sample * 3
            compare(data, "-r", "." + key)
    # Packed output, input, and decoder limits are independent.
    for n in (32767, 32768, 32769, 65549):
        compare(b'{"x":"a"}{"x":"' + b"b" * n + b'"}{"x":"c"}', "-r", ".x")
    for gap in (b" ", b"\t", b"\r\n", b"\n\t  \r\n"):
        compare((b'{"x":"ok"}' + gap) * 5, "-r", ".x")
    # A whitespace run can be longer than a packed page or split a CRLF
    # pair across reads. Preserve the last actual result for -e in each case.
    sample = b'{"x":"yes"}'
    for gap in (b"\r\n", b"  \t\r\n  ", b"\n" * 3, b"\r", b"\t" * 65539):
        data = sample * 4 + gap
        compare(data, "-re", ".x")
        compare(data + b'{"x":false}', "-re", ".x")
        compare(data + b'{"x":"done"}', "-j", ".x")
    prefix = b" " * (65535 - len(sample) * 3) + sample * 3
    compare(prefix + b"\r\n" + sample, "-re", ".x")
    for invalid in (b"\v", b"\f", b"\0", b"\xc2\xa0"):
        prefix = (sample + b"\r\n") * 4 + b"\t "
        error = f"J302 expected JSON value at byte {len(prefix)}"
        assert execute("ojq", prefix + invalid + sample, "-r", ".x", error=error) == b"yes\n" * 4
    escaped = br'{"before":"a\u0062","x":"\uD800\uDC00","after":"\n"}'
    compare(escaped * 20, "-r", ".x")
    for cut in range(1, len(escaped), 7):
        data = b" " * (65536 - len(escaped) - cut) + escaped * 3
        compare(data, "-r", ".x")
    nul = br'{"x":"one"}{"x":"two"}{"x":"\u0000"}'
    error = f"J501 raw output contains NUL at byte {len(nul)}"
    assert execute("ojq", nul, "--raw-output0", ".x", error=error) == b"one\x00two\x00"
    # Repeated short writes can cross the end of the output batch. No bytes
    # from the following key or the final terminator may leak in join mode.
    copies = b"".join(
        b'{"x":"' + bytes([65 + n % 26]) * n + b'","tail":false}\n'
        for n in (0, 1, 7, 8, 9, 15, 16, 17, 23, 24, 25, 31, 32, 33, 65)
    )
    for flag in ("-r", "-j", "--raw-output0"):
        compare(copies * 400, flag, ".x")
    # A short literal closing sequence is checked outside the step loop.
    # Include larger runs and 16-byte splits, a failed final byte and EOF.
    for padding in (0, 1, 6, 7, 8, 9, 14, 15, 16, 23, 24, 31, 32):
        sample = b'{"x":"hit"' + b" " * padding + b"}"
        missing = sample[:-1] + b',"x":"replacement"}'
        compare(sample * 8 + missing + sample * 8, "-re", ".x")
        data = sample * 8 + sample[:-1]
        error = f"J304 expected comma or closing delimiter at byte {len(data)}"
        assert execute("ojq", data, "-r", ".x", error=error) == b"hit\n" * 8
    # Exhaust both candidate-step limits with a wide object and a long key.
    many = {f"key{i}": i for i in range(350)}
    many["x"] = "ok"
    many["a" * 2500] = 3
    compare(json.dumps(many).encode() * 3, "-r", ".x")
    print(f"{ARCH}: raw and quoted paths, schema changes, duplicate keys and packed-page boundaries passed")


def test_literal_projections():
    # Vary the selected token independently of identical shared singleton
    # nodes elsewhere, with both delimiters and trailing whitespace under -e.
    def row(value):
        return b'{"before":true,"audit":{"ok":' + value + b',"other":false},"tail":true}'

    literals = (b"true", b"false", b"null")
    stream = b"\n".join(row(token) for token in literals) + b"\r\n"
    for first in literals:
        for last in literals:
            data = row(first) + stream * 400 + row(last) + b" \t\n"
            for flags in (["-ce"], ["-je"], ["--raw-output0", "-e"]):
                compare(data, *flags, ".audit.ok")

    # Last decoded key wins. Replacing the whole parent with an object
    # lacking that key must not select a singleton from the old parent.
    duplicates = b"".join(
        br'{"audit":{"ok":true,"\u006fk":' + value + b'},"other":true}'
        for value in literals
    )
    replaced = br'{"audit":{"ok":true},"\u0061udit":{"other":false}}'
    compare(duplicates * 500 + replaced * 10 + duplicates, "-re", ".audit.ok")
    compare(row(b"null") * 5 + b'{"audit":null}{"audit":true}', "-ce", ".audit.ok?")
    # A late mismatch must discard the tentative value and exit status.
    suppressed = row(b"true")[:-1] + b',"audit":true}'
    compare(row(b"false") * 5 + suppressed, "-re", ".audit.ok?")
    compare(row(b"true") * 5 + row(b"false").replace(b'"tail":true', b'"tail":[]'),
            "-re", ".audit.ok")
    for token in literals:
        sample = row(token)
        start = sample.index(token, sample.index(b'"ok"'))
        for split in range(start, start + len(token) + 1):
            data = b" " * (65536 - len(sample) - split) + sample * 3
            compare(data, "-re", ".audit.ok")

    command = [*RUNNER, OUT / f"ojq-{ARCH}"]
    for bad in (row(b"trux"), row(b"false1"), row(b"nul"), row(b"nulL"), row(b"null")[:-1]):
        data = row(b"true") * 6 + bad
        fast, slow = (
            subprocess.run([*command, *flags, "-re", ".audit.ok"], input=data,
                           capture_output=True, timeout=10)
            for flags in ([], ["--unbuffered"])
        )
        assert fast.returncode == slow.returncode == 5, (bad, fast, slow)
        assert fast.stdout == slow.stdout == b"true\n" * 6, (bad, fast, slow)
        assert fast.stderr == slow.stderr, (bad, fast, slow)
    print(f"{ARCH}: boolean and null projections, duplicate keys, statuses and fallback passed")


def test_static_projections():
    # Access pipelines and literal defaults can return an input scalar.
    # A default or empty result must never stand in for a subsequent row.
    sample = b'{"user":{"name":"first"},"tail":true}'
    other = br'{"user":{"name":"A\u00e9\n"},"tail":false}'
    missing = b'{"user":{"name":false},"tail":true}'
    rows = (sample * 4 + other + missing + sample + b'{"user":{}}'
            + br'{"user":{"name":"old","\u006eame":"last"}}')
    for query in ('.user | .name', '.user | .["name"]', '(.user.name)',
                  '.user.name // "unknown"', '.user.name // empty', '.user | .name? // 0'):
        for flags in (["-re"], ["-ce"], ["-je"], ["--raw-output0", "-e"]):
            compare(rows * 300 + missing, *flags, query)

    # The length and order of an array matter for forward and reverse
    # indexes. A changed length, root shape or token forces a fresh read.
    arrays = (b'[{"n":1},{"n":2}][{"n":3},{"n":4}][{"n":0}]'
              b'[{"n":5},{"n":6}][][{"n":-0.001},{"n":7e-8}]')
    for query in ('.[0].n', '.[-1].n', '.[1].n', '.[0] | .n', '.[].n'):
        compare(arrays * 750, "-ce", query)
    compare((b'{"x":[1,2]}{"x":[3,4]}{"x":[5]}{"x":[]}') * 500, "-re", ".x[-1]")

    # These expressions can change which input token is selected even
    # when every key, delimiter and scalar type stays the same.
    varied = (b'{"x":false,"i":0,"v":["a","b"]}{"x":true,"i":1,"v":["c","d"]}') * 50
    for query in ('.v[.i]', '.x // .v[0]', 'select(.x) | .v[0]', '.v[]',
                  'if .x then .v[0] else .v[1] end', 'def empty: .v[1]; .x // empty'):
        compare(varied, "-re", query)

    # A runtime error followed by a matching row must not leave a stale
    # failure status. A bad suffix must not publish the selected field.
    command = [*RUNNER, OUT / f"ojq-{ARCH}"]
    prefix = sample * 4
    for suffix in (b'{"user":true}' + sample, b'{"user":true}', sample[:-1],
                   sample.replace(b'true', b'trux')):
        fast, slow = (
            subprocess.run([*command, *flags, "-re", ".user | .name"], input=prefix + suffix,
                           capture_output=True, timeout=10)
            for flags in ([], ["--unbuffered"])
        )
        assert (fast.returncode, fast.stdout, fast.stderr) == (slow.returncode, slow.stdout, slow.stderr)
    print(f"{ARCH}: static pipelines, literal alternatives, array positions and fallback passed")


def test_numeric_projections():
    # Signed values, short and long integers, changing decimal scales and
    # normalized exponents all occur at both selected and skipped positions.
    tokens = [
        b"0", b"-0", b"-10.00", b"1234567", b"12345678", b"9007199254740993",
        b"12345678901234567890123456789", b"0.000001", b"0.0000001",
        b"-0.00000000", b"0.00000000", b"15.0230000", b"1.00e+6", b"-4.02E-12",
    ]
    rows = [
        b'{"scale":-7.10e+3,"item":{"v":' + v + b'},"n":' + tokens[-i-1] + b'}'
        for i, v in enumerate(tokens)
    ]
    rows.insert(0, b'{"scale":-1.23,"item":{"v":1},"n":-9.99}')
    rows.append(b'{"scale":-2.34,"item":{"v":31,"v":76},"n":5}')
    data = b"\n".join(rows * 160)
    for flags in ("-c", "-e", "-r", "-rc", "-je", "--raw-output0"):
        compare(data, flags, ".item.v")
    compare(data + b'{"item":{"v":false}}', "-re", ".item.v")
    compare(data + b'{"item":{"v":null}}', "-re", ".item.v")
    sample = b'{"x":-37.5,"y":7.81e-1234,"z":-14567890123456}'
    for split in range(1, len(sample), 3):
        page = b" " * (65536 - len(sample) - split) + sample * 3
        compare(page, "-r", ".x")
    # Unsupported spellings must fail in the full parser at exactly the
    # same offset. Keep only complete earlier results on the output stream.
    command = [*RUNNER, OUT / f"ojq-{ARCH}"]
    rejected = 0
    for token in (b"-", b"+3", b"00", b"-01", b"1.", b"1.e1", b"2E",
                  b"7e+", b"2.3e-", b"-1e++0", b"-.123", b"9\xfc", b"1\xe0\x80"):
        for target in (b"-37.5", b"7.81e-1234", b"-14567890123456"):
            stream = sample * 6 + sample.replace(target, token)
            slow = subprocess.run([*command, "--unbuffered", "-r", ".x"],
                                  input=stream, capture_output=True, timeout=10)
            fast = subprocess.run([*command, "-r", ".x"], input=stream, capture_output=True, timeout=10)
            assert slow.returncode == fast.returncode == 5, (token, target, slow, fast)
            assert slow.stdout == fast.stdout == b"-37.5\n" * 6, (token, target, slow, fast)
            assert slow.stderr == fast.stderr, (token, target, slow.stderr, fast.stderr)
            rejected += 1
    print(f"{ARCH}: packed numeric projections and {rejected} malformed-number comparisons passed")


def test_packed_comparisons():
    # Earlier duplicates and other booleans deliberately disagree with the
    # selected value. The last decoded key determines the comparison.
    def row(value):
        return (br'{"ok":false,"data":[{"n":42,"\u006e":' + value
                + br',"tail":"end"}],"more":true}')

    numbers = (b"42", b"0", b"41", b"43", b"9999999", b"10000000", b"-0.00",
               b"42.0", b"4.20e1", b"42.000000000000001", b"-4.2E-7",
               b"9007199254740992", b"9007199254740993", b"9223372036854775808")
    data = b"\r\n".join(map(row, numbers))
    for op in ("==", "!=", "<", ">", "<=", ">="):
        compare(data, "-re", f".data[0].n {op} 42")
        compare(data, "-ce", f'42 {op} .data[0]["n"]')
    for literal in ("0", "4.20e1", "42.00001", "9007199254740993", "9223372036854775808"):
        compare(data, "-e", f".data[0].n == {literal}")
    query = ".data[0].n == 42"
    mixed = b"".join(map(row, (b"null", b"false", b'"42"', b"[]", b"{}")))
    late = row(b"42")[:-1] + b',"data":[{"n":41}]}'
    for flags in (("-je",), ("--raw-output0", "-e"), ("-ce",)):
        compare(data * 100 + mixed + data + late, *flags, query)
    compare(b'[[1,2]][[1,3]][[1,3,2]][[]][[1,2]]' * 100, "-ce", ".[0][1] >= 3")
    # Split the selected number or a later field across an actual page.
    sample = row(b"42")
    other = row(b"4.3e+1")
    source = OUT / "split-comparison.jsonl"
    for cut in range(other.index(b"4.3"), len(other), 3):
        source.write_bytes(b" " * (65536 - len(sample) - cut) + sample + other + sample)
        compare(b"", "-re", query, str(source))

    # An invalid suffix, later field, or failed lookup must preserve the
    # previous outputs and diagnostics in order. Compare the full reader.
    command = [*RUNNER, OUT / f"ojq-{ARCH}"]
    prefix = sample + other + sample
    for tail in (row(b"01"), row(b"1e+"), row(b"2."), sample[:-1],
                 sample.replace(b"end", br"\uDC00"), other.replace(b"end", b"\xff"),
                 b"[]", b"[]" + sample, b"[]" + other):
        fast, slow = (
            subprocess.run([*command, *flags, "-re", query], input=prefix + tail,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
            for flags in ([], ["--unbuffered"])
        )
        assert fast.returncode == slow.returncode, (tail, fast, slow)
        assert fast.stdout == slow.stdout and fast.stdout.startswith(b"true\nfalse\ntrue\n"), (
            tail, fast, slow)
    print(f"{ARCH}: packed numeric comparisons, precision, page splits and recovery passed")


def test_packed_rejection():
    # Compare diagnostics after a successful batch with those from the same
    # isolated invalid record. The fast path must not emit its matching field.
    good = b'{"a":123,"x":"accepted","b":true,"c":"plain"}\n'
    invalid = [
        good.replace(b"123", x) for x in
        (b"00", b"012", b"1-", b"1e+", b"+12", b"\xc0\x80", b"9" * 12 + b".")
    ]
    invalid.extend(good.replace(b"true", v) for v in [b"tru", b"True", b"falsez", b"fals"])
    invalid.extend([
        good.replace(b'"c"', b'"z"')[:-2] + b",}",
        good.replace(b",", b";", 1),
        good.replace(b"plain", br"\ud804"),
        good.replace(b"accepted", br"\uDC00"),
        good.replace(b"accepted", b"\xc0\x80"),
        good.replace(b"accepted", b"\xff"),
        good.replace(b"plain", b"\xed\xa0\x80"),
        good.replace(b"plain", b"\x00"),
        good[:-2],
    ])
    for bad in invalid:
        slow = subprocess.run([*RUNNER, OUT / f"ojq-{ARCH}", "-r", ".x"], input=bad,
                              capture_output=True, timeout=10)
        assert slow.returncode == 5 and not slow.stdout, (bad, slow)
        message, offset = slow.stderr.decode().strip().rsplit(" ", 1)
        data = good * 5 + bad
        error = f"{message} {5 * len(good) + int(offset)}"
        assert execute("ojq", data, "-r", ".x", error=error) == b"accepted\n" * 5
        assert execute("ojq", data, "-c", ".x", error=error) == b'"accepted"\n' * 5
    print(f"{ARCH}: {len(invalid)} packed fallback diagnostics and partial-output checks passed")


if __name__ == "__main__":
    test_strings()
    test_numbers()
    test_page_tokens()
    test_reader()
    test_output()
    test_comparison()
    test_comparison_operands()
    test_direct_access()
    test_optional_access()
    test_field_arrays()
    test_ordering()
    test_packed_ordering()
    test_cli()
    test_cli_errors()
    test_filter_errors()
    test_broken_pipes()
    test_examples()
    test_expressions()
    test_string_operators()
    test_array_operators()
    test_assignments()
    test_builtin_arguments()
    test_scalar_dispatch()
    test_branches()
    test_strftime()
    test_strptime()
    test_arithmetic()
    test_reachable()
    test_pipe()
    test_gap_flush()
    test_packed()
    test_packed_rejection()
    test_literal_projections()
    test_static_projections()
    test_numeric_projections()
    test_packed_comparisons()
