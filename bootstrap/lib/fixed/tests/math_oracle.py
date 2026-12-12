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
    width = 11 if group == "sampling" else 8
    for offset in range(0, len(cases), 128):
        batch = cases[offset:offset+128]
        args = [str(n) for inputs, _ in batch for n in (*inputs, *(0,)*(width-len(inputs)))]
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


def products():
    rng = Random(73551)
    vectors = list(vector_inputs())
    vectors.extend((Z+a, Z+b, Z+c, Z+d) for a, b, c, d in (
        (Z, -Z, Z, Z), (Z, Z, Z, -Z), (Z-1, -Z, Z, Z-1),
        (1, 1, S//2, S//2), (-1, -1, S//2, S//2), (1, 0, S//2, 0),
        (1, 1, S//4, S//4), (Z, Z, S, -1), (-Z, -Z, S, -1)))
    for a, b, c, d in vectors:
        for e in (rng.randint(Z-10*S, Z+10*S), MAX_U64):
            dot = cross = affine = "e1"
            if valid(a, b, c, d):
                x, y, u, v = (Fraction(n-Z, S) for n in (a, b, c, d))
                dot = encoded(x*u + y*v)
                cross = encoded(x*v - y*u)
                if valid(e):
                    affine = encoded(x*u + y*v + Fraction(e-Z, S))
            yield (a, b, c, d, e), {"dot": dot, "cross": cross, "affine": affine}


def directions():
    def unit(x, y):
        if not x and not y:
            return "e3"
        squared = Fraction((x*S)**2, x*x + y*y)
        n = math.isqrt(math.floor(squared))
        ticks = n + (squared >= (n + Fraction(1, 2))**2)
        return Z-ticks if x < 0 else Z+ticks
    for a, b, c, d in vector_inputs():
        yield (a, b, c, d), {
            "unit x": unit(a-Z, b-Z) if valid(a, b) else "e1",
            "unit y": unit(b-Z, a-Z) if valid(a, b) else "e1",
            "toward x": unit(c-a, d-b) if valid(a, b, c, d) else "e1",
            "toward y": unit(d-b, c-a) if valid(a, b, c, d) else "e1",
        }


def hits():
    def circle(x, y, u, v, r, s):
        if not valid(x, y, u, v, r, s):
            return "e1"
        if min(r, s) < Z:
            return "e9"
        return int((x-u)**2 + (y-v)**2 <= (r+s-2*Z)**2)
    rng = Random(13869)
    samples = [(*xy, rng.randint(Z, 2*Z), rng.randint(Z, 2*Z))
               for xy in vector_inputs()]
    for x, y in product(EDGE, repeat=2):
        samples.append((x, y, Z-S, Z-S, Z+S, Z+S))
        samples.append((Z, Z, Z+1, Z+1, x, y))
    for n in (1, 1234, 10**9, Z//5):
        for gap in (-1, 0, 1):
            samples.append((Z, Z, Z+3*n, Z+4*n+gap, Z+2*n, Z+3*n))
    samples.extend(((0, 0, 2*Z, 0, 2*Z, 2*Z), (0, 0, 2*Z, 1, 2*Z, 2*Z),
                    (Z, Z, Z+1, Z+1, Z+1, Z), (Z, Z, Z, Z, Z, Z)))
    for x, y, u, v, r, s in samples:
        hit = "e1"
        if valid(x, y, u, v, r, s):
            hit = "e4" if u > r or v > s else int(u <= x < r and v <= y < s)
        yield (x, y, u, v, r, s), {
            "circles": circle(x, y, u, v, r, s),
            "point": circle(x, y, u, v, r, Z),
            "box": hit,
        }


def easing():
    rng = Random(35263)
    values = EDGE + [Z-1, Z+S+1, Z+S//2-1, Z+S//2+1, Z+S//2]
    values.extend(Z + i for i in range(0, S+1, 1000))
    values.extend(Z + rng.randint(0, S) for _ in range(512))
    for a in values:
        t = Fraction(a-Z, S)
        err = "e1" if not valid(a) else "e5" if not 0 <= t <= 1 else None
        yield (a,), {
            "in": err or encoded(t**2),
            "out": err or encoded(1-(1-t)**2),
            "in out": err or encoded(2*t**2 if t <= Fraction(1, 2) else 1-2*(1-t)**2),
            "cubic": err or encoded(3*t**2 - 2*t**3),
            "quintic": err or encoded(6*t**5 - 15*t**4 + 10*t**3),
        }


def cycles():
    rng = Random(591)
    vectors = list(vector_inputs())
    for lo, hi in [(Z-10, Z+10), (Z-1, Z), (Z, Z+1), (0, 2*Z), (Z, Z), (Z+1, Z)]:
        for delta in (-42, -40, -35, -20, -1, 0, 1, 19, 20, 21, 40, 41):
            vectors.append((max(0, lo+delta), lo, hi, Z+2))
    times = [(t, d) for d in (0, 1, 2, 100, 2**63, MAX_U64)
             for t in (0, 1, 100, 150, 200, 205, 2**63, MAX_U64)]
    for index, (x, lo, hi, step) in enumerate(vectors):
        t, d = times[index % len(times)] if index % 3 else (rng.getrandbits(64), rng.getrandbits(64))
        span = hi - lo
        wrap = ping = "e1"
        if valid(x, lo, hi):
            wrap = lo + (x-lo) % span if span > 0 else "e4"
            ping = hi-abs((x-lo) % (2*span)-span) if span > 0 else "e4"
        move = "e1"
        if valid(x, lo, step):
            move = "e9" if step < Z else x + max(Z-step, min(step-Z, lo-x))
        repeat = alternate = "e1"
        if valid(lo, hi):
            repeat = alternate = "e3"
            if d:
                phase = Fraction(t % d, d)
                yoyo = 1-abs(Fraction(t % (2*d), d)-1)
                repeat = Z + nearest(lo-Z+phase*span)
                alternate = Z + nearest(lo-Z+yoyo*span)
        yield (x, lo, hi, step, t, d), {
            "wrap": wrap, "ping pong": ping, "move": move,
            "repeat": repeat, "alternate": alternate,
        }


def paths():
    rng = Random(8143)
    samples = [(rng.randrange(2*Z+1), rng.randrange(2*Z+1),
                rng.randrange(2*Z+1), rng.randrange(2*Z+1), Z+rng.randint(0, S))
               for _ in range(1024)]
    for x in (*EDGE, Z+S//2, Z+S//2-1, Z+S//2+1):
        for y in (Z, Z+1, Z+S//2, Z+S-1, Z+S, MAX_U64):
            samples.append((0, 2*Z, x, Z, y))
            samples.append((0, Z, 2*Z, x, y))
    for a, b in product(range(Z-3, Z+4), repeat=2):
        samples.append((a, a, b, b, Z+S//2))
        samples.append((a, b, a, b, Z+S//2))
    for a, b, c, d, t in samples:
        q = cubic = "e1"
        if valid(a, b, c, t):
            v = Fraction(t-Z, S)
            u = 1-v
            q = Z+nearest(u*u*a+2*u*v*b+v*v*c-Z) if 0 <= v <= 1 else "e5"
            if valid(d):
                polynomial = u**3*a + 3*u*u*v*b + 3*u*v*v*c + v**3*d
                cubic = Z+nearest(polynomial-Z) if 0 <= v <= 1 else "e5"
        yield (a, b, c, d, t), {"quadratic": q, "cubic": cubic}


def spline_inputs():
    rng = Random(9866)
    for limit in (1, S, Z):
        for _ in range(160):
            yield (*[Z+rng.randint(-limit, limit) for _ in range(4)], Z+rng.randint(0, S))
    for a, b, c, d in product((0, Z-1, Z+1, 2*Z), repeat=4):
        for t in (0, 1, S//2, S-1, S):
            yield a, b, c, d, Z+t
    for i in range(5):
        for edge in EDGE + [Z+S+1]:
            sample = [Z]*5
            sample[i] = edge
            yield tuple(sample)


def spline_positions(a, b, c, d, t):
    # Hermite as a cubic Bezier with rational control points.
    u = 1-t
    p, q = a+c/3, b-d/3
    hermite = a*u**3 + 3*p*t*u**2 + 3*q*t*t*u + b*t**3
    # Recursive affine interpolation between knots -1, 0, 1 and 2.
    def blend(x, y, f):
        return x+(y-x)*f
    left, mid, right = blend(a,b,t+1), blend(b,c,t), blend(c,d,t-1)
    catmull = blend(blend(left,mid,(t+1)/2), blend(mid,right,t/2), t)
    return hermite, catmull


def splines():
    for sample in spline_inputs():
        a, b, c, d, t = (Fraction(value-Z, S) for value in sample)
        if not valid(*sample):
            hermite = catmull = "e1"
        elif not 0 <= t <= 1:
            hermite = catmull = "e5"
        else:
            hermite, catmull = map(encoded, spline_positions(a, b, c, d, t))
        yield sample, {"Hermite": hermite, "Catmull-Rom": catmull}


def derivatives():
    for sample in spline_inputs():
        a, b, c, d, t = (Fraction(value-Z, S) for value in sample)
        def values(v):
            u = 1-v
            q = u**2*a + 2*u*v*b + v**2*c
            cubic = u**3*a + 3*u*u*v*b + 3*u*v*v*c + v**3*d
            return (*spline_positions(a, b, c, d, v), q, cubic)
        if not valid(sample[0], sample[1], sample[2], sample[4]):
            h = cat = q = cubic = "e1"
        elif not 0 <= t <= 1:
            h = cat = q = cubic = "e5"
        else:
            # The five-point stencil is exact for polynomials through
            # degree four. Evaluate without clipping or quantization.
            points = (values(t+j) for j in (-2, -1, 1, 2))
            h, cat, q, cubic = (encoded((w-8*x+8*y-z)/12)
                                for w, x, y, z in zip(*points))
        if not valid(sample[3]):
            h = cat = cubic = "e1"
        yield sample, {"Hermite": h, "Catmull-Rom": cat, "quadratic": q, "cubic": cubic}


def timing():
    rng = Random(2915)
    samples = [(Z+rng.randrange(S+1), Z+rng.randrange(S+1), Z+rng.randint(-2*S, 3*S),
                Z+rng.randrange(S+1), Z+rng.randint(-2*S, 3*S)) for _ in range(256)]
    controls = [(0, 0), (0, S), (S, 0), (S, S), (S//4, S//4),
                (420000, 580000), (-1, S), (S, S+1)]
    for x1, x2 in controls:
        for t in (-1, 0, 1, 2, 500, S//2-1, S//2, S//2+1, S-1, S, S+1):
            samples.append((Z+t, Z+x1, Z-S, Z+x2, Z+2*S))
    for x in EDGE:
        samples.extend(((Z, x, Z, Z, Z), (Z, Z, x, Z, Z), (x, Z, Z, Z, Z)))
    for a, b, c, d, e in samples:
        parameter = value = "e1"
        if valid(a, b, d):
            if not (Z <= b <= Z+S and Z <= d <= Z+S):
                parameter = "e4"
            elif not Z <= a <= Z+S:
                parameter = "e5"
            else:
                # Rational bisection in [0, 1]. The polynomial is monotone
                # even with reversed abscissae such as x1=1 and x2=0.
                lo, hi = Fraction(0), Fraction(1)
                for _ in range(90):
                    v = (lo+hi)/2
                    u = 1-v
                    x = 3*u*u*v*(b-Z) + 3*u*v*v*(d-Z) + v**3*S
                    if x <= a-Z:
                        lo = v
                    else:
                        hi = v
                parameter = Z+nearest(lo*S)
            if valid(c, e):
                if isinstance(parameter, str):
                    value = parameter
                else:
                    v = Fraction(parameter-Z, S)
                    u = 1-v
                    value = Z+nearest(3*u*u*v*(c-Z)+3*u*v*v*(e-Z)+v**3*S)
        yield (a, b, c, d, e), {"inverse": parameter, "ease": value}


def turns():
    rng = Random(51428)
    values = EDGE + [Z-S//2, Z+S//2, Z+1, Z+S-1, Z+180, Z-180, Z+S//4]
    samples = [(a, b, Z+S//2) for a, b in product(values, repeat=2)]
    samples.extend((Z-S//4, Z+S//4, t) for t in values)
    samples.extend((rng.randrange(2*Z+1), rng.randrange(2*Z+1),
                    Z+rng.randint(0, S)) for _ in range(512))
    for a, b, t in samples:
        phase = (a-Z) % S
        delta = (b-a) % S
        if delta > S//2:
            delta -= S
        angle = "e1"
        if valid(a, b, t):
            p = Fraction(t-Z, S)
            angle = Z + math.floor(phase+delta*p+Fraction(1, 2)) % S if 0 <= p <= 1 else "e5"
        yield (a, b, t), {
            "wrap": Z+phase if valid(a) else "e1",
            "from degrees": encoded(Fraction(a-Z, 360*S)) if valid(a) else "e1",
            "to degrees": encoded(Fraction((a-Z)*360, S)) if valid(a) else "e1",
            "short delta": Z+delta if valid(a, b) else "e1",
            "lerp": angle,
        }


def waves():
    rng = Random(9253)
    samples = EDGE + [rng.randint(0, 2*Z) for _ in range(1024)]
    for q in range(-8, 9):
        samples.extend(Z+q*(S//4)+d for d in range(-5, 6))
    for a in samples:
        angle = math.tau*((a-Z) % S)/S
        yield (a,), {
            "sine": Z + round(S*math.sin(angle)) if valid(a) else "e1",
            "cosine": Z + round(S*math.cos(angle)) if valid(a) else "e1",
        }


def headings():
    def angle(x, y):
        if not x and not y:
            return "e3"
        ticks = round(math.atan2(y, x) * S/math.tau)
        tolerance = 0 if not x or not y or abs(x) == abs(y) else 1
        return Near(Z+ticks, tolerance)
    vectors = list(vector_inputs())
    # The heading benchmark found a near-tie at 110131.500000016 ticks.
    vectors.append((Z+25453, Z+21092, Z, Z))
    # Probe on both sides of angular rounding boundaries.
    for k in (1, 1200, 50000, 125000, 249999, 250000):
        half_angle = (k-.5)*math.tau/S
        for delta in (-2, -1, 0, 1, 2):
            x = round((Z-3)*math.cos(half_angle))
            y = round((Z-3)*math.sin(half_angle)) + delta
            vectors.append((Z+x, Z+y, Z, Z))
    for a, b, c, d in vectors:
        yield (a, b, c, d), {
            "atan2": angle(a-Z, b-Z) if valid(a, b) else "e1",
            "heading": angle(c-a, d-b) if valid(a, b, c, d) else "e1",
        }


def rotation():
    rng = Random(79119)
    samples = [(*inputs, Z+rng.randrange(-S, S)) for inputs in vector_inputs()]
    samples.extend((Z+3, Z+4, Z, Z, a) for a in EDGE)
    for angle in (Z, Z-S//4, Z+S//2, Z+S//4):
        for x, y in product(EDGE, repeat=2):
            samples.append((x, y, 0, 2*Z, angle))
    for x, y, cx, cy, t in samples:
        rx = ry = "e1"
        if valid(x, y, cx, cy, t):
            phase = (t-Z) % S
            if phase % (S//4) == 0:
                cosine, sine = [(1, 0), (0, 1), (-1, 0), (0, -1)][phase//(S//4)]
                tolerance = 0
            else:
                theta = phase*math.tau/S
                cosine, sine = math.cos(theta), math.sin(theta)
                tolerance = 1 if max(abs(x-cx), abs(y-cy)) <= 10**10 else 32
            def result(value):
                ticks = nearest(value-Z)
                return Near(Z+ticks, tolerance) if abs(ticks) <= Z else "e2"
            rx = result(cx + (x-cx)*cosine - (y-cy)*sine)
            ry = result(cy + (x-cx)*sine + (y-cy)*cosine)
        yield (x, y, cx, cy, t), {"rotated x": rx, "rotated y": ry}


def inverse():
    rng = Random(4417)
    samples = []
    for m in (1, S, 1000*S, Z):
        for _ in range(160):
            samples.append(tuple(rng.randint(-m, m) for _ in range(4)) +
                           tuple(rng.randint(-Z, Z) for _ in range(4)))
    for scale in (0, 1, -1, S, -S, Z, -Z):
        for offset in (1, -1, S, -S, Z, -Z):
            samples.append((scale, 0, 0, scale, 0, 0, offset, -offset))
            samples.append((scale, 0, 0, scale, Z, -Z, -offset, offset))
            samples.append((scale, scale, scale, scale, 0, 0, offset, -offset))
    samples.extend(((Z, Z-1, Z-1, Z-2, 0, 0, 1, 1),
                    (Z-1, Z, Z-2, Z-1, 0, 0, 1, 1),
                    (2*S, 0, 0, 2*S, 0, 0, 1, -1)))
    for i in range(8):
        sample = [S]*8
        sample[i] = MAX_U64-Z
        samples.append(sample)
    for sample in samples:
        a, b, c, d, tx, ty, x, y = sample
        inputs = tuple(n+Z for n in sample)
        det = a*d - b*c
        if not valid(*inputs):
            cx = cy = "e1"
        elif not det:
            cx = cy = "e3"
        else:
            cx = encoded(Fraction((x-tx)*d - (y-ty)*b, det))
            cy = encoded(Fraction(a*(y-ty) - c*(x-tx), det))
        yield inputs, {"x": cx, "y": cy}


def projection():
    rng = Random(7120)
    samples = [(*v, rng.randint(0, 2*Z), rng.randint(0, 2*Z))
               for v in vector_inputs()]
    for x in EDGE:
        samples.extend([(Z, Z, Z+1, Z, x, Z), (Z, Z, Z+1, Z, Z, x),
                        (0, 2*Z, 2*Z, 0, x, x), (Z, Z, Z, Z, x, x)])
    # Half-tick ties of both signs, a long rail with tiny progress,
    # and projections beyond the range on one axis only.
    samples.extend([(0, 0, 2*Z, 2*Z, Z, Z+1), (2*Z, 2*Z, 0, 0, Z-1, Z),
                    (0, Z, 2*Z, Z, 1, 2*Z), (Z, 0, 2*Z, Z, 2*Z, 2*Z)])
    for ax, ay, bx, by, x, y in samples:
        inputs = (ax, ay, bx, by, x, y)
        if not valid(*inputs):
            line = segment = lx = ly = sx = sy = "e1"
        elif (ax, ay) == (bx, by):
            line = segment = lx = ly = "e3"
            sx, sy = ax, ay
        else:
            dx, dy = bx-ax, by-ay
            weight = Fraction((x-ax)*dx+(y-ay)*dy, dx*dx+dy*dy)
            line = encoded(weight)
            clipped = max(0, min(1, weight))
            segment = encoded(clipped)
            def point(t):
                return tuple(encoded(Fraction(a-Z+t*d, S)) for a, d in ((ax, dx), (ay, dy)))
            lx, ly = point(weight)
            sx, sy = point(clipped)
        yield inputs, {"line": line, "segment": segment, "line x": lx, "line y": ly,
                       "segment x": sx, "segment y": sy}


def strokes():
    rng = Random(7132)
    samples = []
    for span in (3, 2**32, Z):
        for _ in range(256):
            coords = [Z+rng.randint(-span, span) for _ in range(6)]
            samples.append((*coords, Z+rng.randint(0, span)))
    for r in EDGE:
        samples.extend([(0, Z, 2*Z, Z, Z, 2*Z, r), (Z, Z, Z, Z, Z, r, r),
                        (0, 0, 2*Z, 2*Z, 2*Z, 0, r), (Z, Z, Z+1, Z+1, Z, Z+1, r)])
    # Tangent offsets in the interior and just past either end cap.
    for n in (1, S, 2**32, Z//5):
        for gap in (-1, 0, 1):
            samples.extend([(Z-3*n, Z-4*n, Z+3*n, Z+4*n, Z+4*n+gap, Z-3*n, Z+5*n),
                            (0, Z, Z, Z, Z+3*n, Z+4*n+gap, Z+5*n)])
    # The unrounded distance is positive, yet less than half a tick.
    samples.append((0, 0, 2*Z, 1, 1, 0, Z))
    for i in range(7):
        invalid = [Z]*7
        invalid[i] = MAX_U64
        samples.append(invalid)
    for ax, ay, bx, by, x, y, r in samples:
        inputs = ax, ay, bx, by, x, y, r
        distance = hit = "e1"
        if valid(*inputs[:6]):
            dx, dy = bx-ax, by-ay
            t = Fraction((x-ax)*dx+(y-ay)*dy, dx*dx+dy*dy or 1)
            t = min(1, max(0, t))
            squared = (ax+t*dx-x)**2 + (ay+t*dy-y)**2
            n = math.isqrt(math.floor(squared))
            ticks = n + (squared >= (n+Fraction(1, 2))**2)
            distance = Z+ticks if ticks <= Z else "e2"
            if valid(r):
                hit = "e9" if r < Z else int(squared <= (r-Z)**2)
        yield inputs, {"distance": distance, "capsule": hit}


def intersections():
    def cross(u, v):
        return u[0]*v[1] - u[1]*v[0]
    def diff(p, q):
        return p[0]-q[0], p[1]-q[1]
    def contains(a, b, x):
        return cross(diff(b, a), diff(x, a)) == 0 and all(
            min(p, q) <= coordinate <= max(p, q)
            for p, q, coordinate in zip(a, b, x))
    def hit(a, b, c, d):
        r, s, t = diff(b, a), diff(d, c), diff(c, a)
        determinant = cross(r, s)
        if determinant == 0:
            return int(contains(a,b,c) or contains(a,b,d) or contains(c,d,a) or contains(c,d,b))
        return int(0 <= Fraction(cross(t, s), determinant) <= 1
                   and 0 <= Fraction(cross(t, r), determinant) <= 1)
    def intersection(a, b, c, d):
        # Solve the two implicit line equations as an independent check.
        def implicit(p, q):
            return p[1]-q[1], q[0]-p[0], cross(p, q)
        u, v, w = implicit(a, b)
        i, j, k = implicit(c, d)
        det = u*j-v*i
        if not det:
            shared = {tuple(p) for p in (a, b, c, d) if contains(a,b,p) and contains(c,d,p)}
            segment = next(iter(shared)) if len(shared) == 1 else ("e3" if shared else "e10",)*2
            return "e3", "e3", *segment
        point = Fraction(v*k-w*j, det), Fraction(w*i-u*k, det)
        line = tuple(encoded((n-Z)/S) for n in point)
        segment = line if contains(a,b,point) and contains(c,d,point) else ("e10", "e10")
        return (*line, *segment)
    def triangle(a, b, c, d):
        r, s, t = diff(b, a), diff(c, a), diff(d, a)
        determinant = cross(r, s)
        if not determinant:
            return "e4"
        first, second = Fraction(cross(t, s), determinant), Fraction(cross(r, t), determinant)
        return int(first >= 0 and second >= 0 and first+second <= 1)
    rng = Random(34901)
    grid = [(0, 0), (0, 2*Z), (Z, Z), (2*Z, 0), (2*Z, 2*Z), (Z, Z+1)]
    samples = list(product(grid, repeat=4))
    for _ in range(256):
        samples.append([(rng.randint(0,2*Z), rng.randint(0,2*Z)) for _ in range(4)])
    samples.extend([((0,0), (Z,Z-1), (Z-1,Z-2), (Z-1,Z-1)),
                    ((Z,0), (0,0), (Z+1,0), (2*Z,0)),
                    ((Z,0), (0,0), (Z,0), (2*Z,0)),
                    ((0,0), (2*Z,0), (Z,0), (Z,0)),
                    ((0,0), (2*Z,2*Z), (Z-1,Z), (Z,Z-1)),
                    ((2*Z,0), (0,2*Z), (Z+1,Z), (Z,Z-1)),
                    ((0,0), (2*Z,2*Z-1), (0,1), (2*Z-1,2*Z-1)),
                    ((0,0), (2*Z,2*Z-1), (0,1), (2*Z,2*Z-1))])
    for i in range(4):
        points = list(grid[:4])
        points[i] = (MAX_U64, 0)
        samples.append(points)
    for points in samples:
        args = tuple(component for p in points for component in p)
        lx, ly, sx, sy = intersection(*points) if valid(*args) else ("e1",)*4
        yield args, {
            "crossing": hit(*points) if valid(*args) else "e1",
            "triangle": triangle(*points) if valid(*args) else "e1",
            "line x": lx, "line y": ly, "segment x": sx, "segment y": sy,
        }


def sampling():
    rng = Random(41259)
    samples = []
    for limit in (1, S, Z):
        for _ in range(160):
            triangle = tuple(Z+rng.randint(-limit, limit) for _ in range(6))
            values = tuple(rng.randint(0, 2*Z) for _ in range(3))
            point = tuple(rng.randint(0, 2*Z) for _ in range(2))
            samples.append((*point, *triangle, *values))
            samples.append((*triangle[:2], *triangle, *values))
    for point in ((Z, Z), (2*Z, 2*Z), (0, 0), (Z+1, Z-1)):
        for values in ((0, 0, 0), (2*Z, 2*Z, 2*Z), (0, 2*Z, 0), (Z-1,Z+1,Z)):
            # A determinant of -1 at full scale stresses signed cancellation.
            samples.append((*point, 0, 0, 2*Z, 2*Z-1, 2*Z-1, 2*Z-2, *values))
            samples.append((*point, 0, 0, 2*Z, 0, 0, 2*Z, *values))
    for i in range(11):
        sample = [Z, Z, 0, 0, 2*Z, 0, 0, 2*Z, Z+1, Z-1, Z]
        sample[i] = MAX_U64
        samples.append(sample)
    for values in ((Z+1, Z, Z), (Z-1, Z, Z), (Z, Z, Z+1)):
        samples.append((Z+1, Z, Z, Z, Z+2, Z, Z, Z+2, *values))
    for inputs in samples:
        x, y, ax, ay, bx, by, cx, cy, va, vb, vc = inputs
        # Solve P-A = b(B-A) + c(C-A), then recover the third weight.
        u, v, p, q = bx-ax, by-ay, cx-ax, cy-ay
        det = u*q-v*p
        if not valid(*inputs[:8]):
            a = b = c = sample = "e1"
        elif not det:
            a = b = c = sample = "e4"
        else:
            b = Fraction((x-ax)*q-(y-ay)*p, det)
            c = Fraction(u*(y-ay)-v*(x-ax), det)
            a = 1-b-c
            sample = encoded((va*a + vb*b + vc*c - Z)/S)
            a, b, c = map(encoded, (a, b, c))
        yield inputs, {"sample": sample if valid(va, vb, vc) else "e1",
                       "weight A": a, "weight B": b, "weight C": c}


def reflection():
    rng = Random(294522)
    samples = list(vector_inputs())
    for limit in (1, S, Z):
        for _ in range(256):
            samples.append((rng.randrange(2*Z+1), rng.randrange(2*Z+1),
                            Z+rng.randint(-limit, limit), Z+rng.randint(-limit, limit)))
    for nx, ny in ((0,0), (-1,1), (1,2), (2,1), (Z,-Z), (-Z,-Z), (-Z,Z-1)):
        samples.append((0, 2*Z, nx+Z, ny+Z))
        samples.append((Z-1, Z+1, nx+Z, ny+Z))
    for values in samples:
        x, y, a, b = (n-Z for n in values)
        if not valid(*values):
            rx = ry = "e1"
        elif not a and not b:
            rx = ry = "e3"
        else:
            factor = Fraction(2*(x*a+y*b), a*a+b*b)
            rx = encoded((x-factor*a)/S)
            ry = encoded((y-factor*b)/S)
        yield values, {"reflected x": rx, "reflected y": ry}


if __name__ == "__main__":
    groups = {"root": roots}
    groups["lengths"] = lengths
    groups["products"] = products
    groups["directions"] = directions
    groups["hits"] = hits
    groups["easing"] = easing
    groups["cycles"] = cycles
    groups["paths"] = paths
    groups["splines"] = splines
    groups["derivatives"] = derivatives
    groups["timing"] = timing
    groups["turns"] = turns
    groups["waves"] = waves
    groups["headings"] = headings
    groups["rotation"] = rotation
    groups["inverse"] = inverse
    groups["projection"] = projection
    groups["strokes"] = strokes
    groups["intersections"] = intersections
    groups["sampling"] = sampling
    groups["reflection"] = reflection
    count = sum(verify(sys.argv[1:], name, list(cases())) for name, cases in groups.items())
    print(f"{count} geometry and motion comparisons passed for {Path(sys.argv[-1]).name}")
