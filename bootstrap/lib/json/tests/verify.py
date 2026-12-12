"""Cross-build both targets and execute each available Linux ABI."""
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

TEMP = Path(sys.argv[1])
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
OIL = f"../../seeds/oil-linux-{HOST}"
EMULATORS = {"arm64": "QEMU_AARCH64", "x64": "QEMU_X86_64"}


def builds(name, *libraries):
    for cpu, key in EMULATORS.items():
        out = TEMP / f"{Path(name).stem}-{cpu}"
        sources = [f"{lib}.oil" for lib in (*libraries, name)]
        subprocess.run([OIL, "build", *sources, "-o", out, "--target", f"linux-{cpu}"],
                       check=True, timeout=30)
        if cpu == HOST:
            yield [out]
        elif os.environ.get(key):
            yield [os.environ[key], out]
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


strings()
print("JSON checks passed")
