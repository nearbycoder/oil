"""Explicit canonical code and history boundary fixtures."""
import struct
import zlib

from streams import error, stored, success


class Bits:
    def __init__(self):
        self.value = 0
        self.length = 0

    def put(self, value, width):
        assert 0 <= value < (1 << width)
        self.value |= value << self.length
        self.length += width

    def code(self, value, width):
        # Canonical Huffman codes are sent most-significant bit first.
        self.put(int(f"{value:0{width}b}"[::-1], 2), width)

    def data(self):
        return self.value.to_bytes((self.length + 7) // 8, "little")


def dynamic(widths, codes, literals=257, distances=1):
    bits = Bits()
    bits.put(5, 3)
    bits.put(literals - 257, 5)
    bits.put(distances - 1, 5)
    bits.put(15, 4)
    # Thirteen symbols of width four plus six of width five fill the
    # complete prefix space. All repeat symbols are reachable.
    for sym in (16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15):
        bits.put(4 if sym < 13 else 5, 3)
    for item in widths:
        sym, extra = item if isinstance(item, tuple) else (item, 0)
        if sym < 13:
            bits.code(sym, 4)
        else:
            bits.code(26 + sym - 13, 5)
        if sym >= 16:
            bits.put(extra, {16: 2, 17: 3, 18: 7}[sym])
    for value, width in codes:
        bits.code(value, width)
    return bits.data()


def malformed_trees():
    silence = [(18, 127), (18, 107)]  # 138 + 118 zero widths
    # A single EOB code and no distance codes are valid for an empty block.
    alone = dynamic(silence + [1, 0], [(0, 1)])
    literal = dynamic([0] * 65 + [1] + [0] * 190 + [1, 0], [(0, 1), (1, 1)])
    for case, output in [(alone, b""), (literal, b"A")]:
        assert zlib.decompress(case, -15) == output
        yield success(case, output)
    for sequence in (
        [(16, 0)],                         # Repeat before first width
        [(18, 127), (18, 127)],            # Repeat past end
        silence + [(17, 0)],               # Three zeroes for two slots
        silence + [1, (16, 0)],            # Too many copies of previous width
        silence + [0, 1],                  # No EOB
        silence + [2, 1],                  # Incomplete literal tree
        [1, 1] + [0] * 254 + [1, 0],      # Oversubscribed literal tree
        silence + [1, 2],                  # Incomplete distance tree
    ):
        case = dynamic(sequence, [])
        try:
            zlib.decompress(case, -15)
        except zlib.error:
            yield error(case, 9)
        else:
            raise AssertionError("malformed tree accepted by reference")
    # A length after a literal needs a distance code, even when the
    # distance alphabet was legitimately empty in the block header.
    lengths = [0] * 65 + [1] + [0] * 190 + [2, 2, 0]
    missing = dynamic(lengths, [(0, 1), (3, 2), (0, 1)], literals=258)
    yield error(missing, 9)
    for sym in (286, 287):
        bits = Bits()
        bits.put(3, 3)
        bits.code(192 + sym - 280, 8)
        yield error(bits.data(), 4)
    for sym in (30, 31):
        bits = Bits()
        bits.put(3, 3)
        bits.code(1, 7)
        bits.code(sym, 5)
        yield error(bits.data(), 4)


def window_cases():
    for distance, symbol, extra, remainder in ((257, 16, 7, 0), (32768, 29, 13, 8191)):
        history = bytes(i % 251 for i in range(distance))
        bits = Bits()
        bits.put(3, 3)
        bits.code(197, 8)  # 285, the maximum length of 258
        bits.code(symbol, 5)
        bits.put(remainder, extra)
        bits.code(0, 7)  # EOB
        case = stored(history, False) + bits.data()
        expected = history + (history * 2)[:258]
        assert zlib.decompress(case, -15) == expected
        yield success(case, expected)
        yield error(stored(history[:-1], False) + bits.data(), 10)
        # Advertise a 256-byte window. An otherwise available match can
        # still exceed the zlib stream's declared maximum distance.
        small = b"\x08\x1d" + case + struct.pack(">I", zlib.adler32(expected))
        yield error(small, 10, "zlib")


def distance_table():
    # The large fixed block enables prefix lookups. Seed full history with
    # a stored block, then hit both ends of every distance symbol interval.
    history = bytes(i % 251 for i in range(32768))
    bits = Bits()
    bits.put(3, 3)
    for i in range(768):
        bits.code(48 + (i % 144), 8)
    for sym in range(30):
        extra = max(0, sym // 2 - 1)
        for value in (0, (1 << extra) - 1):
            bits.code(1, 7)  # Length 3
            bits.code(sym, 5)
            bits.put(value, extra)
    prefix = stored(history, False)
    for sym in (30, 31):
        clone = Bits()
        clone.value, clone.length = bits.value, bits.length
        clone.code(1, 7)
        clone.code(sym, 5)
        yield error(prefix + clone.data(), 4)
    bits.code(0, 7)
    stream = prefix + bits.data()
    yield success(stream, zlib.decompress(stream, -15))
    yield error(stream[:-1], 7)
