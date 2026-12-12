"""Exercise the Oil stream library on both Linux targets when possible."""

import os
import platform
import subprocess
import sys
from pathlib import Path

HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
SEED = f"../../seeds/oil-linux-{HOST}"


def builds(source, *libraries):
    inputs = [f"{name}.oil" for name in libraries] + [f"{source}.oil"]
    for target, key in (("x64", "QEMU_X86_64"), ("arm64", "QEMU_AARCH64")):
        binary = Path(sys.argv[1]) / f"{Path(source).stem}-{target}"
        subprocess.run([SEED, "build", *inputs, "-o", binary, "--target",
                        f"linux-{target}"], check=True, timeout=20)
        if target == HOST:
            yield [binary]
        elif os.environ.get(key):
            yield [os.environ[key], binary]


def run(cmd, *args, data=b"", output=b"", status=0, error=b"", **kwargs):
    if "stdin" not in kwargs:
        kwargs["input"] = data
    if "stdout" not in kwargs:
        kwargs["stdout"] = subprocess.PIPE
    got = subprocess.run([*cmd, *args], stderr=subprocess.PIPE, timeout=20, **kwargs)
    if (got.returncode, got.stdout, got.stderr) != (status, output, error):
        raise AssertionError((cmd, args, got.returncode, got.stderr,
                              (got.stdout or b"")[:100], (output or b"")[:100]))


def partial(cmd, data):
    # An open writer makes the second read fail deterministically with EAGAIN.
    r, w = os.pipe2(os.O_NONBLOCK)
    try:
        os.write(w, data)
        run(cmd, "again", stdin=r)
    finally:
        os.close(w)
        os.close(r)


for cmd in builds("tests/input", "page", "input", "tests/assert"):
    run(cmd, data=bytes(range(7)))
    partial(cmd, b"\x00\x01\xff")

for cmd in builds("tests/records", "page", "input", "records", "tests/assert"):
    partial(cmd, b"abc")
    for sep in (b"\0", b"\n", b"\xff", b"Q"):
        arg = sep.strip(b"\0")
        data = sep.join([b"", b"", b"12345678", b"abc", b"defgh", b"", b"last"])
        expected = b"*".join(str(len(part)).encode() + b"\n" + part
                              for part in data.split(sep))
        run(cmd, "whole", arg, data=data, output=expected)
        run(cmd, "whole", arg, data=b"12345678", output=b"8\n12345678")
        run(cmd, "whole", arg, data=sep, output=b"0\n*")
        run(cmd, "whole", arg)
        large = b"123456789" * 1000 + sep + sep + b"tail"
        for mode in ("one", "long"):
            run(cmd, mode, arg, data=large, output=large.replace(sep, b"*"))

for cmd in builds("tests/patterns", "page", "input", "patterns", "tests/assert"):
    partial(cmd, b"\x03abcab")
    for sep in (b"\0", b"\r\n", b"ababa", b"\xff\x00\xff", b"aaaaab", b"ababaca"):
        header = bytes([len(sep)]) + sep
        # Move every possible delimiter split across the input page.
        for i in range(len(sep)):
            lead = b"x" * (37 - len(header) - i)
            data = sep.join([lead, b"", sep[:-1] * 3 + b"q", b"z" * (37 - len(sep)),
                             b"", b"tail" + sep[:-1]])
            parts = data.split(sep)
            expected = b"*".join(str(len(part)).encode() + b"\n" + part
                                 for part in parts)
            run(cmd, data=header + data, output=expected)
        tail = b"xy" + (sep[:-1] or b"z")
        run(cmd, "limit", data=header + tail,
            output=str(len(tail)).encode() + b"\n" + tail)

print("streams passed")
