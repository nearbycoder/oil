"""Reconstruct the animated pointer query using rational screen transforms."""
from fractions import Fraction as F
import math
from pathlib import Path
import subprocess
import sys

from oracle import SCALE as S, nearest


def quantize(x):
    return F(nearest(S*x), S)


def reference(frame, x, y):
    t = F(frame, 20)
    v = quantize(t*t*(3-2*t))
    u = 1-v
    tx = quantize(-5*u*u + 2*u*v + 5*v*v)
    ty = quantize(u*u - 6*u*v + v*v)
    angle = quantize(F(7, 8) + v/4) % 1
    cosine = F(round(S * math.cos(math.tau * angle)), S)
    sine = F(round(S * math.sin(math.tau * angle)), S)
    det = cosine**2 + sine**2
    px = quantize(((x-tx)*cosine + (y-ty)*sine) / det)
    py = quantize(((y-ty)*cosine - (x-tx)*sine) / det)
    return frame, tx, ty, angle, px, py, int(-2 <= px < 2 and F(-5, 4) <= py < F(5, 4))


# At frame 10 the card is horizontal and centered at (0.5, -1).
# Include a point on each of the four half-open edges.
pointers = [("0", "0"), ("-1.5", "-1"), ("2.5", "-1"),
            ("0.5", "-2.25"), ("0.5", "0.25"), ("-4.5", "0.5")]
for pointer in pointers:
    lines = subprocess.check_output([*sys.argv[1:], *pointer], text=True, timeout=10).splitlines()
    if lines[0] != "frame center_x center_y turns local_x local_y hit":
        raise AssertionError(lines[0])
    for i, line in zip(range(21), lines[1:], strict=True):
        actual = tuple(map(F, line.split()))
        expected = reference(i, *map(F, pointer))
        if actual != expected:
            raise AssertionError(f"{pointer=} {actual=} {expected=}")
print(f"{len(pointers)*21} picking frames passed for {Path(sys.argv[-1]).name}")
