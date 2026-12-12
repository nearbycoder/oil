"""Exact binary32 reference using unbounded integers in units of 2**-149."""

from fractions import Fraction
from itertools import product
from random import Random

SIGN = 0x80000000
INF = 0x7F800000
NAN = 0x7FC00000
QUIET = 0x00400000
ONE = 1 << 149
PAIR = ("add", "sub", "mul", "div", "cmp", "copy_sign")
SINGLE = ("classify", "sign_bit", "is_zero", "is_finite", "is_infinite",
          "is_nan", "abs", "neg", "to_u64", "to_i64", "round_to_u64", "round_to_i64")


def units(bits):
    """Positive encodings are ordered. Use 2**128 as the overflow neighbor."""
    e, f = divmod(bits, 1 << 23)
    return ((1 << 23) + f) << (e - 1) if e else f


def nearest(n, d=1, zero=0):
    """Find neighbors of the exact ratio n/d, then compare exact distances."""
    if n == 0:
        return zero
    sign = SIGN if (n < 0) != (d < 0) else 0
    n, d = abs(n), abs(d)
    lo, hi = 0, INF
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if units(mid) * d <= n:
            lo = mid
        else:
            hi = mid
    below = n - units(lo) * d
    above = units(hi) * d - n
    return sign | (hi if above < below or (above == below and hi % 2 == 0) else lo)


def addition(a, b, x, y):
    if abs(x) == units(INF) or abs(y) == units(INF):
        if x == -y:
            return NAN
        return a if abs(x) == units(INF) else b
    return nearest(x + y, zero=a & b & SIGN)


def pair(a, b):
    am, bm = a & ~SIGN, b & ~SIGN
    copied = am | (b & SIGN)
    if max(am, bm) > INF:
        quiet = (a if am > INF else b) | QUIET
        return quiet, quiet, quiet, quiet, 3, copied

    x = -units(am) if a & SIGN else units(am)
    y = -units(bm) if b & SIGN else units(bm)
    sign = (a ^ b) & SIGN
    if max(am, bm) == INF:
        mul = NAN if min(am, bm) == 0 else sign | INF
    else:
        mul = nearest(x * y, ONE, sign)
    if am == bm and am in (0, INF):
        div = NAN
    elif am == INF or bm == 0:
        div = sign | INF
    elif bm == INF:
        div = sign
    else:
        div = nearest(x * ONE, y, sign)
    return (addition(a, b, x, y), addition(a, b ^ SIGN, x, -y),
            mul, div, 1 + (x > y) - (x < y), copied)


def checked_integers(n):
    return (n if 0 <= n < 1 << 64 else "e2",
            n if -(1 << 63) <= n < 1 << 63 else "e2")


def single(a):
    m = a & ~SIGN
    # Count the crossed boundaries between the six classes.
    category = sum(m >= edge for edge in (1, 1 << 23, INF, INF + 1, NAN))
    if m >= INF:
        conversions = ("e1",) * 4
    else:
        x = Fraction(-units(m) if a & SIGN else units(m), ONE)
        conversions = checked_integers(int(x)) + checked_integers(round(x))
    return (category, a >> 31, int(m == 0), int(m < INF), int(m == INF),
            int(m > INF), m, a ^ SIGN, *conversions)


EDGES = [m | sign for sign in (0, SIGN) for m in (
    0, 1, 2, 3, 5, 0x003FFFFF, 0x00400000, 0x007FFFFE, 0x007FFFFF,
    0x00800000, 0x00800001, 0x00FFFFFF, 0x01000000, 0x33000000, 0x33800000,
    0x3F000000, 0x3F7FFFFF, 0x3F800000, 0x3F800001, 0x3F800002, 0x3FC00000,
    0x40000000, 0x40400000, 0x73000000, 0x7F7FFFFE, 0x7F7FFFFF,
    INF, INF + 1, NAN - 1, NAN, NAN + 1, 0x7FFFFFFF,
)]


def power(e):
    return (e + 127) << 23 if e >= -126 else 1 << (e + 149)


def pairs():
    rng = Random(0xF32)
    yield from product(EDGES, repeat=2)
    for e in range(-126, 128):
        a = power(e)
        yield a, a - 1
        yield a + 1, a | SIGN
        # Exact, just below and just above each representable midpoint
        # offset. The gap immediately below a power of two can be smaller.
        for distance in (24, 25):
            if e - distance >= -149:
                half = power(e - distance)
                for offset in (-1, 0, 1):
                    yield a, half + offset
                    yield a + 1, half + offset
        # Multiplication ties of both parities.
        yield a + 1, 0x3FC00000
        yield a + 3, 0x3FC00000

    # The exact quotient of the two 24-bit significands is within
    # 1/(2*q) ulp of a midpoint. Exercise both sides of the rounding bit.
    for _ in range(512):
        q = rng.randrange(1 << 23, 1 << 24) | 1
        inv = pow(1 << 24, -1, q)
        for p in (q + inv, 2 * q - inv):
            if p < 1 << 24:
                yield (126 << 23) + p, (126 << 23) + q

    for _ in range(12000):
        yield rng.getrandbits(32), rng.getrandbits(32)
    for _ in range(1500):
        a = rng.getrandbits(32)
        tiny = rng.getrandbits(23) | (a & SIGN)
        yield tiny, rng.getrandbits(32)
        yield a, tiny
        yield tiny, rng.getrandbits(23)
        yield a, a ^ SIGN ^ rng.randrange(256)
        # Bias products and quotients toward overflow and gradual underflow.
        e = rng.randrange(1, 255)
        x = (e << 23) | rng.getrandbits(23)
        for f in (rng.choice((103, 104, 127, 128, 381, 382)) - e,
                  e - rng.choice((-151, -150, -127, -126, 127, 128))):
            if 1 <= f <= 254:
                yield x, (f << 23) | rng.getrandbits(23) | (a & SIGN)

    # Every ordered pair of exponent fields, with independent signs and
    # fractions. This includes extreme exponent gaps in both directions.
    for e, f in product(range(256), repeat=2):
        a = (e << 23) | (rng.getrandbits(32) & 0x807FFFFF)
        b = (f << 23) | (rng.getrandbits(32) & 0x807FFFFF)
        yield a, b


def singles():
    rng = Random(0x51A)
    for a in EDGES:
        yield (a,)
    for sign, e, f in product((0, SIGN), range(256), (0, 1, 0x7FFFFE, 0x7FFFFF)):
        yield (sign | (e << 23) | f,)
    # Half-integers and adjacent floats up to the last fractional binade.
    for sign, e, delta in product((0, SIGN), range(23), (-1, 0, 1)):
        half = 1 << (22 - e)
        yield (sign | (power(e) + half + delta),)
        yield (sign | (power(e + 1) - half + delta),)
    for _ in range(4096):
        yield (rng.getrandbits(32),)


def integers():
    """Emit Oil literals so signed input needs no parser or unsigned cast."""
    rng = Random(0x164)
    values = {0, -(1 << 63), (1 << 63) - 1, (1 << 64) - 1}
    for e in range(64):
        step = 1 << max(0, e - 23)
        for delta in (0, step // 2, step + step // 2):
            for offset in (-1, 0, 1):
                n = (1 << e) + delta + offset
                values.update((n, -n))
    for _ in range(1024):
        values.add(rng.getrandbits(64))
        values.add(rng.randint(-(1 << 63), (1 << 63) - 1))
    for n in sorted(values):
        if -(1 << 63) <= n < 1 << 63:
            yield "from_i64", n
        if 0 <= n < 1 << 64:
            yield "from_u64", n
