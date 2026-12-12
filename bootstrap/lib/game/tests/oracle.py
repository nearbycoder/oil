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


if __name__ == "__main__":
    {"clock": clock}[sys.argv[1]](sys.argv[2:])
