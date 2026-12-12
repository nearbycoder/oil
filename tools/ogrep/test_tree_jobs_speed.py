"""Measure opt-in directory workers against an equivalent single-worker run.

Each command reads the same log tree. Native output order is unspecified
under parallelism, so compare complete record multisets after each run.
"""

import argparse
import json
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


def fixtures(root):
    jobs = []
    # The two scales make process startup overhead visible separately from
    # scanning throughput. Every file starts and ends at a record boundary.
    block = (b"normal row " + b"a" * 113 + b"\n") * 16 + b"urgent: signal 123\n"
    for label, files, size in [("small", 8, 4096), ("large", 16, 4 << 20)]:
        folder = root / label
        folder.mkdir()
        payload = block * (size // len(block))
        for i in range(files):
            (folder / f"{i:02}.log").write_bytes(payload)
        jobs.append((label, files * len(payload), ["-Fc", "urgent"]))
        if label == "large":
            jobs.append((label, files * len(payload), ["-c", "urgent: signal [0-9]+"]))
            jobs.append((label, files * len(payload), ["-l", "not present"]))
    return jobs


def measure(root, tools, case, rounds):
    name, size, options = case
    env = dict(os.environ, LC_ALL="C", HOME=str(root), XDG_CONFIG_HOME=str(root))
    keys = list(tools)
    timings = {key: [] for key in keys}

    def run(key):
        start = time.perf_counter_ns()
        proc = subprocess.run(
            [*tools[key], "--no-ignore-parent", *options, name],
            capture_output=True, cwd=root, env=env, timeout=60,
        )
        elapsed = (time.perf_counter_ns() - start) / 1e6
        if proc.returncode not in (0, 1) or proc.stderr:
            raise RuntimeError((key, options, proc.returncode, proc.stderr[:1024]))
        return elapsed, (proc.returncode, sorted(proc.stdout.splitlines(keepends=True)))

    _, expected = run("rg-1")
    for i in range(rounds + 1):
        offset = i % len(keys)
        for key in keys[offset:] + keys[:offset]:
            elapsed, output = run(key)
            if output != expected:
                raise RuntimeError(f"{key} disagrees with rg for {options} in {name}")
            if i:
                timings[key].append(elapsed)
    return {
        "input": name, "bytes": size, "options": options,
        "status": expected[0], "records": len(expected[1]),
        "median_ms": {key: round(statistics.median(values), 3) for key, values in timings.items()},
        "samples_ms": timings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ogrep", type=Path, default=Path(__file__).resolve().parents[2] / "out/bin/ogrep")
    parser.add_argument("--workers", type=int, choices=range(2, 9), default=4)
    parser.add_argument("--rounds", type=int, default=9)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    tools = {}
    for workers in (1, args.workers):
        tools[f"rg-{workers}"] = ["rg", "--no-config", f"-j{workers}"]
        tools[f"ogrep-{workers}"] = [str(args.ogrep.resolve()), f"-j{workers}"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        results = [measure(root, tools, case, args.rounds) for case in fixtures(root)]
    print(json.dumps({"tools": tools, "cases": results}))


if __name__ == "__main__":
    main()
