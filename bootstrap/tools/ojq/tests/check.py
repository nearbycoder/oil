"""Exercise freestanding Oil binaries on byte streams, including embedded NUL."""
import json
import os
import random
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
    assert run.returncode == (2 if error else 0), (args, data[:80], run)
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


if __name__ == "__main__":
    test_strings()
    test_numbers()
    test_reader()
    test_output()
