"""Locate the instruction increase around the callback dependency change."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path
from statistics import median

from bench import selfhost
from bench.language import run as language
from bench.language.workloads import Case
from . import run

REVISIONS = ("6506169149719aef758671a61674b6bdf438fc76",
             "21636497c96e8db9a35e78c018bf60e778fba4b2")
JOBS = ("mixed", "direct", "ordered", "oil")
ORDER = "ABBABAAB"


def stages(work):
    info = {}
    for side, revision in zip("AB", REVISIONS, strict=True):
        root = work / side
        selfhost.archive(root, revision, {run.SOURCE})
        source = (root / run.SOURCE).read_bytes()
        case = Case(side, {run.SOURCE: source}, b"")
        _, stage = language.invoke(work / run.OLD / run.original.SEED, root, case, selfhost.X64)
        (root / "image").rename(root / "compiler")
        _, rebuilt = language.invoke(root / "compiler", root, case, selfhost.X64)
        if rebuilt != stage:
            raise ValueError(f"{revision} failed to reproduce itself")
        info[side] = dict(revision=revision, source=run.original.identity(source),
                          compiler=run.original.identity(stage))
    return info


def collect(work, core):
    os.sched_setaffinity(0, {core})
    jobs, _ = run.prepare(work)
    images = run.preflight(work, jobs)
    subprocess.run(["cc", "-O2", run.COUNTER, "-o", work / "count"], check=True)
    report = {"environment": run.original.environment(work, core), "stages": stages(work),
              "target": selfhost.X64, "first": ORDER, "instructions": {}}
    for name in JOBS:
        job = f"{name}/{selfhost.X64}"
        case, target = jobs[job]
        root = work / name
        counts = {"A": [], "B": []}
        for first in ORDER:
            for s in run.ordered(first):
                events = run.count_build(work / "count", work / s / "compiler", root, case, target)
                if (root / "image").read_bytes() != images[job]:
                    raise ValueError(f"{s} output changed on {job}")
                (root / "image").unlink()
                counts[s].append(events[1])
        report["instructions"][name] = counts
    return report


def changes(report):
    return {name: median(y - x for x, y in zip(row["A"], row["B"], strict=True))
            for name, row in report["instructions"].items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new report, never overwritten")
    parser.add_argument("--core", type=int, default=8)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = collect(Path(tmp).resolve(), args.core)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")
    print(changes(report))


if __name__ == "__main__":
    main()
