"""Independent decimal and wire vectors for io_probe.oil."""
import random
import struct
import subprocess
import sys


PARSE, FORMAT, PRINT, LOAD_LE, LOAD_BE, STORE_LE, STORE_BE = range(1, 8)
HEADER = struct.Struct("<7Q")
CELLS = 1 << 22
PACKED = CELLS * 8
BASE = CELLS - 24
OUT = CELLS - 1
MAX = (1 << 64) - 1


def vector(op, width, x=0, start=0, cap=0, out=OUT, raw=b"", *,
           ok=0, error=0, write=None, printed=b""):
    request = HEADER.pack(op, width, x, start, cap, out, len(raw)) + raw
    arena = bytearray(b"\xa5" * 192)
    base = 0 if out == 0 else BASE * 8
    if op in (LOAD_LE, LOAD_BE) and raw:
        pos = start - base
        assert 0 <= pos <= len(arena) - len(raw)
        arena[pos:pos + len(raw)] = raw
    if write is not None:
        address, data = write
        pos = address - base
        assert 0 <= pos <= len(arena) - len(data) and not error
        arena[pos:pos + len(data)] = data
    assert len(arena) == 192
    response = printed + struct.pack("<QQ", bool(error), error or ok) + arena
    return request, response


def numbers(width):
    if width == 8:
        return range(-128, 128)
    limit = 1 << (width - 1)
    rng = random.Random(0xB17 + width)
    values = {rng.randrange(-limit, limit) for _ in range(256)}
    # Decimal length transitions and sign/byte boundaries on both sides.
    for base in (10, 256):
        power = 1
        while power < limit:
            for delta in (-1, 0, 1):
                values.update((power + delta, -power - delta))
            power *= base
    values.update((-limit, -limit + 1, limit - 2, limit - 1))
    return sorted(values)


def decimal(width, value):
    bits = value % (1 << width)
    text = str(value).encode()
    length = len(text)
    padded = (b"-" if value < 0 else b"+") + b"000" + str(abs(value)).encode()
    for raw in (text, padded):
        yield vector(PARSE, width, raw=raw, ok=OUT, write=(OUT * 8, struct.pack("<Q", bits)))
    digits = b"".join(struct.pack("<Q", digit) for digit in text)
    for start, cap in ((CELLS - length, length), (BASE + 1, length + 2)):
        yield vector(FORMAT, width, bits, start, cap, ok=length, write=(start * 8, digits))
    yield vector(FORMAT, width, bits, BASE + 1, length - 1, error=6)
    yield vector(PRINT, width, bits, ok=length, printed=text + b"\n")


def decimal_edges(width):
    limit = 1 << (width - 1)
    for raw in (b"-0", b"-0000", b"0" * 1024):
        yield vector(PARSE, width, raw=raw, ok=OUT, write=(OUT * 8, bytes(8)))
    for raw in (b"", b"+", b"-", b"++1", b"--1", b"+-0", b"-+0", b" 2", b"2 ",
                b"2\n", b"0x10", b"1_2", b".0", b"1e3", "４".encode(), "−1".encode(),
                b"1x" + b"9" * 80):
        yield vector(PARSE, width, raw=raw, error=5)
    # Bootstrap bytes exclude NUL. Every other nondigit at an interior
    # position must be rejected, even for non-UTF-8 input.
    for byte in range(1, 256):
        if not 48 <= byte <= 57:
            yield vector(PARSE, width, raw=b"1" + bytes([byte]) + b"2", error=5)
    for value in (limit, limit + 1, -limit - 1, -limit - 2, 1 << 64, -(1 << 64)):
        for suffix in (b"", b"x"):
            yield vector(PARSE, width, raw=str(value).encode() + suffix, error=2)
    for out in (CELLS, MAX):
        for raw in (b"1", b"?", b"9" * 40):
            yield vector(PARSE, width, out=out, raw=raw, error=6)
    for start, cap in ((OUT, 2), (CELLS, 1), (MAX, 2), (BASE, MAX)):
        yield vector(FORMAT, width, 1, start, cap, error=6)


