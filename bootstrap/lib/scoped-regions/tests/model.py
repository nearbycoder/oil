"""Compare each probe reply with explicit byte sets and an independent buffer."""

import itertools
import struct
import subprocess
import sys
import tempfile

LIMIT = 6
MAX = 2**64 - 1


def requests():
    values = [*range(LIMIT + 2), MAX]
    for mode, width in ((0, 4), (1, 3)):
        for bounds in itertools.product(values, repeat=width):
            fields = bounds if mode == 0 else (*bounds, 0)
            status, _, _ = valid_ranges(mode, *fields)
            # The copy never runs if the ranges were rejected.
            for count in ([0] if status else values):
                yield (mode, *fields, count)


def valid_ranges(mode, a, n, b, m):
    if a + n > LIMIT:
        return 34, (), ()
    first = list(range(a, a + n))
    if mode == 1:
        if b > n:
            return 34, (), ()
        return 0, first[:b], first[b:]
    if b + m > LIMIT:
        return 34, (), ()
    second = list(range(b, b + m))
    if set(first).intersection(second):
        return 16, (), ()
    return 0, first, second


def model(mode, start, size, offset, length, count):
    status, a, b = valid_ranges(mode, start, size, offset, length)
    reply = bytearray([status])
    data = bytearray(range(1, LIMIT + 1))

    def snapshot():
        reply.extend(b"[" + data + b"]")

    def ok(value):
        reply.extend([0, value])

    def error(code):
        reply.extend([1, code])

    def put(view, i, value):
        if i >= len(view):
            error(34)
        else:
            data[view[i]] = value
            ok(value)

    if status:
        snapshot()
        return reply
    ok(len(a))
    ok(len(b))
    put(a, 0, 161)
    put(b, 0, 162)
    put(a, 1, 163)
    if count > min(len(a), len(b)):
        error(34)
    else:
        for i in range(count):
            data[b[i]] = data[a[i]]
        ok(count)
    for view in (a, b):
        if view:
            ok(data[view[0]])
        else:
            error(34)
    snapshot()

    # Both paths revoke all aliases. Only a reset discards the payload.
    if count % 2 == 0:
        data = bytearray(LIMIT)
    for _ in range(3):  # Old write, read and release after reacquisition.
        error(116)
    put(b, 0, 164)
    snapshot()
    return reply


def check(command):
    vectors = list(requests())
    # A regular file supplies one complete 48-byte record per probe read.
    with tempfile.TemporaryFile() as stream:
        for args in vectors:
            stream.write(struct.pack("<6Q", *args))
        stream.seek(0)
        run = subprocess.run(command, stdin=stream, capture_output=True, timeout=30)
    if run.returncode or run.stderr:
        raise AssertionError((command, run.returncode, run.stderr))
    pos = 0
    for args in vectors:
        expected = model(*args)
        actual = run.stdout[pos:pos + len(expected)]
        if actual != expected:
            raise AssertionError((args, actual.hex(), expected.hex()))
        pos += len(expected)
    if pos != len(run.stdout):
        raise AssertionError("unexpected trailing output")
    print(f"Matched {len(vectors)} runtime range and copy cases")


if __name__ == "__main__":
    check(sys.argv[1:])
