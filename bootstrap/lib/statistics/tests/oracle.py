"""Compare native streaming output to sorted samples and exact rational means."""

from fractions import Fraction
from itertools import product, zip_longest
from random import Random
from subprocess import run
import sys


LIMIT = 1_000_000
CAPACITY = 9_000_000_000
LEVELS = (-LIMIT, -7, 0, 11, LIMIT)


def mean(xs):
    return round(Fraction(sum(xs) * 1000, len(xs))) if xs else "e61"


def rows():
    yield f"0 0 {LIMIT} {-LIMIT} e61 e61"
    for n in (1, 2, 6):
        for xs in product(LEVELS, repeat=n):
            trimmed = sorted(xs)[1:-1]
            yield f"{n} {sum(xs)} {min(xs)} {max(xs)} {mean(xs)} {mean(trimmed)}"

    # Constant batches need no materialization, even at the count limit.
    for x in (-LIMIT, LIMIT):
        full = f"{CAPACITY} {x * CAPACITY} {x} {x} {x * 1000} {x * 1000}"
        yield from (full, full, "e75", "e75")
    for positives in (CAPACITY // 2, 1):
        total = (2 * positives - CAPACITY) * LIMIT
        plain = round(Fraction(total * 1000, CAPACITY))
        trimmed = round(Fraction(total * 1000, CAPACITY - 2))
        yield f"{CAPACITY} {total} {-LIMIT} {LIMIT} {plain} {trimmed}"
    for delta in (1, 0, -1):
        # A mix of 999999 and 1000000, then its reflection about zero.
        smaller = CAPACITY // 2000 + delta
        for sign in (1, -1):
            total = sign * (CAPACITY * LIMIT - smaller)
            low, high = sorted((sign * (LIMIT - 1), sign * LIMIT))
            plain = round(Fraction(total * 1000, CAPACITY))
            inner = sign * ((CAPACITY - 2) * LIMIT - (smaller - 1))
            trimmed = round(Fraction(inner * 1000, CAPACITY - 2))
            yield f"{CAPACITY} {total} {low} {high} {plain} {trimmed}"
    yield from ["e34"] * 4
    for bad in ("0 0 0 0", "1 0 -1 1", "2 0 1 -1", "3 -2 -1 1", "3 2 -1 1"):
        yield from (f"{bad} e22 e22", "e22", "e22")


def clock_cases():
    yield ["-40", "+15", "12", "9", "2200"]
    yield ["-0000000"]
    yield ["-1000000", "+1000000"]
    yield ["-1000000", "-000001", "1000000"]
    # Even and odd quotients on both sides of zero, including +/-0.5.
    for n in (16, 2000):
        for total in (-3, -1, 1, 3):
            readings = [str(total)] + ["0"] * (n - 1)
            yield readings
            yield ["-1000000", *readings, "1000000"]
    rng = Random(243)
    for n in range(3, 100):
        yield [str(rng.randint(-LIMIT, LIMIT)) for _ in range(n)]


def verify(probe, clock, *runner):
    out = run([*runner, probe], capture_output=True, text=True, check=True, timeout=30)
    assert not out.stderr, out.stderr
    for i, (actual, expected) in enumerate(zip_longest(out.stdout.splitlines(), rows()), 1):
        if actual != expected:
            raise AssertionError(f"summary {i}: got {actual!r}, expected {expected!r}")

    for j, args in enumerate(clock_cases(), 1):
        xs = sorted(map(int, args))
        trimmed = f"ns {mean(xs[1:-1])}" if len(xs) >= 3 else "unavailable"
        expected = (f"samples {len(xs)}\nmin us {xs[0]}\nmax us {xs[-1]}\n"
                    f"mean ns {mean(xs)}\ntrimmed mean {trimmed}\n")
        out = run([*runner, clock, *args], capture_output=True, text=True, check=True, timeout=10)
        assert out.stdout == expected and not out.stderr, (j, expected, out.stdout, out.stderr)

    invalid = [[], [""], ["+"], ["-"], ["--1"], [" 1"], ["1.0"], ["00000000"],
               ["1000001"], ["-1000001"], ["9", "1x", "0"]]
    for args in invalid:
        out = run([*runner, clock, *args], capture_output=True, text=True, timeout=10)
        assert out.returncode == 2 and not out.stdout, out
        assert out.stderr == "usage: clock OFFSET_US ... (-1000000..1000000)\n", out
    print(f"Verified {i:,} summary and error rows, {j} clock reports and {len(invalid)} input errors.")


if __name__ == "__main__":
    verify(*sys.argv[1:])
