"""Recompute each report from a time-indexed history of measurements."""
import fcntl
import itertools
import os
import select
import struct
import subprocess
import sys
import termios
import time

COMMAND = sys.argv[1:]
PACKET = struct.Struct("<QBB")
MAX = 2**64 - 1
DEMO = [(0, 255, 255), (1, 0, 0), (2, 95, 255), (3, 255, 1),
        (5, 255, 255), (6, 0, 0), (9, 255, 255)]


def reports(rows):
    loads, flags = {}, {}
    output = bytearray()
    for t, load, flag in rows:
        if load != 255:
            loads[t] = load
        if flag != 255:
            flags[t] = bool(flag)
        seconds = range(t - 2, t + 1)
        peak = max((loads[s] for s in seconds if s in loads), default="-")
        known = [flags[s] for s in seconds if s in flags]
        state = str(any(known)).lower() if known else "-"
        output.extend(f"{t} {peak} {state}\n".encode())
    return bytes(output)


def check(rows, tail=b"", error=""):
    data = b"".join(PACKET.pack(*r) for r in rows) + tail
    p = subprocess.run(COMMAND, input=data, capture_output=True, timeout=10)
    if (p.returncode, p.stderr) != (int(bool(error)), error.encode()):
        raise AssertionError((data[-30:], p.returncode, p.stderr, error))
    expected = reports(rows)
    if p.stdout != expected:
        pairs = itertools.zip_longest(p.stdout.splitlines(True), expected.splitlines(True))
        raise AssertionError(next((i, a, b) for i, (a, b) in enumerate(pairs) if a != b))


def streams():
    check([])
    check(DEMO)
    check([(2**63 - 1, 92, 1), (2**63, 0, 0), (MAX, 255, 255)])
    check([(MAX - 2, 100, 0), (MAX - 1, 0, 1), (MAX, 255, 255)])
    # Exercise every three-packet combination of absent, zero/false and high/true.
    values = list(itertools.product((255, 0, 100), (255, 0, 1)))
    check([(5 * i + j, *pair) for i, group in enumerate(itertools.product(values, repeat=3))
           for j, pair in enumerate(group)])
    check([(2**63 + 2 * i, i, i % 2) for i in range(101)])

    next_packet = PACKET.pack(10, 0, 0)
    for cut in range(1, PACKET.size):
        check(DEMO, next_packet[:cut], f"truncated packet, missing bytes {PACKET.size - cut}\n")
    for value in range(101, 255):
        check(DEMO, PACKET.pack(10, value, 0) + next_packet, f"invalid load {value}\n")
    for value in range(2, 255):
        check(DEMO, PACKET.pack(10, 0, value) + next_packet, f"invalid throttle flag {value}\n")
    for last, stale in [(0, 0), (9, 3), (MAX, MAX), (MAX, 0)]:
        check([(last, 255, 255)], PACKET.pack(stale, 0, 0) + next_packet, f"stale second {stale}\n")
    check(DEMO, PACKET.pack(9, 101, 2), "stale second 9\n")
    check(DEMO, PACKET.pack(10, 101, 2), "invalid load 101\n")


def live_pipe():
    with subprocess.Popen(COMMAND, stdin=-1, stdout=-1, stderr=-1, bufsize=0) as p:
        try:
            deadline = time.monotonic() + 5
            for row, line in zip(DEMO, reports(DEMO).splitlines(True)):
                # Wait for each byte to leave the pipe before supplying the next.
                for i, byte in enumerate(PACKET.pack(*row), 1):
                    p.stdin.write(bytes([byte]))
                    while fcntl.ioctl(p.stdin, termios.FIONREAD, bytes(4)) != bytes(4):
                        if time.monotonic() >= deadline or p.poll() is not None:
                            raise AssertionError("input stalled")
                        time.sleep(0.001)
                    if i < PACKET.size and select.select([p.stdout], [], [], 0)[0]:
                        raise AssertionError("output for an incomplete packet")
                for byte in line:
                    if not select.select([p.stdout], [], [], 5)[0] or p.stdout.read(1) != bytes([byte]):
                        raise AssertionError(("expected before EOF", line))
            p.stdin.write(PACKET.pack(9, 0, 0))
            if (p.wait(timeout=5), p.stdout.read(), p.stderr.read()) != (1, b"", b"stale second 9\n"):
                raise AssertionError("duplicate must stop the stream before EOF")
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
            p = subprocess.run(COMMAND, input=bytes(10), stdout=full, stderr=-1, timeout=5)
            if (p.returncode, p.stderr) != (2, b""):
                raise AssertionError(p)


if __name__ == "__main__":
    streams()
    live_pipe()
    io_errors()
