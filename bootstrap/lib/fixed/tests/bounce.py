"""Closed-form triangle waves independently predict the incremental game loop."""
from fractions import Fraction
from pathlib import Path
import subprocess
import sys


def axis(frame, origin, speed, half):
    position = (origin + half + frame*speed) % (4*half)
    return half-abs(position-2*half), speed if position < 2*half else -speed


lines = subprocess.check_output(sys.argv[1:], text=True, timeout=15).splitlines()
if lines[0] != "frame x y vx vy center_hit":
    raise AssertionError(lines[0])
for i, line in zip(range(33), lines[1:], strict=True):
    x, vx = axis(i, -5, Fraction(5, 4), 5)
    y, vy = axis(i, Fraction(-5, 2), Fraction(11, 16), 3)
    hit = int(x*x+y*y <= Fraction(9, 4))
    expected = (i, x, y, vx, vy, hit)
    actual = tuple(map(Fraction, line.split()))
    if actual != expected:
        raise AssertionError(f"{actual=} {expected=}")
print(f"33 reflected frames passed for {Path(sys.argv[-1]).name}")
