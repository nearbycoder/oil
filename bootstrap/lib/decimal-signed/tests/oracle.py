"""Generate native Oil calls and their exact expected output independently."""
from fractions import Fraction
from itertools import product
from math import ceil, floor
from pathlib import Path
from random import Random
import sys


MIN, MAX = -(1 << 63), (1 << 63) - 1
MASK = (1 << 64) - 1
BIAS = 10**12
SCALES = range(19)
MODES = range(7)  # six policies and the first invalid number


def convert(n, source, target, mode, fixed=False):
    if source > 18:
        return f"scale {source}"
    if target > 18:
        return f"scale {target}"
    if mode > 5:
        return f"mode {mode}"

    exact = Fraction(n * 10**target, 10**source)
    if mode == 0 and exact.denominator != 1:
        return f"inexact {target}"
    if mode == 2:
        value = floor(exact)
    elif mode == 3:
        value = ceil(exact)
    elif mode == 4:
        nearest = floor(abs(exact) + Fraction(1, 2))
        value = -nearest if exact < 0 else nearest
    elif mode == 5:
        value = round(exact)
    else:
        value = int(exact)
    if not MIN <= value <= MAX or (fixed and abs(value) > BIAS):
        return f"overflow {target}"

    remainder = n - Fraction(value * 10**source, 10**target)
    assert remainder.denominator == 1 and abs(remainder) < 10**18
    return f"{value + BIAS if fixed else value} {remainder}"


def decimals(rng):
    for src, dst in product(SCALES, repeat=2):
        for n in (MIN, MAX, -1, 0, 1, rng.randint(MIN, MAX)):
            yield n, src, dst
        if src > dst:
            # Take even and odd ties, either side of zero and one unit
            # to either side of the midpoint. Also drop exact zeros.
            factor = 10 ** (src - dst)
            for sign, whole, step in product((-1, 1), (0, 1, 2), (-1, 0, 1)):
                yield sign * (whole * factor + factor // 2 + step), src, dst
            yield -factor, src, dst
        elif src < dst:
            limit = MAX // 10 ** (dst - src)
            for n in (limit, limit + 1, -limit, -limit - 1):
                yield n, src, dst
    for invalid in (19, MASK):
        yield MIN, invalid, 0
        yield MAX, 0, invalid


def to_fixed(rng):
    for scale in SCALES:
        limit = min(MAX, 10 ** (scale + 6))
        values = {MIN, MAX, -1, 0, 1}
        values.update(rng.randint(-limit, limit) for _ in range(20))
        # Probe both sides of the coordinate endpoints and of half ticks.
        for sign, ticks, half in product((-1, 1), (0, 1, BIAS - 1, BIAS), (0, 1)):
            center = (2 * ticks + half) * 10**scale // (2 * 10**6)
            for n in (center - 1, center, center + 1):
                if 0 <= n <= MAX:
                    values.add(sign * n)
        for n in sorted(values):
            yield n, scale
    yield MAX, 19
    yield MIN, MASK


def from_fixed(rng):
    for scale in SCALES:
        ticks = {1, BIAS - 1, BIAS}
        if scale < 6:
            factor = 10 ** (6 - scale)
            for whole, delta in product((0, 1, 2), (-1, 0, 1)):
                ticks.add(whole * factor + factor // 2 + delta)
        if scale > 6:
            limit = MAX // 10 ** (scale - 6)
            if limit < BIAS:
                ticks.update((limit, limit + 1))
        yield BIAS, scale
        for t in sorted(ticks):
            yield BIAS - t, scale
            yield BIAS + t, scale
        for _ in range(20):
            yield rng.randint(0, 2 * BIAS), scale
    yield 2 * BIAS + 1, 0
    yield MASK, MASK
    yield BIAS, 19
    yield BIAS, MASK


def generate(directory):
    rng = Random(723955)
    calls = []
    expected = []

    def probe(name, args, results):
        inputs = ", ".join(map(str, args))
        calls.append(f"    probe_{name}({inputs});")
        expected.extend(results)

    # Exercise each bit and its neighbors as a native literal, independently
    # of the production routines that read a decimal coefficient.
    integers = {MIN, MIN + 1, MAX - 1, MAX, 0, -1000001, -1000000, 1000000, 1000001}
    for power, sign, step in product(range(63), (-1, 1), (-1, 0, 1)):
        integers.add(sign * (1 << power) + step)
    for n in sorted(integers):
        code = str(BIAS + n * 10**6) if abs(n) <= 10**6 else "overflow 6"
        probe("whole", [n], [f"{n & MASK} 0 {n}", f"{n} 0", code])

    for n, src, dst in decimals(rng):
        if src > 18:
            results = [f"scale {src}"]
        else:
            results = [f"{n & MASK} {src} {n}"]
            results.extend(convert(n, src, dst, mode) for mode in MODES)
        probe("decimal", [n, src, dst], results)
    for n, scale in to_fixed(rng):
        probe("to_fixed", [n, scale], [convert(n, scale, 6, m, True) for m in MODES])
    for code, scale in from_fixed(rng):
        probe("from_fixed", [code, scale], [
            f"fixed {code}" if code > 2 * BIAS else convert(code - BIAS, 6, scale, m)
            for m in MODES
        ])

    calls.extend([
        f"    probe_units(decimal_to_i64(decimal_from_i64(-1), {MASK}));",
        f"    probe_coordinate(fixed_from_i64_units(-1, 6, {MASK}));",
        f"    probe_units(fixed_to_i64(0, {MASK}));",
    ])
    expected.extend([f"mode {MASK}"] * 3)
    program = ["fn main() -> unit needs { stdout } {", *calls, "}"]
    (directory / "cases.oil").write_text("\n".join(program) + "\n")
    (directory / "expected").write_text("\n".join(expected) + "\n")
    print(f"Generated {len(calls):,} Oil calls and {len(expected):,} expected results.")


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