def wire(width, value, index):
    size = width // 8
    bits = value % (1 << width)
    for order, load, store in (("little", LOAD_LE, STORE_LE), ("big", LOAD_BE, STORE_BE)):
        raw = value.to_bytes(size, order, signed=True)
        # An exact fit at the workspace limit and all eight alignments in
        # the interior. The second load overwrites part of its own input.
        pos = (BASE + 1) * 8 + index % 8
        for start, cap, out in ((PACKED - size, size, BASE + 1), (pos, size + 4, pos // 8)):
            yield vector(store, width, bits, start, cap, ok=size, write=(start, raw))
            yield vector(load, width, start=start, cap=cap, out=out, raw=raw,
                         ok=out, write=(out * 8, struct.pack("<Q", bits)))


def wire_edges(width):
    size = width // 8
    pos = BASE * 8 + 11
    invalid = [(pos, cap) for cap in range(size)]
    invalid.extend(((PACKED - size, size + 1), (PACKED - size + 1, size),
                    (PACKED, size), (MAX, size), (pos, MAX)))
    for start, cap in invalid:
        for op in (LOAD_LE, LOAD_BE, STORE_LE, STORE_BE):
            yield vector(op, width, 1, start, cap, error=6)
    for out in (CELLS, MAX):
        for op in (LOAD_LE, LOAD_BE):
            yield vector(op, width, start=pos, cap=size, out=out, raw=b"\xff" * size, error=6)


def origin_edges(width):
    # An output cell of zero is a valid success payload. Test complete
    # workspace spans and spans one element too long at the same origin.
    value = 1 - (1 << (width - 1))
    bits = value % (1 << width)
    word = struct.pack("<Q", bits)
    text = str(value).encode()
    digits = b"".join(struct.pack("<Q", digit) for digit in text)
    yield vector(PARSE, width, out=0, raw=text, ok=0, write=(0, word))
    yield vector(FORMAT, width, bits, 0, CELLS, 0, ok=len(text), write=(0, digits))
    yield vector(FORMAT, width, bits, 0, CELLS + 1, 0, error=6)
    for order, load, store in (("little", LOAD_LE, STORE_LE), ("big", LOAD_BE, STORE_BE)):
        raw = value.to_bytes(width // 8, order, signed=True)
        yield vector(store, width, bits, 0, PACKED, 0, ok=len(raw), write=(0, raw))
        yield vector(load, width, cap=PACKED, out=0, raw=raw, ok=0, write=(0, word))
        yield vector(store, width, bits, 0, PACKED + 1, 0, error=6)
        yield vector(load, width, cap=PACKED + 1, out=0, raw=raw, error=6)


def cases():
    for width in (8, 16, 32, 64):
        for index, value in enumerate(numbers(width)):
            yield from decimal(width, value)
            yield from wire(width, value, index)
        yield from decimal_edges(width)
        yield from wire_edges(width)
        yield from origin_edges(width)
        if width < 64:
            for x in (1 << width, MAX):
                for op in (FORMAT, PRINT, STORE_LE, STORE_BE):
                    start = BASE + 1 if op == FORMAT else BASE * 8 + 1
                    yield vector(op, width, x, start, 20, error=1)
                    yield vector(op, width, x, MAX, MAX, error=1)
    for width in (0, 1, 7, 9, 24, 63, 65, MAX):
        for op in range(1, 8):
            start = BASE + 1 if op == FORMAT else BASE * 8 + 1
            raw = b"1" if op == PARSE else b""
            yield vector(op, width, 1, start, 20, raw=raw, error=1)
            yield vector(op, width, 1, MAX, MAX, MAX, error=1)


def main(command):
    batch = list(cases())
    payload = b"".join(request for request, _ in batch)
    proc = subprocess.run(command, input=payload, capture_output=True, timeout=30)
    pos = 0
    for index, (request, expected) in enumerate(batch):
        actual = proc.stdout[pos:pos + len(expected)]
        if actual != expected:
            offset = next((i for i, byte in enumerate(actual) if byte != expected[i]), len(actual))
            raise AssertionError(
                f"case {index}, fields {HEADER.unpack_from(request)}, "
                f"input {request[HEADER.size:][:64]!r}, response byte {offset}: "
                f"got {actual[offset:offset + 8]!r}, wanted {expected[offset:offset + 8]!r}, "
                f"status {proc.returncode}, stderr {proc.stderr!r}"
            )
        pos += len(expected)
    if proc.returncode or proc.stderr or pos != len(proc.stdout):
        raise AssertionError((proc.returncode, proc.stderr, proc.stdout[pos:]))
    print(f"{len(batch):,} decimal and endian cases passed")


if __name__ == "__main__":
    main(sys.argv[1:])
