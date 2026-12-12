"""Differential checks against unbounded Python integers, with no floating point."""
from itertools import product
from math import isqrt
from random import Random
import sys

from probe import BAD_WIDTHS, LAST, U64, WIDTHS, batches, compare

PAIR = ('cmp', 'add', 'sub', 'mul', 'div', 'rem')
CASTS = ('cast', 'cast_unsigned', 'from_unsigned', 'to_unsigned', 'trunc')
SINGLE = ('width', 'min', 'max', 'mask', 'valid', 'negative', 'magnitude',
          'neg', 'abs', *CASTS, 'from_magnitude(+)', 'from_magnitude(-)')


def signed(w, raw):
    return int.from_bytes(raw.to_bytes(w // 8, 'little'), 'little', signed=True)


def checked(w, value):
    limit = 1 << (w - 1)
    return value % (1 << w) if -limit <= value < limit else 'e2'


def unsigned(w, value):
    return value if 0 <= value < 1 << w else 'e2'


def pair(w, a, b, out):
    if w not in WIDTHS or max(a, b) >= 1 << w:
        return ('e1',) * 6
    x, y = signed(w, a), signed(w, b)
    comparison = (x > y) - (x < y) + 1
    if out > LAST:
        return (comparison,) + ('e6',) * 5
    quot = rem = 'e3'
    if y:
        # Python // rounds down. Divide magnitudes and restore the sign so
        # the quotient truncates toward zero, including for 64-bit extrema.
        q = abs(x) // abs(y)
        if (x < 0) != (y < 0):
            q = -q
        quot = checked(w, q)
        rem = 'e2' if quot == 'e2' else checked(w, x - q * y)
    return comparison, checked(w, x + y), checked(w, x - y), checked(w, x * y), quot, rem


def single(w, a, to, out):
    if w not in WIDTHS:
        return (0,) * 7 + ('e1',) * (len(SINGLE) - 7)
    limit = 1 << (w - 1)
    limits = (1, limit, limit - 1, (1 << w) - 1)
    # Constructors treat a as an unsigned magnitude, even when it would
    # be an invalid signed encoding at the requested width.
    created = (checked(w, a), checked(w, -a)) if out <= LAST else ('e6', 'e6')
    if a >= 1 << w:
        return limits + (0,) * 3 + ('e1',) * (2 + len(CASTS)) + created
    x = signed(w, a)
    values = limits + (1, int(x < 0), abs(x))
    unary = (checked(w, -x), checked(w, abs(x))) if out <= LAST else ('e6', 'e6')
    if to not in WIDTHS:
        casts = ('e1',) * len(CASTS)
    elif out > LAST:
        casts = ('e6',) * len(CASTS)
    else:
        # The same word encodes x as a signed input and a as an unsigned one.
        casts = (checked(to, x), unsigned(to, a), checked(to, a), unsigned(to, x), x % (1 << to))
    return values + unary + casts + created


def edges(w):
    limit = 1 << (w - 1)
    root = isqrt(limit)
    return (-limit, 1 - limit, -limit // 2, -root - 1, -root, -3, -2, -1, 0, 1,
            2, 3, root, root + 1, limit // 2, limit - 2, limit - 1)


def pairs():
    rng = Random(61173)
    for w in WIDTHS[1:]:
        modulus = 1 << w
        for x, y in product(edges(w), repeat=2):
            yield w, x % modulus, y % modulus, LAST
        for _ in range(512):
            yield w, rng.getrandbits(w), rng.getrandbits(w), 0
            # Full-width random products almost always overflow. Also straddle
            # the largest representable product for both signs and many factors.
            f = rng.randrange(2, 1 << (w // 2))
            for sign in (-1, 1):
                boundary = (modulus // 2 - int(sign > 0)) // f
                for n in (boundary, boundary + 1):
                    yield w, (-f) % modulus, (-sign * n) % modulus, 7
    for w in WIDTHS:
        for out in (0, LAST, LAST + 1, U64):
            for a, b in product((0, 1 << (w - 1), (1 << w) - 1), (0, 1, (1 << w) - 1)):
                yield w, a, b, out
            if w < 64:
                for bad in (1 << w, U64):
                    yield w, bad, 0, out
                    yield w, 1, bad, out
    for w, out in product(BAD_WIDTHS, (7, U64)):
        yield w, 0, 0, out


def singles():
    rng = Random(3827)
    for w, to in product(WIDTHS, repeat=2):
        limit = 1 << (to - 1)
        # Straddle both signed endpoints and the unsigned maximum for
        # every width pair. Include unsigned inputs above the signed maximum.
        values = set(edges(w))
        values.update((-limit - 1, -limit, -limit + 1, limit - 1, limit, limit + 1))
        values.update((2 * limit - 1, 2 * limit, 2 * limit + 1))
        for x in sorted(values):
            if -(1 << (w - 1)) <= x < 1 << w:
                yield w, x % (1 << w), to, LAST
        for a in range(256) if w == 8 else (rng.getrandbits(w) for _ in range(128)):
            yield w, a, to, 7
    for w, to, out in product(WIDTHS + BAD_WIDTHS, WIDTHS + BAD_WIDTHS, (0, LAST + 1, U64)):
        yield w, 0, to, out
        if w in WIDTHS:
            yield w, 1 << (w - 1), to, out
            if w < 64:
                yield w, 1 << w, to, out
                yield w, U64, to, out


def verify(command):
    exhaustive = ((8, a, b, 7) for a, b in product(range(256), repeat=2))
    count = compare([*command, 'all8'], exhaustive, PAIR, pair)
    count += batches([*command, 'pair'], pairs(), PAIR, pair)
    count += batches([*command, 'single'], singles(), SINGLE, single)
    print(f'{count:,} numeric comparisons passed, including every i8 operand pair')


if __name__ == '__main__':
    verify(sys.argv[1:])
