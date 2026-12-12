"""Compare the Linux filter with Python byte counts, including both output streams."""
from collections import Counter
import fcntl
import os
import random
import subprocess
import sys
import termios
import time

COMMAND = sys.argv[1:]


def expected(data):
    for offset, event in enumerate(data):
        if event >= 8:
            return 1, b"", f"invalid event ID {event} at byte {offset}\n".encode()
    counts = Counter(data)
    rows = "".join(f"{i} {counts[i]}\n" for i in range(8))
    return 0, (rows + f"total {len(data)}\n").encode(), b""


def compare(data, actual):
    want = expected(data)
    if actual != want:
        raise AssertionError((len(data), data[-16:], actual, want))


def streams():
    yield b""
    for event in range(256):
        yield bytes([event])
    yield b"".join(bytes([i]) * (i + 1) for i in range(8))
    yield b"\x07" * 65537
    rng = random.Random(132)
    data = bytes(rng.randrange(8) for _ in range(131073))
    for size in (4095, 4096, 4097, 8192, len(data)):
        yield data[:size]
        yield data[:size] + b"\x08\x00\xff"


def bytewise(data):
    with subprocess.Popen(COMMAND, stdin=-1, stdout=-1, stderr=-1, bufsize=0) as p:
        try:
            deadline = time.monotonic() + 5
            for event in data:
                p.stdin.write(bytes([event]))
                # Wait for the reader to drain this byte before supplying the next.
                while fcntl.ioctl(p.stdin, termios.FIONREAD, bytes(4)) != bytes(4):
                    if time.monotonic() >= deadline:
                        raise AssertionError("input stalled")
                    time.sleep(0.001)
            # On a bad ID the filter must stop even while the writer is open.
            if data[-1] < 8:
                p.stdin.close()
            compare(data, (p.wait(timeout=5), p.stdout.read(), p.stderr.read()))
        finally:
            if p.poll() is None:
                p.kill()


def io_errors():
    directory = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
    try:
        p = subprocess.run(COMMAND, stdin=directory, capture_output=True, timeout=5)
        if (p.returncode, p.stdout, p.stderr) != (2, b"", b"stdin error 21\n"):
            raise AssertionError(p)
    finally:
        os.close(directory)
    if os.path.exists("/dev/full"):
        with open("/dev/full", "wb") as full:
            p = subprocess.run(COMMAND, input=b"\x05", stdout=full, stderr=-1, timeout=5)
            if (p.returncode, p.stderr) != (2, b""):
                raise AssertionError(p)


if __name__ == "__main__":
    for count, data in enumerate(streams(), 1):
        p = subprocess.run(COMMAND, input=data, capture_output=True, timeout=10)
        compare(data, (p.returncode, p.stdout, p.stderr))
    prefix = bytes([7, 0, 6, 2, 7, 4, 1, 5, 7, 0, 3])
    bytewise(prefix)
    bytewise(prefix + b"\xfe")
    io_errors()
    print(f"Checked {count} streams, two bytewise pipes and I/O failures")
