"""Optional local formatter comparison. All outputs must agree before timing."""
import argparse
import random
import statistics
import subprocess
import time
from pathlib import Path


def sources():
    yield "compiler", (Path(__file__).resolve().parents[3] / "oil.oil").read_bytes()
    yield "literal", b'fn huge()->bytes{"' + b"x" * 1048576 + b'"}'
    yield "utf8", b'fn text()->bytes{"' + "石油∞".encode() * 64000 + b'"}'
    yield "escapes", b"".join(b'fn s%d()->bytes{"a\\n"}\n' % n for n in range(12000))
    yield "functions", b"".join(b'fn f%d()->u64{if 0==0{1}else{2}}\n' % n for n in range(6000))


def measure(before, after, rounds):
    rng = random.Random(41)
    programs = [[before], [after]]
    for label, source in sources():
        reference = subprocess.check_output([before], input=source, timeout=20)
        assert subprocess.check_output([after], input=source, timeout=20) == reference, label
        samples = [[], []]
        order = [0, 1]
        for _ in range(rounds):
            rng.shuffle(order)
            for index in order:
                start = time.perf_counter_ns()
                result = subprocess.check_output(programs[index], input=source, timeout=20)
                elapsed = time.perf_counter_ns() - start
                assert result == reference, (label, index)
                samples[index].append(elapsed / 1_000_000)
        old, new = map(statistics.median, samples)
        print(f"{label:12} {len(source):8} bytes   {old:8.3f} ms   {new:8.3f} ms")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before")
    cli.add_argument("after")
    cli.add_argument("--rounds", type=int, default=13)
    args = cli.parse_args()
    if args.rounds <= 0:
        cli.error("rounds must be positive")
    measure(args.before, args.after, args.rounds)
