"""Cross-build both targets and execute each available Linux ABI."""
import decimal
import json
import os
import platform
import random
import subprocess
import sys
from pathlib import Path

TEMP = Path(sys.argv[1])
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
OIL = f"../../seeds/oil-linux-{HOST}"
EMULATORS = {"arm64": "QEMU_AARCH64", "x64": "QEMU_X86_64"}
RUNNERS = {HOST: []}
for cpu, key in EMULATORS.items():
    if cpu != HOST and os.environ.get(key):
        RUNNERS[cpu] = [os.environ[key]]


def builds(name, *libraries):
    for cpu, key in EMULATORS.items():
        out = TEMP / f"{Path(name).stem}-{cpu}"
        sources = [f"{lib}.oil" for lib in (*libraries, name)]
        subprocess.run([OIL, "build", *sources, "-o", out, "--target", f"linux-{cpu}"],
                       check=True, timeout=30)
        # Cross-check compiler hosts once with the entire library linked.
        if name == "tests/builder":
            for host, prefix in RUNNERS.items():
                if host != HOST:
                    image = TEMP / f"other-{cpu}"
                    compiler = f"../../seeds/oil-linux-{host}"
                    subprocess.run([*prefix, compiler, "build", *sources, "-o", image,
                                    "--target", f"linux-{cpu}"], check=True, timeout=30)
                    if image.read_bytes() != out.read_bytes():
                        raise AssertionError(f"compiler hosts disagree for {cpu}")
        if cpu in RUNNERS:
            yield [*RUNNERS[cpu], out]
        else:
            print(f"Built {out.name}, set {key} to run")


def run(cmd, data=b"", output=b"", status=0, stderr=b""):
    got = subprocess.run(cmd, input=data, capture_output=True, timeout=10)
    if (got.returncode, got.stderr, got.stdout) != (status, stderr, output):
        raise AssertionError((cmd, data[:100], got.returncode, got.stderr, got.stdout[:100],
                              "expected", status, stderr, output[:100]))


def strings():
    boundary = [0, 1, 8, 9, 10, 12, 13, 31, 32, 34, 47, 92, 127, 128, 2047,
                2048, 55295, 57344, 65535, 65536, 0x10FFFF]
    raw = "".join(map(chr, boundary))
    valid = [b'""', br'"a\/b\\c\"d"', br'"\uD834\uDd1E\u0000"',
             json.dumps(raw).encode(), json.dumps(raw, ensure_ascii=False).encode(),
             json.dumps("☃🧄" * 4096).encode()]
    invalid = {b"": 0, b"x": 0, b'"': 1, b'"x': 2, b'"" ': 2, b'"a\0b"': 2,
               b'"a\n"': 2, br'"\q"': 2, br'"\u00x1"': 5, br'"\u123': 6,
               br'"\ud800"': 1, br'"\udfff"': 1, br'"\udbff\u00fc"': 1,
               br'"\ud800\udxx0"': 10, b'"\\': 2}
    for bad in (b"\x80", b"\xc0\x80", b"\xc1", b"\xdf", b"\xe0\x80\x80",
                b"\xed\xa0\x80", b"\xef\x80", b"\xf0\x8f\x80\x80",
                b"\xf4\x90\x80\x80", b"\xf5\x80\x80\x80", b"\xfe"):
        invalid[b'"ab' + bad + b'"'] = 3
    for cmd in builds("tests/strings", "strings", "tests/io"):
        for data in valid:
            run(cmd, data, json.loads(data).encode())
        for data, offset in invalid.items():
            run(cmd, data, f"{offset}\n".encode(), 3)


def tokens(value):
    if isinstance(value, list):
        return 1 + sum(map(tokens, value))
    if isinstance(value, dict):
        return 1 + len(value) + sum(map(tokens, value.values()))
    return 1


