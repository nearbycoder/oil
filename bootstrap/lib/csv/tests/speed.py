"""Local conversion experiment. Every timed byte is checked after the run."""
import argparse
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


def fixtures():
    yield "short", b"11,22,33,44\n" * 65536
    yield "text", (b"id," + b"abcd" * 127 + b",n\n") * 2048
    yield "quoted", (b'id,"' + b"a,b\n" * 127 + b'",n\n') * 2048
    yield "sparse", (b'1,"' + b'a' * 251 + b'""' + b'b' * 251 + b'"\n') * 2048
    yield "escapes", (b'1,"' + b'a""b' * 127 + b'"\n') * 2048


def run(exe, source, dest, expected):
    source.seek(0)
    dest.seek(0)
    dest.truncate()
    start = time.perf_counter_ns()
    subprocess.run([exe], stdin=source, stdout=dest, check=True)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    dest.seek(0)
    if dest.read() != expected:
        raise ValueError(f"Incorrect conversion by {exe}")
    return elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="+", help="one or more built convert examples")
    parser.add_argument("--trials", type=int, default=11)
    args = parser.parse_args()
    if args.trials <= 0:
        parser.error("trials must be positive")
    rng = random.Random(94486)
    programs = [exe.resolve() for exe in args.binary]
    for name, data in fixtures():
        results = {exe: [] for exe in programs}
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as dest:
            source.write(data)
            for exe in programs:
                run(exe, source, dest, data)
            for _ in range(args.trials):
                order = programs[:]
                rng.shuffle(order)
                for exe in order:
                    results[exe].append(run(exe, source, dest, data))
        for exe, samples in results.items():
            ms = statistics.median(samples)
            rate = len(data) * 1000 / (ms * 1048576)
            print(f"{name:8} {exe.name:16} {ms:8.2f} ms {rate:8.1f} MiB/s")


if __name__ == "__main__":
    main()
