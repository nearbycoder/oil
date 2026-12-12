"""Run the numeric and bit probes with batches of unsigned word arguments."""
from itertools import islice
import subprocess

WIDTHS = (8, 16, 32, 64)
U64 = (1 << 64) - 1
LAST = 4194303
BAD_WIDTHS = (0, 1, 7, 9, 15, 24, 63, 65, U64)


def compare(command, inputs, names, oracle):
    run = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if run.returncode or run.stderr:
        raise AssertionError(f"probe exited {run.returncode}: {run.stderr}")
    lines = iter(run.stdout.splitlines())
    count = 0
    for row in inputs:
        values = oracle(*row)
        if len(values) != len(names):
            raise AssertionError(f"wrong number of expected results for {row}")
        for operation, expected in zip(names, values):
            actual = next(lines, None)
            if actual != str(expected):
                raise AssertionError(f"int_{operation} {row} expected {expected}, got {actual}")
            count += 1
    if next(lines, None) is not None:
        raise AssertionError("extra output from probe")
    return count


def batches(command, inputs, names, oracle):
    count = 0
    while batch := list(islice(inputs, 512)):
        args = [str(x) for row in batch for x in row]
        count += compare([*command, *args], batch, names, oracle)
    return count