def parser():
    valid = [b"null", b"true", b"false", b"-0", b"-0.2e+08", b"2E-3", b"0.4",
             b'  "long\\\"x"  ', b"[]", b'{}', b'\n[ \t {}, 5, [true], "", false, null ]\r\n',
             b'{"a":[{"t":1}],"b":[[]]}', b"1e" + b"9" * 3000,
             b"\t" * 4096 + b'"' + b"z" * 100000 + b'"']
    invalid = {
        b"": (4, 0), b" \n": (4, 2), b"[": (4, 1), b"{": (7, 1),
        b"\vnull": (4, 0), b"\xef\xbb\xbf{}": (4, 0), b"null\0": (10, 4),
        b"nulk": (5, 3), b"fals": (5, 4), b"True": (4, 0), b"NaN": (4, 0),
        b"+1": (4, 0), b"--1": (6, 1), b"01": (6, 1), b"-01": (6, 2),
        b"1.": (6, 2), b"1e": (6, 2), b"-1.e": (6, 3), b"1E+ ": (6, 3),
        b"null false": (10, 5), b"[]]": (10, 2), b"[false}": (9, 6),
        b"[0,]": (4, 3), b"[0": (9, 2), b"[1 2]": (9, 3), b"{1:2}": (7, 1),
        b'{"x" 1}': (8, 5), b'{"a":}': (4, 5), b'{"x":1,}': (7, 7),
        b'{"x":1]': (9, 6), b'{"a": [ 3, "abc': (3, 15), br'["\uD800"]': (3, 2),
        b'{"a\x80"}': (3, 3), br'["x\q"]': (3, 4), b"[[]": (9, 3),
        b"[" * 4097: (12, 4096), b"[" + b"0," * 8191 + b"0]": (11, 16383),
    }
    for cmd in builds("tests/parse", "strings", "parse", "tests/io"):
        for data in valid:
            value = json.loads(data)
            kind = 3 if value is True else {
                type(None): 1, bool: 2, int: 4, float: 4, str: 5, list: 6, dict: 7
            }[type(value)]
            start = len(data) - len(data.lstrip())
            run(cmd, data, f"{tokens(value)}\n{kind}\n{start}\n{len(data.strip())}\n".encode())
        run(cmd, b"[" * 4096 + b"]" * 4096, b"4096\n6\n0\n8192\n")
        run(cmd, b"[" + b"0," * 8190 + b"0]", b"8192\n6\n0\n16383\n")
        for data, (code, offset) in invalid.items():
            run(cmd, data, f"{code}\n{offset}\n".encode())


TREE = ("strings", "parse", "navigation")


def navigation():
    data = (br'{"\u0069tems":[{},{"name":"\u00e9\n\ud83d\ude42\u0000"},[[],1],true],'
            br'"":null,"dup":1,"d\u0075p":{},"\u0000":2,"\ud83d\ude42":0,"end":false}')
    for cmd in builds("tests/navigation", *TREE, "tests/io"):
        run(cmd, data, "é\n🙂\0".encode())
    for cmd in builds("examples/select", *TREE):
        run(cmd + ["a", "b"], b'{"a":{"b": [ 1.2e+2, true ] }}', b"[ 1.2e+2, true ]\n")
        run(cmd + ["a", "b"], b'{"a":{"b": null }}', b"null\n")
        run(cmd + ["a"], b'{"a":1,"a":2}', b"", 2, b"JSON selection or I/O error 16\n")
        run(cmd + ["x"], b"{}", b"", 2, b"JSON selection or I/O error 15\n")
        run(cmd, b"[0,]", b"", 2, b"JSON parse failed at byte 3\n")
        run(cmd, b"0" + b" " * 1048575, b"0\n")
        run(cmd, b"0" + b" " * 1048576, b"", 2, b"JSON input exceeds bytes 1048576\n")
        run(cmd + ["x" * 4097], b"{}", b"", 2, b"JSON selection or I/O error 1\n")


def values():
    samples = ["0", "-0", "-0.0e-109", "17.00", "-91.20", "0.001", "9.11E+2",
               "9223372036854775807", "9223372036854775808", "18446744073709551615",
               "-18446744073709551615", "18446744073709551616", "1.8446744073709551615",
               "184467440737095516150e-1", "1.000000000000000000001", "0.00001e+5",
               "100000000000000000000", "33.333e100", "32e-100", "1002300e-2"]
    rng = random.Random(9175)
    for _ in range(512):
        a = rng.randrange(10 ** rng.randrange(1, 21))
        b = rng.randrange(10 ** rng.randrange(1, 9))
        exp = rng.randrange(-32, 32)
        samples.append(f"{rng.choice(['', '-'])}{a}.{b}e{exp:+d}")
    expected = []
    with decimal.localcontext() as ctx:
        ctx.prec = 256
        for name in samples:
            d = decimal.Decimal(name)
            for scale in (None, 0, 2, 19):
                v = d.scaleb(scale or 0)
                if v != int(v):
                    expected.extend([17, 0])
                elif abs(v) > 2**64 - 1:
                    expected.extend([18, 0])
                elif scale is not None:
                    expected.extend([int(v.is_signed()), abs(int(v))])
                elif v < 0:
                    expected.extend([19, 0])
                elif v > 2**63 - 1:
                    expected.extend([18, 0])
                else:
                    expected.extend([0, int(v)])
    for mantissa, result in (("1e", [18, 0] * 4), ("1e-", [17, 0] * 4),
                             ("-0e", [0, 0] + [1, 0] * 3)):
        samples.append(mantissa + "9" * 4096)
        expected.extend(result)
    data = ("[false,true," + ",".join(samples) + "]").encode()
    for cmd in builds("tests/values", "strings", "parse", "values", "tests/io"):
        run(cmd, data, "".join(f"{n}\n" for n in expected).encode())


