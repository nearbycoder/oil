"""Collect adjacent pairs against two baselines on a single Linux x64 CPU."""

import argparse
import json
import os
import platform
import random
import subprocess
import tempfile
from pathlib import Path

from bench import selfhost
from . import verify
from .verify import guard, original

HERE = Path(__file__).resolve().parent
BASELINES = ("previous", "early")
RUNS = {"main": (64, 61828), "repeat": (32, 61829)}


def design(run):
    copies, shuffle = RUNS[run]
    return dict(schema="oil.checker-spans-next.v1", run=run, copies=copies, shuffle=shuffle,
                clock="perf_counter_ns", warmups=guard.WARMUPS, steady=guard.STEADY,
                retries=0, discarded=0)


def schedule(jobs, run):
    # Same factorial design as guard.schedule, with a smaller independent
    # repeat. A is always the named baseline, B the current stage.
    copies, seed = RUNS[run]
    keys = [f"{base}/{job}" for base in BASELINES for job in jobs]
    if copies == guard.COPIES:
        return guard.schedule(keys, seed)
    rng = random.Random(seed)
    rows = {}
    for key in keys:
        orders = ["AA", "AB", "BA", "BB"] * (copies // 4)
        rng.shuffle(orders)
        for i, (created, first) in enumerate(orders):
            warm = rng.choices("AB", k=guard.WARMUPS)
            steady = rng.sample("AB" * (guard.STEADY // 2), guard.STEADY)
            rows[i, key] = [i, key, created, first + "".join(warm + steady), rng.choice("AB")]
    return [rows[i, key] for i in range(copies) for key in rng.sample(keys, len(keys))]


def copies(work, rows):
    # Use the original byte-checked copy routine. Both sets of files remain
    # live throughout, including two independent sets of current compilers.
    pairs = [None] * len(rows)
    for base in BASELINES:
        directory = work / f"pair-{base}"
        directory.mkdir()
        (directory / "A").symlink_to(work / base)
        (directory / "B").symlink_to(work / "current")
        indices = [i for i, row in enumerate(rows) if row[1].startswith(base + "/")]
        paths = original.copies(directory, [rows[i] for i in indices])
        for i, pair in zip(indices, paths, strict=True):
            pairs[i] = pair
    return pairs


def stamp(cpus):
    # First eight /proc/stat fields. Sample between blocks, outside timing.
    accounting = {}
    for line in Path("/proc/stat").read_text().splitlines():
        fields = line.split()
        if fields and fields[0] in cpus:
            accounting[fields[0]] = list(map(int, fields[1:9]))
    return dict(guard.stamp(), cpu=accounting)


def collect(work, report, args):
    jobs, hits, inputs = verify.prepare(work)
    outputs, evidence = verify.preflight(work, jobs, hits, inputs)
    env = guard.original.environment(work, args.core)
    env["isolated_cpus"] = Path("/sys/devices/system/cpu/isolated").read_text().strip()
    cpus = {f"cpu{i}" for i in env["siblings"].split(",") if i.isdigit()}
    cpus.add(f"cpu{args.core}")
    helper = None
    if args.counters:
        helper = work / "count"
        subprocess.run(["cc", "-O2", guard.COUNTER, "-o", helper], check=True)
    rows = schedule(jobs, args.run)
    pairs = copies(work, rows)
    report.update(design(args.run), **inputs, evidence=evidence, environment=env, rows=rows, blocks=[],
                  counter_sha256=selfhost.sha(guard.COUNTER.read_bytes()) if helper else None)

    def launch(i, side, index, counter=None):
        _, key = rows[i][1].split("/", 1)
        case, mode = jobs[key]
        return original.sample(work / case.name, pairs[i][side], case, mode, outputs[key],
                               f"image-{i:04}-{side}-{index}", counter)

    for i, row in enumerate(rows):
        if i % (len(BASELINES) * len(jobs)) == 0:
            if os.sched_getaffinity(0) != {args.core}:
                raise ValueError("CPU affinity changed")
            report["blocks"].append(stamp(cpus))
            if row[0] % 8 == 0:
                print(f"{args.run} block {row[0]} at {report['blocks'][-1]['utc']}", flush=True)
        times = {"A": [], "B": []}
        row.extend(times.values())
        for index, first in enumerate(row[3]):
            for side in guard.ordered(first):
                times[side].append(launch(i, side, index))
    report["end"] = stamp(cpus)
    if helper:
        print(f"{args.run} counts at {report['end']['utc']}", flush=True)
        for i, row in enumerate(rows):
            counts = {s: launch(i, s, "c", helper) for s in guard.ordered(row[4])}
            row.extend([counts["A"], counts["B"]])
        report["counter_end"] = stamp(cpus)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", choices=RUNS)
    parser.add_argument("output", type=Path, help="new report, never overwritten")
    parser.add_argument("--core", type=int, default=20)
    parser.add_argument("--counters", action="store_true", help="separate user-mode count pass")
    args = parser.parse_args()
    if (platform.system() != "Linux" or platform.machine() != "x86_64"
            or args.core not in os.sched_getaffinity(0)):
        parser.error("requires Linux x64 and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp, args.output.open("x") as out:
        report = {}
        try:
            collect(Path(tmp).resolve(), report, args)
        except Exception as exc:
            report["failure"] = str(exc)
            raise
        finally:
            rows = report.pop("rows", [])
            out.write(json.dumps(report, allow_nan=False, indent=2)[:-2] + ',\n  "rows": [\n')
            out.write(",\n".join("    " + json.dumps(row, separators=(",", ":")) for row in rows))
            out.write("\n  ]\n}\n")


if __name__ == "__main__":
    main()
