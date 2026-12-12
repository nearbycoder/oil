"""Run a standalone Oil probe with deterministic inputs and reference outputs."""
from fractions import Fraction
import random
import subprocess
import sys

MAX = 2**64 - 1
NS = 10**9


def check(program, args, expected):
    proc = subprocess.run([*program, *map(str, args)], capture_output=True,
                          text=True, check=True, timeout=10)
    lines = proc.stdout.splitlines()
    expected = list(map(str, expected))
    if lines != expected:
        for i, pair in enumerate(zip(expected, lines)):
            if pair[0] != pair[1]:
                raise AssertionError(f"line {i + 1}: expected {pair[0]}, got {pair[1]}")
        raise AssertionError(f"expected {len(expected)} lines, got {len(lines)}")
    if proc.stderr:
        raise AssertionError(proc.stderr)


def clock(program):
    rng = random.Random(215)
    cases = [(NS - 1, MAX, NS, 2**32 - 1), (0, 1, 0, 0), (0, MAX, NS + 1, 5),
             (NS, MAX, 1, 2), (0, 1, 1, 2**32), (0, NS, 60, 60),
             (0, NS, 60, 0), (0, 0, 60, 0), (0, MAX, 1, 2**32 - 1)]
    for hz in (1, 59, 60, 144, 1000, NS - 1, NS):
        for _ in range(20):
            phase = rng.randrange(NS)
            until = (NS - phase + hz - 1) // hz
            for ns in (until - 1, until, rng.randrange(MAX), rng.randrange(NS)):
                cases.append((phase, ns, hz, rng.choice((0, 1, 8, 2**32 - 1))))
    expected = []
    for phase, ns, hz, cap in cases:
        if not (phase < NS and 1 <= hz <= NS):
            expected.extend(("e1", "e1"))
            continue
        expected.append((NS - phase + hz - 1) // hz)
        if cap >= 2**32:
            expected.append("e1")
            continue
        due, tail = divmod(phase + ns * hz, NS)
        expected.extend((min(cap, due), tail, int(due > cap)))
    check(program, [x for case in cases for x in case], expected)


def random_stream(program):
    modulus = 2**31 - 1
    rng = random.Random(330)
    cases = [(1, 10000, 6), (0, 0, 0), (modulus, MAX, modulus),
             (MAX, MAX, modulus - 1), (12, 123, 1), (4, 15, MAX)]
    for _ in range(100):
        cases.append((rng.randrange(MAX), rng.randrange(MAX), 2**30))
    expected = ["e1"] * 4 + [1, "e2", 0, "e1", "e1", 1]
    for seed, jumps, limit in cases:
        state = seed % modulus or 1
        expected.append(state)
        state = (state * pow(48271, jumps, modulus)) % modulus
        if (seed, jumps) == (1, 10000):
            assert state == 399268537
        expected.append(state)

        def below(bound):
            nonlocal state
            if not 0 < bound < modulus:
                return "e1"
            while True:
                state = 48271 * state % modulus
                if (state - 1) // bound < (modulus - 1) // bound:
                    return (state - 1) % bound

        expected.extend(below(limit) for _ in range(8))
        expected.append(state)
        values = [MAX - n for n in range(12)]
        for pos in range(10, 1, -1):
            other = 1 + below(pos)
            values[pos], values[other] = values[other], values[pos]
        expected.extend([10, *values, state])
    check(program, [x for case in cases for x in case], expected)


def inputs(program):
    rng = random.Random(431)
    all_buttons = 2**21 - 1
    events = [(1, 1), (1, 1), (2, 1), (3, 0), (1, all_buttons),
              (2, all_buttons), (1, all_buttons), (3, 0), (3, 0),
              (2, 1), (1, 1), (0, 0), (3, 0)]
    events += [(rng.randrange(4), rng.randrange(2**21)) for _ in range(400)]
    expected = ["e1"] * 6 + [MAX // 2]
    for age in range(13):
        expected.extend([int(age in (1, 5, 8, 11)), int(age == 1), int(age == 1)])

    held, pressed, released = set(), set(), set()
    for kind, mask in events:
        buttons = {2**i for i in range(21) if mask & 2**i}
        new = [buttons, held | buttons, held - buttons, held - buttons][kind]
        pressed.update(new - held)
        released.update(held - new)
        held = new
        expected.extend((sum(held), sum(pressed), sum(released),
                         0 if 1 not in held else 1 if 1 in pressed else 16))
        if kind == 3:
            pressed.clear()
            released.clear()
    check(program, [x for pair in events for x in pair], expected)


def collision(x, y, w, h, end_x, end_y, bx, by, bw, bh):
    """Intersect the open slabs traced by the origin of the moving box."""
    lo, hi, axes = 0, float("inf"), 0
    for axis, origin, speed, left, right in (
        (1, x, end_x - x, bx - w, bx + bw),
        (2, y, end_y - y, by - h, by + bh),
    ):
        if speed == 0:
            if not left < origin < right:
                return 0, None
            continue
        enter, leave = sorted((Fraction(left - origin, speed), Fraction(right - origin, speed)))
        if enter > lo:
            lo, axes = enter, axis
        elif enter == lo:
            axes |= axis
        hi = min(hi, leave)
    if lo > 1 or lo >= hi:
        return 0, None
    return axes or 4, Fraction(lo)


def sweeps(program):
    rng = random.Random(213)
    limit = 2**30 - 1
    cases = [
        [0, 0, 1, 1, 9, 9, 5, 3, 1, 1],       # graze
        [0, 0, 1, 1, 9, 9, 5, 5, 1, 1],       # corner entry
        [0, 0, 1, 1, 9, 9, 10, 10, 1, 1],     # at destination
        [2, 2, 2, 2, 3, 3, 4, 4, 3, 3],       # touching, moving in
        [4, 4, 3, 3, 6, 6, 2, 2, 2, 2],       # moving away
        [0, 0, 1, 1, limit, 0, limit, 0, 1, 1],
        [limit, limit, 1, 1, 0, 0, 0, 0, 1, 1],
        [0, 0, 1, 1, limit, limit - 1, limit, limit - 1, 1, 1],
        [limit] * 10,
    ]
    for index in range(10):
        for invalid in ([limit + 1, MAX, 0] if index in (2, 3, 8, 9) else [limit + 1, MAX]):
            case = [1] * 10
            case[index] = invalid
            cases.append(case)
    for x in range(5):
        for y in range(5):
            for ex in range(5):
                for ey in range(5):
                    cases.append([x, y, 1, 1, ex, ey, 2, 2, 1, 1])
    for bound in (7, limit):
        for _ in range(350):
            cases.append([rng.randint(int(i in (2, 3, 8, 9)), bound) for i in range(10)])

    for start in range(0, len(cases), 250):
        batch = cases[start:start + 250]
        output = subprocess.check_output(
            [*program, *(str(v) for row in batch for v in row)], text=True, timeout=10)
        values = iter(output.splitlines())
        previous = None
        for case in batch:
            if max(case) > limit or min(case[i] for i in (2, 3, 8, 9)) == 0:
                assert next(values) == "e1", case
                continue
            axes, time = collision(*case)
            observed, n, d, earlier = (int(next(values)) for _ in range(4))
            assert observed == axes, (case, axes, observed)
            if time is None:
                assert (n, d) == (0, 0), case
            else:
                assert d > 0 and Fraction(n, d) == time, (case, time, n, d)
            assert earlier == (time is not None and (previous is None or time < previous)), case
            previous = time
        assert next(values, None) is None


def neighbors(width, tiles, tile):
    x, y = tile % width, tile // width
    for cx, cy in ((x, y-1), (x+1, y), (x, y+1), (x-1, y)):
        if tiles[tile] == "1" or not (0 <= cx < width and 0 <= cy < len(tiles) // width):
            yield "e3"
        else:
            target = cy * width + cx
            yield "e3" if tiles[target] == "1" else target


def shortest(width, tiles, start):
    # Independent forward search per actor. Visit moves in tie-break order.
    seen = {start}
    paths = [(start,)]
    for path in paths:
        if tiles[path[-1]] == "2":
            return len(path) - 1, path[1] if len(path) > 1 else start
        for pos in neighbors(width, tiles, path[-1]):
            if pos != "e3" and pos not in seen:
                seen.add(pos)
                paths.append((*path, pos))
    return "e3", "e3"


def navigation(program):
    rng = random.Random(765)
    grids = [(1, "2"), (1, "1"), (1, "0"), (1, "200010200"),
             (8, "01000002"), (3, "020202020"), (4, "22222222"),
             (3, "200111000")]
    for _ in range(48):
        w, h = rng.randrange(1, 11), rng.randrange(1, 11)
        grids.append((w, "".join(rng.choices("000001112", k=w*h))))
    expected = [4194303] + ["e1"] * 5 + ["e2"] * 3 + [47]
    for width, tiles in grids:
        routes = [shortest(width, tiles, pos) for pos in range(len(tiles))]
        expected.append(sum(distance != "e3" for distance, _ in routes))
        for pos, (distance, step) in enumerate(routes):
            expected.extend((tiles[pos], distance, step, *neighbors(width, tiles, pos)))
        expected.append(103)
    check(program, [x for grid in grids for x in grid], expected)


if __name__ == "__main__":
    {"clock": clock, "random": random_stream, "input": inputs,
     "sweep": sweeps, "nav": navigation}[sys.argv[1]](sys.argv[2:])
