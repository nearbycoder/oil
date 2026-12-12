"""Compare a framed-sensor executable with Python integers and struct encodings."""

import fcntl
import itertools
import os
import random
import select
import struct
import subprocess
import sys
import termios
import time

COMMAND = sys.argv[1:]
MIN, MAX = -(1 << 31), (1 << 31) - 1


def frame(payload):
    return struct.pack(">I", len(payload)) + payload


def request(sensor, start, movements):
    return frame(struct.pack(f"<Bi{len(movements)}h", sensor, start, *movements))


def reply(sensor, start, movements):
    positions = [start + d for d in itertools.accumulate(movements)]
    return frame(struct.pack(f">B{len(positions)}i", sensor, *positions))


def check(data, expected, error=""):
    p = subprocess.run(COMMAND, input=data, capture_output=True, timeout=15)
    if p.returncode != (1 if error else 0) or p.stderr != error.encode():
        raise AssertionError((data[-24:], p.returncode, p.stderr, error))
    if p.stdout != expected:
        pairs = itertools.zip_longest(p.stdout, expected)
        at = next(i for i, (x, y) in enumerate(pairs) if x != y)
        raise AssertionError(("wrong byte", at, p.stdout[at:at+16], expected[at:at+16]))


def valid():
    check(b"", b"")
    batches = [(7, -2, [5, -4, 256]), (1, MIN, [0, 32767]), (255, MAX, [0, -32768])]
    # Every valid batch length, including multi-byte lengths in both directions.
    rng = random.Random(205)
    for count in range(1, 129):
        steps = [rng.randint(-32768, 32767) for _ in range(count)]
        batches.append((count, rng.randint(-10**9, 10**9), steps))
    # Every signed 16-bit movement, with a new origin at each frame boundary.
    for start in range(-32768, 32768, 128):
        batches.append((42, -start, range(start, start + 128)))
    check(b"".join(request(*b) for b in batches), b"".join(reply(*b) for b in batches))


def invalid():
    # Prime both buffers with a maximum batch. Stale bytes cannot finish a new frame.
    batch = (255, -12345678, [-1, 32767] * 64)
    good, expected = request(*batch), reply(*batch)
    for cut in range(1, len(good)):
        part, end = ("header", 4) if cut < 4 else ("payload", len(good))
        check(good + good[:cut], expected, f"truncated {part}, missing bytes {end - cut}\n")
    for size in [*range(7), *range(8, 261, 2)]:
        check(good + frame(bytes(size)) + good, expected, f"invalid payload size {size}\n")
    for size in (262, 65536, 1 << 24, 1 << 31, 2**32 - 1):
        check(good + struct.pack(">I", size), expected, f"payload too large {size}\n")
    check(good + request(0, 0, [0]) + good, expected, "reserved sensor ID 0\n")
    for base, moves, step in [
        (MAX, [1, -1], 1), (MIN, [-1, 1], 1),
        (MAX - 1, [1, 1, -2], 2), (MIN + 1, [-1, -1, 2], 2),
        (MAX, [0] * 127 + [32767], 128), (MIN, [0] * 127 + [-32768], 128),
    ]:
        check(good + request(1, base, moves) + good, expected, f"position overflow at step {step}\n")


def short_reads():
    batch = (17, -123456, [-32768, 0, 32767, 256])
    data, expected = request(*batch), reply(*batch)
    with subprocess.Popen(COMMAND, stdin=-1, stdout=-1, stderr=-1, bufsize=0) as p:
        try:
            # Drain each byte before supplying another. This forces separate reads
            # even if the child was slow to start or the pipe could hold it all.
            deadline = time.monotonic() + 5
            for byte in data[:-1]:
                p.stdin.write(bytes([byte]))
                while fcntl.ioctl(p.stdin, termios.FIONREAD, bytes(4)) != bytes(4):
                    if time.monotonic() >= deadline or p.poll() is not None:
                        raise AssertionError("input stalled")
                    time.sleep(0.001)
                if select.select([p.stdout], [], [], 0)[0]:
                    raise AssertionError("output before the final movement")
            p.stdin.write(data[-1:])
            if not select.select([p.stdout], [], [], 5)[0] or p.stdout.read(len(expected)) != expected:
                raise AssertionError("missing reply while stdin still open")
            # Oversized frames must fail on the header alone, without waiting for EOF.
            p.stdin.write(struct.pack(">I", 262))
            if p.wait(timeout=5) != 1 or p.stdout.read() or p.stderr.read() != b"payload too large 262\n":
                raise AssertionError("oversized payload")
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
            p = subprocess.run(COMMAND, input=request(1, 0, [0]), stdout=full, stderr=-1, timeout=5)
            if (p.returncode, p.stderr) != (2, b"stdout error 28\n"):
                raise AssertionError(p)


if __name__ == "__main__":
    valid()
    invalid()
    short_reads()
    io_errors()
