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


if __name__ == "__main__":
    test_strings()
    test_numbers()
