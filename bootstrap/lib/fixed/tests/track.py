"""Independent polynomials for the example track and its terrain plane."""
from fractions import Fraction
from math import isqrt
from pathlib import Path
import subprocess
import sys

from oracle import SCALE as S, nearest


def tick(x):
    return Fraction(nearest(S*x), S)


lines = subprocess.check_output(sys.argv[1:], text=True, timeout=15).splitlines()
if lines[0] != "frame x y dx_dt dy_dt height clearance contact":
    raise AssertionError(lines[0])
for i, line in zip(range(17), lines[1:], strict=True):
    t = Fraction(i, 16)
    x = tick(1 + 9*t/2 + 9*t**2/2 - 3*t**3)
    y = tick(2 - t + 7*t**2 - 5*t**3)
    vx = tick(Fraction(9, 2) + 9*t - 9*t**2)
    vy = tick(-1 + 14*t - 15*t**2)
    height = tick(x/2 + y/4 - Fraction(3, 2))
    foot = max(2, min(3, y))
    squared = ((x-4)**2 + (y-foot)**2)*S*S
    n = isqrt(int(squared))
    clearance = Fraction(n + (squared > n*(n+1)), S)
    expected = (i, x, y, vx, vy, height, clearance, int(4*squared <= S*S))
    actual = tuple(map(Fraction, line.split()))
    if actual != expected:
        raise AssertionError(f"{actual=} {expected=}")
print(f"17 terrain frames passed for {Path(sys.argv[-1]).name}")
