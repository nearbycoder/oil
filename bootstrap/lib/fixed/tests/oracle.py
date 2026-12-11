"""Compare Oil output against exact Python fractions. No floating point."""
from fractions import Fraction
from itertools import product
from math import ceil, floor, trunc
from pathlib import Path
from random import Random
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SCALE = 10**6
BIAS = 10**12
HALF = Fraction(1, 2)
MAX_U64 = 2**64 - 1


def nearest(n):
    return floor(n + HALF) if n >= 0 else ceil(n - HALF)


def encoded(value):
    ticks = nearest(value * SCALE)
    return BIAS + ticks if abs(ticks) <= BIAS else "e2"


def expected(a, b, t, h):
    x, y = Fraction(a - BIAS, SCALE), Fraction(b - BIAS, SCALE)
    valid_a = a <= 2 * BIAS
    valid_both = valid_a and b <= 2 * BIAS
    return {
        "positive ticks": encoded(Fraction(a, SCALE)),
        "negative ticks": encoded(Fraction(-a, SCALE)),
        "positive integer": encoded(a),
        "negative integer": encoded(-a),
        "magnitude": abs(a - BIAS) if valid_a else "e1",
        "neg": encoded(-x) if valid_a else "e1",
        "abs": encoded(abs(x)) if valid_a else "e1",
        "add": encoded(x + y) if valid_both else "e1",
        "sub": encoded(x - y) if valid_both else "e1",
        "mul": encoded(x * y) if valid_both else "e1",
        "div": ("e3" if not y else encoded(x / y)) if valid_both else "e1",
        "round": encoded(nearest(x)) if valid_a else "e1",
        "trunc": encoded(trunc(x)) if valid_a else "e1",
        "floor": encoded(floor(x)) if valid_a else "e1",
        "ceil": encoded(ceil(x)) if valid_a else "e1",
    }


def cases():
    edge = {0, 1, 2, BIAS - 1, BIAS, BIAS + 1, 2 * BIAS - 1, 2 * BIAS,
            2 * BIAS + 1, MAX_U64, SCALE - 1, SCALE, SCALE + 1}
    for delta in (2, 3, 499999, 500000, 500001, 999999, SCALE, SCALE + 1,
                  2 * SCALE, 3 * SCALE, 10 * SCALE, 10000 * SCALE):
        edge.update((BIAS - delta, BIAS + delta))
    for a, b in product(sorted(edge), repeat=2):
        yield a, b, BIAS + 500000, BIAS + SCALE
    rng = Random(48953)
    for bound in (2 * SCALE, 1000 * SCALE, BIAS):
        for _ in range(512):
            yield (BIAS + rng.randint(-bound, bound), BIAS + rng.randint(-bound, bound),
                   BIAS + rng.randint(0, SCALE), BIAS + rng.randint(1, SCALE))


def verify(command):
    samples = list(cases())
    total = 0
    for offset in range(0, len(samples), 128):
        group = samples[offset:offset+128]
        args = [str(n) for values in group for n in values]
        proc = subprocess.run([*command, *args], check=True, capture_output=True,
                              text=True, timeout=15)
        if proc.stderr:
            raise AssertionError(proc.stderr)
        actual = iter(proc.stdout.splitlines())
        for values in group:
            for operation, value in expected(*values).items():
                got = next(actual, None)
                if got != str(value):
                    raise AssertionError(f"{operation} {values} got {got}, expected {value}")
                total += 1
        if next(actual, None) is not None:
            raise AssertionError("extra output from probe")
    print(f"{total} exact fixed-point comparisons passed for {Path(command[-1]).name}")


if __name__ == "__main__":
    verify(sys.argv[1:])
