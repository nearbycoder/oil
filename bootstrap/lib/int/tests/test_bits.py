"""Differential checks using Python bit strings and signed integer shifts."""
from itertools import product
from random import Random
import sys

from probe import BAD_WIDTHS, LAST, U64, WIDTHS, batches

OPS = "not and or xor shl shr sar rotl rotr count_ones leading_zeros trailing_zeros".split()


def expected(w, x, k, out):
    if w not in WIDTHS or x >= 1 << w:
        return ["e1"] * len(OPS)
    mask = (1 << w) - 1
    bits = format(x, f"0{w}b")
    counts = [bits.count("1"), w - len(bits.lstrip("0")), w - len(bits.rstrip("0"))]
    binary = [x & k, x | k, x ^ k] if k <= mask else ["e1"] * 3
    if out > LAST:
        return ["e6"] + (["e6"] * 3 if k <= mask else binary) + ["e6"] * 5 + counts
    shifts = ["e4"] * 3
    if k < w:
        signed = x if bits[0] == "0" else x - (1 << w)
        shifts = [(x << k) & mask, x >> k, (signed >> k) & mask]
    n = k % w
    rotations = [int(bits[n:] + bits[:n], 2), int(bits[-n:] + bits[:-n], 2)]
    return [~x & mask] + binary + shifts + rotations + counts


def cases():
    rng = Random(12073)
    for w in WIDTHS:
        mask = (1 << w) - 1
        # Every single-bit position and its inverse, including the sign bit.
        edge = {0, mask, mask // 3, mask * 2 // 3}
        for i in range(w):
            edge.update((1 << i, mask ^ (1 << i)))
        words = range(256) if w == 8 else sorted(edge)
        for x, k in product(words, [*range(w + 2), 2 * w, mask, U64]):
            yield w, x, k, 9
        for _ in range(400):
            yield w, rng.getrandbits(w), rng.getrandbits(w), 0
            yield w, rng.getrandbits(w), rng.randrange(w), LAST
        for x, k, out in product((0, mask, U64), (1, w, U64), (LAST + 1, U64)):
            yield w, x, k, out
        if w < 64:
            yield w, mask + 1, 0, 1
            yield w, 0, mask + 1, 1
    for w in BAD_WIDTHS:
        yield w, 0, 0, 1
        yield w, U64, U64, U64


def verify(command):
    count = batches(command, cases(), OPS, expected)
    print(f"{count:,} bit operation checks passed")


if __name__ == "__main__":
    verify(sys.argv[1:])
