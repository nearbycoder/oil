"""Optional local timing check of two heading executables on one CPU."""
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import time


def digest(free, values):
    cardinal = (0, 500000, -250000, 250000, 125000, -375000, -125000, 375000)
    result = 0
    differences = 0
    for i, raw in zip(range(65536), values.splitlines(), strict=True):
        if free:
            x, y = i+1, (i*127) % 65537 + 1
            if i % 8 in (2, 3):
                x, y = y, x
            if i % 2:
                x = -x
            if i % 4 in (1, 2):
                y = -y
            ticks = round(math.atan2(y, x)*1_000_000/math.tau)
        else:
            ticks = cardinal[i % 8]
        delta = abs(int(raw) - 10**12 - ticks)
        if delta > (1 if free else 0):
            raise AssertionError(f"{i} heading error of {delta} ticks")
        differences += delta != 0
        result = ((result ^ int(raw))*16777619) % 2**64
    return f"{result}\n".encode(), differences


def compare(before, after):
    reports = {}
    for group, options in (("eight_way", []), ("free", ["free"])):
        tools = {"before": before, "after": after}
        # Compare every actual angle with its reference outside timing.
        readings = [subprocess.check_output([path, group, "dump"], timeout=15)
                    for path in tools.values()]
        if readings[0] != readings[1]:
            raise AssertionError(f"{group} implementations disagree")
        wanted, differences = digest(bool(options), readings[0])
        samples = {name: [] for name in tools}
        for i in range(8):
            order = list(tools)
            if i % 2:
                order.reverse()
            for name in order:
                start = time.perf_counter_ns()
                actual = subprocess.check_output([tools[name], *options], timeout=15)
                delta = (time.perf_counter_ns()-start)/1e6
                if actual != wanted:
                    raise AssertionError(f"{group} {name} got {actual!r}, expected {wanted!r}")
                if i:
                    samples[name].append(delta)
        reports[group] = {
            "digest": int(wanted),
            "one_tick_differences": differences,
            "samples_ms": samples,
            "medians_ms": {key: statistics.median(row) for key, row in samples.items()},
        }
    print(json.dumps(reports, indent=2))


if __name__ == "__main__":
    compare(*[Path(path).resolve() for path in sys.argv[1:]])
