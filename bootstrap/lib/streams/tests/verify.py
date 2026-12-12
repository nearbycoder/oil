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

print("streams passed")
