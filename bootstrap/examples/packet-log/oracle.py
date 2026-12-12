"""Exercise the binary filter with Python integers and network-order structs."""

import fcntl
import os
import random
import select
import struct
import subprocess
import sys
import termios
import time

COMMAND = sys.argv[1:]
PACKET = struct.Struct(">BHi")
REPLY = struct.Struct(">BBBHiHi")
MIN, MAX = -(1 << 31), (1 << 31) - 1


def capture(batches):
    data = bytearray([len(batches)])
    for batch in batches:
        data.append(len(batch))
        for packet in batch:
            data.extend(PACKET.pack(*packet))
    return bytes(data)


def journal(batches):
    """Commit a dictionary of (sequence, total) pairs only at a clean batch end."""
    log = {}
    replies = bytearray()
    for batch in batches:
        pending = log.copy()
        for source, sequence, delta in batch:
            if source not in (0, 1):
                status = 1
                break
            last, offset = pending.get(source, (-1, 0))
            if sequence <= last:
                status = 2
                break
            if not MIN <= offset + delta <= MAX:
                status = 3
                break
            pending[source] = (sequence, offset + delta)
        else:
            status, source = 0, 0
            log = pending
        mask = sum(1 << i for i in log)
        replies.extend(REPLY.pack(status, source, mask, *log.get(0, (0, 0)), *log.get(1, (0, 0))))
    return bytes(replies)


def check(data, expected, error=b""):
    p = subprocess.run(COMMAND, input=data, capture_output=True, timeout=15)
    if (p.returncode, p.stderr) != (1 if error else 0, error):
        raise AssertionError((p.returncode, p.stderr, error))
    if p.stdout != expected:
        at = next((i for i, (a, b) in enumerate(zip(p.stdout, expected)) if a != b),
                  min(len(p.stdout), len(expected)))
        row = at // REPLY.size * REPLY.size
        end = row + REPLY.size
        raise AssertionError(("byte", at, p.stdout[row:end].hex(), expected[row:end].hex()))


def transitions():
    check(b"", b"")
    # Empty capture, empty batch, zero present, both signs, duplicate after
    # a tentative update, then retry that very same sequence number.
    cases = [
        [], [[]],
        [[(0, 0, 0)], [(1, 9, -20), (0, 1, 5)], [(1, 10, 100), (0, 1, 1)], [(1, 10, 4)]],
        [[(1, 0, 0)], [(1, 0, 9)], [(0, 3, 7), (2, 1, 1)], [], [(1, 1, -10), (1, 2, 20)]],
        [[(0, 0, MIN), (1, 0, MAX)], [(1, 1, -5), (0, 1, -1)], [(0, 1, 5), (1, 1, 1)],
         [(1, 0, MAX)], [(0, 1, MAX), (1, 1, MIN)], [(0, 65535, 1)], [(0, 0, 1)], []],
        # The first error wins, even if later packets would repair the sum.
        [[(0, 4, 12), (0, 3, -12), (9, 1, 1)], [(1, 1, MIN), (1, 2, -1), (1, 3, 1)], []],
    ]
    cases.extend([[(0, 0, 1)], [(1, 0, 2), (source, 1, -3)], []] for source in range(256))
    check(b"".join(map(capture, cases)), b"".join(map(journal, cases)))


def limits():
    # All nonzero batch lengths in one maximum-count capture, crossing byte
    # boundaries in the sequence numbers and the signed running totals.
    rng = random.Random(42)
    sequence = iter(range(65536))
    batches = [[(rng.randrange(2), next(sequence), rng.randint(-65536, 65536))
                for _ in range(n)] for n in range(1, 256)]
    check(capture(batches), journal(batches))

    # Fail at every position in a full batch. A partial commit would also
    # turn the first packet of the next batch into a stale update.
    full = [(i % 2, i, (-1)**i * (i + 1)) for i in range(255)]
    broken = [full[:i] + [(255, i, 0)] + full[i+1:] for i in range(255)]
    check(capture(broken), journal(broken))


def truncation():
    batches = [[(0, 1, 5), (1, 3, -7)], [], [(0, 2, 123)]]
    data = capture(batches)
    start = 1
    for index, batch in enumerate(batches):
        expected = journal(batches[:index])
        check(data[:start], expected, b"truncated capture, missing bytes 1\n")
        end = start + 1 + len(batch) * PACKET.size
        for cut in range(start + 1, end):
            check(data[:cut], expected, f"truncated capture, missing bytes {end - cut}\n".encode())
        start = end


def short_reads():
    batches = [[(0, 5, -100), (1, 1, 256), (0, 6, 1)]]
    data = capture(batches)
    with subprocess.Popen(COMMAND, stdin=-1, stdout=-1, stderr=-1, bufsize=0) as p:
        try:
            # Wait for the child to consume each byte before supplying the next.
            deadline = time.monotonic() + 5
            for byte in data[:-1]:
                p.stdin.write(bytes([byte]))
                while fcntl.ioctl(p.stdin, termios.FIONREAD, bytes(4)) != bytes(4):
                    if p.poll() is not None or time.monotonic() >= deadline:
                        raise AssertionError("stalled during split input")
                    time.sleep(0.001)
                if select.select([p.stdout], [], [], 0)[0]:
                    raise AssertionError("snapshot before last packet")
            p.stdin.write(data[-1:])
            if not select.select([p.stdout], [], [], 5)[0] or p.stdout.read(REPLY.size) != journal(batches):
                raise AssertionError("missing reply with stdin still open")
            p.stdin.close()
            if p.wait(timeout=5) or p.stdout.read() or p.stderr.read():
                raise AssertionError("unexpected output or status at EOF")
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
            p = subprocess.run(COMMAND, input=capture([[]]), stdout=full, stderr=-1, timeout=5)
            if (p.returncode, p.stderr) != (2, b"stdout error 28\n"):
                raise AssertionError(p)


if __name__ == "__main__":
    transitions()
    limits()
    truncation()
    short_reads()
    io_errors()
