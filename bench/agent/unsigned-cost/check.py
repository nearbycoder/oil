"""Check the pinned inputs, pair schedule and raw measurements. Optionally rebuild."""

import argparse
import json
import tempfile
from datetime import datetime
from importlib import import_module
from pathlib import Path
from statistics import median

from bench.agent.regression import compare
from . import edges, run

integrated = import_module("bench.agent.integrated-cost.check")
SAVED = Path(__file__).with_name("raw.json")
STAGES = {
    "linux-x64": {"bytes": 244377, "sha256": "fd5204cb4c3b01776ac4f6c2d6c4ef3cf39ead663117dca6e96f6470614537af"},
    "linux-arm64": {"bytes": 267332, "sha256": "07ef5888d5c05411634aff78ff8892dbd82900979fc4c972770a034400e9df70"},
}


def analyze(report, replay=False):
    env = report["environment"]
    if env["core"] != run.CORE or env["affinity"] != [run.CORE]:
        raise ValueError("wrong CPU affinity")
    start, end = (datetime.fromisoformat(env[k]) for k in ("build_start", "build_end"))
    if start >= end:
        raise ValueError("invalid measurement window")
    with tempfile.TemporaryDirectory(prefix="oil-unsigned-check-") as tmp:
        work = Path(tmp)
        cases, expected = run.fixtures(work)
        if replay:
            run.preflight(work, cases, expected)
            edges.verify(work)
        else:
            expected["after"].update(STAGES)
    for key, value in expected.items():
        if report[key] != value:
            raise ValueError(f"mismatched {key}")
    jobs = run.signed.jobs(cases)
    if set(report["results"]) != set(jobs) or len(jobs) != 38:
        raise ValueError("expected 34 original and four signed jobs")
    if (report["runs"], report["warmups"], report["random_seed"]) != (run.RUNS, run.WARMUPS, run.SEED):
        raise ValueError("unexpected timing parameters")
    compare.check_schedule(report, jobs)
    order = [dict(item.rsplit("/", 1) for item in row)
             for row in report["pair_order_first_side"][run.WARMUPS:]]
    rows = {}
    for key in jobs:
        pair = report["results"][key]
        if set(pair) != set(compare.SIDES):
            raise ValueError(f"{key} requires two compilers")
        for side, series in pair.items():
            compare.check_times(series["warmups_ns"], run.WARMUPS, f"{key}/{side} warmups")
            compare.check_times(series["samples_ns"], run.RUNS, f"{key}/{side}")
        before, after = (pair[s]["samples_ns"] for s in compare.SIDES)
        rows[key] = compare.compare(before, after, integrated.MARGIN)
        split = {side: [] for side in compare.SIDES}
        for round_order, b, a in zip(order, before, after, strict=True):
            split[round_order[key]].append(100 * (a - b) / b)
        rows[key]["first"] = {side: median(v) for side, v in split.items()}
    return rows


def markdown(rows):
    lines = [
        "# Paired Oil builds against 15cafea7", "",
        "Generated from [raw.json](raw.json) by [check.py](check.py). "
        "See the [study](README.md) for methods and limits.", "",
        "Build times are separate medians. Changes are paired medians with 95% intervals. "
        "Wins, ties and losses refer to the candidate. The last columns split the paired "
        "percentages by which compiler ran first.",
    ]
    for title, signed in (("Original builds", False), ("Signed builds", True)):
        lines.extend([
            "", f"## {title}", "",
            "| Job | Build ms | Change % | Change µs | W/T/L | Baseline first % | Candidate first % |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ])
        for job, row in rows.items():
            if (job.split("/")[0] in run.signed.EXTRAS) == signed:
                lines.append(f"| `{job}` | {row['before_ms']:.3f} → {row['after_ms']:.3f} "
                             f"| {integrated.change(row, pct=True)} | {integrated.change(row)} "
                             f"| {row['wins']}/{row['ties']}/{row['losses']} "
                             f"| {row['first']['before']:+.2f} | {row['first']['after']:+.2f} |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=SAVED)
    parser.add_argument("--replay", action="store_true", help="rebuild, smoke-test and compare numeric diagnostics")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    stats = analyze(json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys), args.replay)
    print(markdown(stats) if args.markdown else json.dumps(
        {"summary": integrated.summarize(stats), "jobs": stats}, indent=2, allow_nan=False))
