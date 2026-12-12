"""Compare Oil results with arbitrary-precision integers on the host."""

from itertools import product
from random import Random
from subprocess import check_output
import sys


MAX = (1 << 64) - 1


def checked(value, limit=MAX):
    return str(value) if 0 <= value <= limit else "e1"


def expected(a, b, c):
    # Above 63, powers of bases >= 2 always overflow. Avoid unbounded work.
    power = MAX + 1 if a >= 2 and b >= 64 else a**b
    return {
        "checked_add": checked(a + b),
        "checked_sub": checked(a - b),
        "checked_mul": checked(a * b),
        "checked_div": checked(a // b) if b else "e2",
        "checked_rem": checked(a % b) if b else "e2",
        "checked_div_ceil": checked((a + b - 1) // b) if b else "e2",
        "checked_align_up": checked((a + b - 1) // b * b) if b else "e2",
        "checked_align_down": checked(a // b * b) if b else "e2",
        "checked_pow": checked(power),
        "checked_add_to": checked(a + b, c),
        "checked_sub_to": checked(a - b, c),
        "checked_mul_to": checked(a * b, c),
        "checked_mul_add": checked(a * b + c),
        "checked_mul_div": checked(a * b // c) if c else "e2",
        "checked_mul_div_ceil": checked((a * b + c - 1) // c) if c else "e2",
        "sat_add_to": str(min(a + b, c)),
        "sat_sub_to": str(max(0, min(a - b, c))),
        "sat_mul_to": str(min(a * b, c)),
        "sat_mul": str(min(a * b, MAX)),
        "sat_pow": str(min(power, MAX)),
    }


def inputs():
    edges = (0, 1, 2, 3, 7, 63, 64, 255, 256, 1 << 32, 1 << 63, MAX - 1, MAX)
    yield from product(edges, repeat=3)
    # The floor equals MAX, but rounding upward overflows by one.
    yield MAX - 1, MAX - 1, MAX - 2
    rng = Random(90210)
    for _ in range(512):
        a = rng.getrandbits(64)
        b = rng.randrange(1, MAX + 1)
        c = rng.getrandbits(64)
        yield a, b, c
        # Exercise adjacent success and overflow boundaries.
        yield MAX // b, b, MAX % b
        yield MAX // b, b, MAX % b + 1
        yield c // b, b, c
        yield c // b + 1, b, c
        divisor = (a * b + MAX - 1) // MAX
        yield a, b, divisor
        yield a, b, max(0, divisor - 1)


def verify(command):
    cases = list(inputs())
    count = 0
    for i in range(0, len(cases), 128):
        group = cases[i : i + 128]
        args = [str(n) for case in group for n in case]
        lines = check_output([*command, *args], text=True).splitlines()
        if len(lines) != len(group):
            raise AssertionError(f"got {len(lines)} rows for {len(group)} cases")
        for case, line in zip(group, lines):
            values = line.split()
            wanted = expected(*case)
            if len(values) != len(wanted):
                raise AssertionError(f"bad output for {case}: {line!r}")
            for (op, want), got in zip(wanted.items(), values):
                if want != got:
                    raise AssertionError(f"{op} on {case} gave {got}, expected {want}")
                count += 1
    print(f"Verified {count:,} results on {len(cases):,} input triples")


if __name__ == "__main__":
    verify(sys.argv[1:])
