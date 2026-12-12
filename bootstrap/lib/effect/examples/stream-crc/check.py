"""Compare independent zlib CRCs and Linux input errors for a batch of paths."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zlib


def crc(data):
    return f"{zlib.crc32(data):08x}\n".encode()


def verify(args, expected, status=0, **kwargs):
    process = subprocess.run(
        [*sys.argv[1:], *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=10, **kwargs,
    )
    observed = (process.returncode, process.stdout, process.stderr)
    if observed != (status, expected, b""):
        raise AssertionError((args, observed, status, expected))


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    data = bytes(range(256)) * 513 + b"tail\x00\xff"
    paths = []
    checksums = []
    for size in (0, 1, 255, 256, 65535, 65536, 65537, len(data)):
        path = root / f"binary file {size}"
        path.write_bytes(data[:size])
        paths.append(path)
        checksums.append(crc(data[:size]))

    verify([], b"cbf43926\n", input=b"123456789")
    verify([], crc(data), input=data)
    verify(paths, b"".join(checksums), input=b"")
    verify(
        [paths[2], root / "missing", root, "-", paths[-1], "-", paths[3]],
        checksums[2] + b"error 2\nerror 21\n" + crc(data)
        + checksums[-1] + crc(b"") + checksums[3],
        1,
        input=data,
    )
    # Keep the pipe writer open without providing bytes. Nonblocking reads
    # must settle after bounded retries instead of spinning or returning EOF.
    read_fd, write_fd = os.pipe()
    try:
        os.set_blocking(read_fd, False)
        verify(["-", paths[1]], b"error 11\n" + checksums[1], 1, stdin=read_fd)
    finally:
        os.close(read_fd)
        os.close(write_fd)