def writing():
    raw = ["", "/\\\n\"\r\t", "".join(map(chr, range(256))), "\U0010ffff🙂中文\0",
           ("mix /雪 \r\n" + chr(1)) * 1024]
    for cmd in builds("tests/quote", "strings", "quote", "tests/io"):
        for name in raw:
            data = name.encode()
            run(cmd, data, json.dumps(name, ensure_ascii=False).encode() + data)
        for bad in (b"\x80", b"\xf0", b"\xed\xa0\x80", b"\xc0\x80"):
            run(cmd, b"abc" + bad, b"3\n", 3)
    objects = [None, {}, [], [{"empty": [], "other": {}, "x": [1, 2, 3]}],
               {"\\\": [ ]": [True, False, "ä  / , { }", -120, "line\n"]}]
    for cmd in builds("tests/format", "strings", "parse", "quote", "format", "tests/io"):
        for value in objects:
            data = json.dumps(value, ensure_ascii=False, indent=4)
            expected = [json.dumps(value, ensure_ascii=False, separators=(",", ":"))]
            expected += [json.dumps(value, ensure_ascii=False, indent=i) for i in (2, 8)]
            run(cmd, data.encode(), ("\n".join(expected) + "\n").encode())
        # Lexemes, duplicate names and order must survive, including escape spelling.
        special = br'{"n":-0.20E+002,"n":" \u00e9 \/ "}'
        output = special + b"\n"
        for width in (2, 8):
            pad = b" " * width
            output += (b"{\n" + pad + b'"n": -0.20E+002,\n' + pad +
                       br'"n": " \u00e9 \/ "' + b"\n}\n")
        run(cmd, special, output)
        deep = b"[" * 5000 + b"]" * 5000
        run(cmd, deep, deep + b"\noversize\noversize\n")


def builder():
    writer = ("strings", "quote", "builder")
    for cmd in builds("examples/arguments", *writer):
        for args in ([], ["", "\n", "é🙂", '\\"'], ["word"] * 50):
            obj = {"count": len(args), "items": args}
            want = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
            run(cmd + args, output=want.encode())
        run(cmd + ["x" * 4097], b"", b"", 2, b"JSON argument writer error 1\n")
        run(cmd + [b"a\x80"], b"", b"", 2, b"JSON argument writer error 3\n")
    numbers = []
    magnitudes = [n for i in range(20) for n in (1 - 10**i, 10**i)] + [2**64 - 1]
    magnitudes[0] = "-0"
    for scale in range(20):
        for n in magnitudes:
            numbers.append(format(decimal.Decimal(n).scaleb(-scale), f".{scale}f"))
    for cmd in builds("tests/decimal", *writer, "tests/io"):
        run(cmd, output=("[" + ",".join(numbers) + "]").encode())
    libraries = (*TREE, "values", "quote", "format", "builder", "tests/io")
    for cmd in builds("tests/builder", *libraries):
        for price, fixed in (("1234e-2", "12.34"), ("-0", "-0.00"), ("-100", "-100.00"),
                             ("184467440737095516.15", "184467440737095516.15"),
                             ("0.01", "0.01")):
            name = 'u\0se"r雪\n'
            quoted = json.dumps(name, ensure_ascii=False)
            data = '{"name":' + json.dumps(name) + ',"price":' + price + "}"
            want = ('{"price":' + fixed + ',"name":' + quoted + ',' + quoted
                    + ':[true,false,null,18446744073709551615,0.0000000000000000001,'
                    + '-1.8446744073709551615,{},[],"é🙂"]}')
            run(cmd, data.encode(), want.encode())


strings()
parser()
navigation()
values()
writing()
builder()
print("JSON checks passed on", ", ".join(RUNNERS))
