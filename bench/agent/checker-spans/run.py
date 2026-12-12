"""Measure independent pairs of Linux x64 compilers on fixed local sources."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path
from time import perf_counter_ns

from bench import selfhost
from . import verify
from .verify import guard

HERE = Path(__file__).resolve().parent
SHUFFLE = 61827
DESIGN = dict(schema="oil.checker-spans.v1", clock="perf_counter_ns", copies=guard.COPIES,
              warmups=guard.WARMUPS, steady=guard.STEADY, shuffle=SHUFFLE)


def copies(work, rows):
    # New files, never links. Hold every file until the study is over.
    stages = {s: (work / s / selfhost.X64).read_bytes() for s in "AB"}
    pairs, inodes = [], set()
    for i, row in enumerate(rows):
        paths = {s: work / f"oil-{i:04}-{s}" for s in "AB"}
        for side in guard.ordered(row[2]):
            path = paths[side]
            with path.open("xb") as out:
                out.write(stages[side])
            path.chmod(0o700)
            inode = path.stat().st_ino
            if inode in inodes or path.read_bytes() != stages[side]:
                raise ValueError(f"failed to make independent copy {path}")
            inodes.add(inode)
        pairs.append(paths)
    return pairs


def sample(directory, compiler, case, mode, expected, name, counter=None):
    command = [compiler, *verify.arguments(case, mode, name)]
    if counter:
        command.insert(0, counter)
    # Use a blocking wait. Timeout polling distorts short processes.
    start = perf_counter_ns()
    proc = subprocess.run(command, cwd=directory, env={}, stdin=subprocess.DEVNULL, capture_output=True)
    value = perf_counter_ns() - start
    if proc.returncode or proc.stderr:
        raise ValueError(f"failed sample: {proc}")
    out = proc.stdout
    if counter:
        # The helper emits a line after the child (one JSON line for check).
        out, separator, counts = out.removesuffix(b"\n").rpartition(b"\n")
        out += separator
        value = list(map(int, counts.split()))
        if len(value) != 5 or min(value[:2]) <= 0 or min(value) < 0:
            raise ValueError(f"unexpected counters {counts}")
    if mode == "build":
        image = directory / name
        if out or not os.access(image, os.X_OK) or image.read_bytes() != expected:
            raise ValueError(f"unexpected ELF from {compiler} on {case.name}")
        image.unlink()
    elif out != expected:
        raise ValueError(f"unexpected check from {compiler} on {case.name}: {out!r}")
    return value


def collect(work, report, core, counters):
    jobs, hits, inputs = verify.prepare(work)
    outputs, evidence = verify.preflight(work, jobs, hits)
    env = guard.original.environment(work, core)
    env["isolated_cpus"] = Path("/sys/devices/system/cpu/isolated").read_text().strip()
    if counters:
        subprocess.run(["cc", "-O2", guard.COUNTER, "-o", work / "count"], check=True)
    rows = guard.schedule(jobs, SHUFFLE)
    pairs = copies(work, rows)
    report.update(DESIGN, **inputs, evidence=evidence, environment=env, rows=rows, blocks=[],
                  counter_sha256=selfhost.sha(guard.COUNTER.read_bytes()) if counters else None)

    def launch(i, side, index, helper=None):
        key = rows[i][1]
        case, mode = jobs[key]
        return sample(work / case.name, pairs[i][side], case, mode, outputs[key],
                      f"image-{i:04}-{side}-{index}", helper)

    for i, row in enumerate(rows):
        if i % len(jobs) == 0:
            if os.sched_getaffinity(0) != {core}:
                raise ValueError("CPU affinity changed")
            report["blocks"].append(guard.stamp())
        times = {"A": [], "B": []}
        row.extend(times.values())
        for index, first in enumerate(row[3]):
            for side in guard.ordered(first):
                times[side].append(launch(i, side, index))
    report["end"] = guard.stamp()
    if counters:
        for i, row in enumerate(rows):
            counts = {s: launch(i, s, "c", work / "count") for s in guard.ordered(row[4])}
            row.extend([counts["A"], counts["B"]])
        report["counter_end"] = guard.stamp()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new report, never overwritten")
    parser.add_argument("--core", type=int, default=20)
    parser.add_argument("--counters", action="store_true", help="separate user-mode counter pass")
    args = parser.parse_args()
    if (platform.system() != "Linux" or platform.machine() != "x86_64"
            or args.core not in os.sched_getaffinity(0)):
        parser.error("requires Linux x64 and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp, args.output.open("x") as out:
        report = {}
        try:
            collect(Path(tmp).resolve(), report, args.core, args.counters)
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
