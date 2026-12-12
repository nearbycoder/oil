"""Check and time two locally built ogrep executables on regular stdin."""

import argparse
from pathlib import Path
from statistics import median
import subprocess
import tempfile
from time import perf_counter_ns


def compare(programs, stride, repeats):
    # The two source inputs from bench/run.py. Each selected row has
    # exactly two hits, so both expected counts are independent of ogrep.
    with tempfile.TemporaryFile() as source:
        for i in range(500_000):
            if i % stride == 0:
                row = f"pub fn record_{i}(x: usize) -> usize {{ x + 1 }} // fn alias\n"
            else:
                row = f"    let offset_{i}: usize = size.saturating_sub(window.len());\n"
            source.write(row.encode())
        rows = len(range(0, 500_000, stride))
        for mode, count in (("-c", rows), ("--count-matches", 2 * rows)):
            samples = [[], []]
            for trial in range(repeats + 1):
                for index in ((0, 1) if trial % 2 == 0 else (1, 0)):
                    source.seek(0)
                    command = [programs[index], "-F", mode, "fn "]
                    start = perf_counter_ns()
                    output = subprocess.check_output(command, stdin=source)
                    elapsed = perf_counter_ns() - start
                    if output != f"{count}\n".encode():
                        raise ValueError(f"{command} expected {count}, received {output!r}")
                    if trial:
                        samples[index].append(elapsed / 1e6)
            before, after = map(median, samples)
            print(f"1 in {stride:<2} {mode:<15} {count:6}  {before:8.3f}  {after:8.3f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--repeats", type=int, default=8)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    programs = [path.resolve(strict=True) for path in (args.before, args.after)]
    print("Hit rate Mode             Count    Before     After")
    for stride in (17, 2):
        compare(programs, stride, args.repeats)
