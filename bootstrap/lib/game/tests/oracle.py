"""Run a standalone Oil probe with deterministic inputs and reference outputs."""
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


if __name__ == "__main__":
    {"clock": clock, "random": random_stream, "input": inputs}[sys.argv[1]](sys.argv[2:])
