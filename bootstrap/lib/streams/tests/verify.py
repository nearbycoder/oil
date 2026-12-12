"""Exercise the Oil stream library on both Linux targets when possible."""

import fcntl
import os
import platform
import random
import struct
import subprocess
import sys
from pathlib import Path

HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for cpu, key in (("x64", "QEMU_X86_64"), ("arm64", "QEMU_AARCH64")):
    if cpu != HOST and os.environ.get(key):
        RUNNERS[cpu] = [os.environ[key]]


def builds(source, *libraries):
    inputs = [f"{name}.oil" for name in libraries] + [f"{source}.oil"]
    for target in ("x64", "arm64"):
        images = {}
        for host, prefix in RUNNERS.items():
            compiler = f"../../seeds/oil-linux-{host}"
            binary = Path(sys.argv[1]) / f"{Path(source).stem}-{host}-{target}"
            subprocess.run([*prefix, compiler, "build", *inputs, "-o", binary, "--target",
                            f"linux-{target}"], check=True, timeout=20)
            images[host] = binary
            if binary.read_bytes() != images[HOST].read_bytes():
                raise AssertionError((source, host, target, "different compiler output"))
        if target in RUNNERS:
            yield [*RUNNERS[target], images[HOST]]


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


def frame(data):
    return struct.pack(">I", len(data)) + data


def split_records(data, sep):
    parts = data.split(sep)
    encoded = [f"{len(part)}\n".encode() + part + b"*" for part in parts[:-1]]
    if parts[-1]:
        encoded.append(f"{len(parts[-1])}\n".encode() + parts[-1])
    return b"".join(encoded)


def main():
    for cmd in builds("tests/bulk", "bulk", "tests/assert"):
        run(cmd, data=bytes([0, 1, 255]))
        partial(cmd, bytes([0, 1, 255]))

    for cmd in builds("tests/input", "page", "input", "tests/assert"):
        run(cmd, data=bytes(range(7)))
        partial(cmd, b"\x00\x01\xff")

    for cmd in builds("tests/records", "page", "input", "records", "tests/assert"):
        partial(cmd, b"abc")
        for sep in (b"\0", b"\n", b"\xff", b"Q"):
            arg = sep.strip(b"\0")
            data = sep.join([b"", b"", b"12345678", b"abc", b"defgh", b"", b"last"])
            run(cmd, "whole", arg, data=data, output=split_records(data, sep))
            run(cmd, "whole", arg, data=b"12345678", output=b"8\n12345678")
            run(cmd, "whole", arg, data=sep, output=b"0\n*")
            run(cmd, "whole", arg)
            large = b"123456789" * 1000 + sep + sep + b"tail"
            for mode in ("one", "long"):
                run(cmd, mode, arg, data=large, output=large.replace(sep, b"*"))

    for cmd in builds("tests/patterns", "page", "input", "patterns", "tests/assert"):
        partial(cmd, b"\x03abcab")
        rng = random.Random(635)
        for width in range(1, 17):
            sep = bytes(rng.choices(range(3), k=width))
            records = [bytes(rng.choices(range(3), k=rng.randrange(10))) for _ in range(25)]
            data = sep.join(records)
            run(cmd, data=bytes([width]) + sep + data, output=split_records(data, sep))
        for sep in (b"\0", b"\r\n", b"ababa", b"\xff\x00\xff", b"aaaaab", b"ababaca"):
            header = bytes([len(sep)]) + sep
            # Move every possible delimiter split across the input page.
            for i in range(len(sep)):
                lead = b"x" * (37 - len(header) - i)
                data = sep.join([lead, b"", sep[:-1] * 3 + b"q", b"z" * (37 - len(sep)),
                                 b"", b"tail" + sep[:-1]])
                run(cmd, data=header + data, output=split_records(data, sep))
            tail = b"xy" + (sep[:-1] or b"z")
            run(cmd, "limit", data=header + tail,
                output=str(len(tail)).encode() + b"\n" + tail)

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
            if os.read(r, 131072) != data * (capacity // 256):
                raise AssertionError("unexpected partial write")
        finally:
            os.close(w)
            os.close(r)

    for cmd in builds("tests/frames", "page", "input", "output", "frames", "tests/assert"):
        wire = frame(bytes(range(12)))
        partial(cmd, wire[:6])
        for i in range(1, len(wire)):
            run(cmd, "truncated", data=wire[:i], output=wire[:i])
        run(cmd, "large", data=b"\xff" * 4, output=b"\xff" * 4)
        run(cmd, data=frame(b"") + wire, output=frame(b"") + wire)

    sources = ("page", "input", "output", "frames", "examples/io")
    paths = [b"one", b"", b"two\nthree", b"\xff"] * 100
    paths.extend(b"x" * n for n in (255, 256, 257, 4095, 4096, 4097, 65535, 65536))
    paths.append(b"end")
    packed = b"".join(map(frame, paths))
    plain = b"\0".join(paths)
    for cmd in builds("examples/pack", *sources, "records", "batch"):
        run(cmd)
        run(cmd, data=plain, output=packed)
        run(cmd, data=plain + b"\0", output=packed)
        for term in (b"", b"\0"):
            run(cmd, data=b"ok\0" + b"x" * 65537 + term, output=frame(b"ok"), status=2,
                error=b"record too large at byte 3\n")

    for cmd in builds("examples/unpack", *sources):
        run(cmd)
        run(cmd, data=packed, output=plain + b"\0")
        for tail, message in ((b"\x01", b"truncated frame at byte 6\n"),
                              (frame(b"abcd")[:-1], b"truncated frame at byte 6\n"),
                              (frame(b"x\0y"), b"NUL in path at byte 11\n"),
                              (frame(b"x" * 65537), b"record too large at byte 6\n")):
            run(cmd, data=frame(b"ok") + tail, output=b"ok\0", status=2, error=message)

    print("streams passed on", ", ".join(RUNNERS))


if __name__ == "__main__":
    main()
