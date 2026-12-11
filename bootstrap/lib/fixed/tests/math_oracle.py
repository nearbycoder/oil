"""Reference checks for the pure Oil geometry and motion functions."""
from collections import namedtuple
from itertools import product
import math
from pathlib import Path
from random import Random
import subprocess
import sys

from oracle import BIAS as Z, SCALE as S, MAX_U64, Fraction, encoded, nearest

Near = namedtuple("Near", "value tolerance")
EDGE = [0, 1, Z-S, Z-1, Z, Z+1, Z+S, 2*Z-1, 2*Z, 2*Z+1, MAX_U64]


def valid(*values):
    return all(0 <= n <= 2*Z for n in values)


def rounded_root(n):
    # Compare the squared half-tick threshold with the exact radicand.
    root = math.isqrt(n)
    return root + (4*n > (2*root+1)**2)


def roots():
    rng = Random(17519)
    samples = EDGE + [Z + rng.randrange(Z+1) for _ in range(512)]
    for n in [0, 1, 2, 7, 15, 31, 100, 511, 1000]:
        samples.extend(Z + n*n*S + delta for delta in (-1, 0, 1))
    for x in samples:
        value = "e1" if not valid(x) else "e9" if x < Z else Z + rounded_root((x-Z)*S)
        yield (x,), {"sqrt": value}


def verify(command, group, cases):
    total = 0
    for offset in range(0, len(cases), 128):
        batch = cases[offset:offset+128]
        args = [str(n) for inputs, _ in batch for n in (*inputs, *(0,)*(6-len(inputs)))]
        proc = subprocess.run([*command, group, *args], check=True, capture_output=True,
                              text=True, timeout=15)
        if proc.stderr:
            raise AssertionError(proc.stderr)
        lines = iter(proc.stdout.splitlines())
        for inputs, checks in batch:
            for op, expected in checks.items():
                got = next(lines, None)
                if isinstance(expected, Near):
                    match = got and got.isdecimal() and abs(int(got)-expected.value) <= expected.tolerance
                else:
                    match = got == str(expected)
                if not match:
                    raise AssertionError(f"{group}/{op} {inputs} got {got}, expected {expected}")
                total += 1
        if next(lines, None) is not None:
            raise AssertionError(f"extra output from {group}")
    return total


def vector_inputs():
    rng = Random(127321)
    for a, b in product(EDGE, repeat=2):
        yield a, b, Z-1, Z+3
        yield Z, Z, a, b
    for limit in (1, 100, S, 3_000*S, 100_000*S, Z):
        for _ in range(160):
            yield tuple(Z+rng.randint(-limit, limit) for _ in range(4))
    for n in (1, 1000, 10**6, 10**9, 2**32-1, 2**32, 2**32+1, Z//5):
        yield Z+3*n, Z-4*n, Z, Z
        yield Z+n, Z+n, Z-n, Z-n
    yield 0, 0, 2*Z, 2*Z
    yield 0, 0, Z, 1


def lengths():
    def length(x, y):
        r = rounded_root(x*x + y*y)
        return Z+r if r <= Z else "e2"
    for a, b, c, d in vector_inputs():
        yield (a, b, c, d), {
            "hypot": length(a-Z, b-Z) if valid(a, b) else "e1",
            "distance": length(a-c, b-d) if valid(a, b, c, d) else "e1",
        }


if __name__ == "__main__":
    groups = {"root": roots}
    groups["lengths"] = lengths
    count = sum(verify(sys.argv[1:], name, list(cases())) for name, cases in groups.items())
    print(f"{count} geometry and motion comparisons passed for {Path(sys.argv[-1]).name}")
