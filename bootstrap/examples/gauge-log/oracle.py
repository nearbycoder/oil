"""Check the Linux filter against whole lines and Python integers."""
import fcntl
from itertools import zip_longest
import os
import re
import select
import subprocess
import sys
import termios
import time

COMMAND = sys.argv[1:]
DEMO = b"17\n\n0\n?\n12x\n0042\n"
MAX = 2**64 - 1


def report(row):
    if not row:
        return b"missing\n"
    digits = re.match(rb"[0-9]{0,20}", row)[0]
    # Every prefix of 19 digits fits. Only the 20th can overflow.
    if digits and int(digits) > MAX:
        return b"invalid at byte 19\n"
    if len(digits) != len(row):
        return f"invalid at byte {len(digits)}\n".encode()
    return f"{int(row)}\n".encode()


def check(data):
    rows = data.split(b"\n")
    if not rows[-1]:
        rows.pop()
    expected = b"".join(map(report, rows))
    p = subprocess.run(COMMAND, input=data, capture_output=True, timeout=10)
    if (p.returncode, p.stderr) != (0, b""):
        raise AssertionError((p.returncode, p.stderr))
    if p.stdout != expected:
        pairs = zip_longest(p.stdout.splitlines(True), expected.splitlines(True))
        raise AssertionError(next((i, a, b) for i, (a, b) in enumerate(pairs) if a != b))


def bytewise():
    with subprocess.Popen(COMMAND, stdin=-1, stdout=-1, stderr=-1, bufsize=0) as p:
        try:
            deadline = time.monotonic() + 5
            for byte in DEMO + b"18446744073709551615\n":
                p.stdin.write(bytes([byte]))
                # Force a short read before the next byte enters the pipe.
                while fcntl.ioctl(p.stdin, termios.FIONREAD, bytes(4)) != bytes(4):
                    if p.poll() is not None or time.monotonic() >= deadline:
                        raise AssertionError("input stalled")
                    time.sleep(0.001)
            expected = b"17\nmissing\n0\ninvalid at byte 0\ninvalid at byte 2\n42\n18446744073709551615\n"
            for byte in expected:
                if not select.select([p.stdout], [], [], 5)[0] or p.stdout.read(1) != bytes([byte]):
                    raise AssertionError("wrong or missing output before EOF")
            p.stdin.close()
            if (p.wait(timeout=5), p.stdout.read(), p.stderr.read()) != (0, b"", b""):
                raise AssertionError("unexpected output or status at EOF")
        finally:
            if p.poll() is None:
                p.kill()


def io_errors():
    # EAGAIN after a complete row and a partial row must not act like EOF.
    reader, writer = os.pipe2(os.O_NONBLOCK)
    try:
        os.write(writer, b"0\n23")
        p = subprocess.run(COMMAND, stdin=reader, capture_output=True, timeout=5)
        if (p.returncode, p.stdout, p.stderr) != (2, b"0\n", b"stdin error 11\n"):
            raise AssertionError(p)
    finally:
        os.close(reader)
        os.close(writer)
    with open("/dev/full", "wb") as full:
        p = subprocess.run(COMMAND, input=DEMO, stdout=full, stderr=-1, timeout=5)
        if (p.returncode, p.stderr) != (2, b""):
            raise AssertionError(p)


if __name__ == "__main__":
    for data in (b"", b"\n\n", DEMO, b"0", b"00\n1x", b"1\r\n2\x003\n\n7"):
        check(data)
    check(b"\n".join(str(n + d).encode() for n in (2**63, MAX) for d in range(-10, 11)))
    check(b"\n".join(b"1" * i + bytes([c])
                    for i in range(21) for c in range(256)))
    check(b"0" * 20 + b"\n" + b"0" * 21 + b"\n7\n" + b"9" * 21)
    check(b"0" * 4085 + b"\n18446744073709551615\n" + b"x" * 16384 + b"\n\n0\n42")
    bytewise()
    io_errors()
