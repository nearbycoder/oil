"""Exercise the Oil stream library on both Linux targets when possible."""

import fcntl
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

def batches(data):
    records = [raw + b"\0" for raw in data.split(b"\0")[:-1]]
    if data and not data.endswith(b"\0"):
        records.append(data.rsplit(b"\0", 1)[-1])
    groups = []
    for raw in records:
        if not groups or len(groups[-1]) == 3 or sum(map(len, groups[-1])) + len(raw) > 12:
            groups.append([])
        groups[-1].append(raw)
    result = bytearray()
    for group in groups:
        result.extend(f"{len(group)}\n".encode())
        for raw in group:
            result.extend(f"{len(raw)}\n".encode() + raw)
    return bytes(result)


for cmd in builds("tests/batch", "page", "input", "records", "batch", "tests/assert"):
    partial(cmd, b"a\0\0xy")
    for long_record in (b"A" * 12 + b"\0", b"A" * 13):
        run(cmd, "over", data=b"x\0" + long_record)
    mixed = b"".join(b"z" * ((i * 5) % 12) + b"\0" for i in range(100))
    for data in (b"", b"\0" * 20, mixed, mixed + b"x" * 12, b"y" * 12):
        run(cmd, data=data, output=batches(data))

for cmd in builds("tests/output", "page", "output", "tests/assert"):
    data = bytes(range(256))
    run(cmd, output=b"\xff" + data[:4] + b"\0" + data + data[3:8])
    with open("/dev/full", "wb") as full:
        run(cmd, "full", stdout=full, output=None)
    r, w = os.pipe2(os.O_NONBLOCK)
    try:
        # One-page pipes force short writes for larger direct transfers.
        capacity = fcntl.fcntl(w, fcntl.F_SETPIPE_SZ, 4096)
        run(cmd, "partial", stdout=w, output=None)
        assert os.read(r, 131072) == data * (capacity // 256)
    finally:
        os.close(w)
        os.close(r)

print("streams passed")
