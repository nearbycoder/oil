"""Validate the archived pairs and derive the results without running Oil."""

import argparse
import json
import math
import tempfile
from datetime import datetime
from importlib import import_module
from pathlib import Path
from statistics import median, quantiles

from bench.agent.regression import compare
from bench.selfhost import sha
from . import run, verify
from .verify import guard

cost = import_module("bench.agent.guard-cost.check")
SAVED = run.HERE / "raw.json"
EVIDENCE_SHA = "9be8bf5279c814f090ecf94f42f8b5e20413e6c63c75bdfcea4acd8085f7e4f0"


def validate(report, jobs, inputs):
    if "failure" in report or any(report.get(k) != v for k, v in (run.DESIGN | inputs).items()):
        raise ValueError("failed collection or changed design")
    if sha(json.dumps(report["evidence"], sort_keys=True).encode()) != EVIDENCE_SHA:
        raise ValueError("compiler, check, rejection or ELF mismatch")
    env = report["environment"]
    if type(env["core"]) is not int or env["affinity"] != [env["core"]]:
        raise ValueError("expected a single pinned CPU")
    counter = report["counter_sha256"]
    if counter is not None and counter != sha(guard.COUNTER.read_bytes()):
        raise ValueError("unexpected counter helper")
    blocks = report["blocks"]
    if len(blocks) != guard.COPIES:
        raise ValueError("expected one load reading per block")
    previous = None
    for stamp in [*blocks, report["end"]] + ([report["counter_end"]] if counter else []):
        when = datetime.fromisoformat(stamp["utc"])
        load = stamp["load1"]
        if (not when.tzinfo or (previous and when <= previous) or type(load) not in (float, int)
                or not math.isfinite(load) or load < 0):
            raise ValueError("invalid timestamps or load")
        previous = when

    grouped = {job: [] for job in jobs}
    plan = guard.schedule(jobs, run.SHUFFLE)
    for row, expected in zip(report["rows"], plan, strict=True):
        if (not isinstance(row, list) or len(row) != (9 if counter else 7)
                or type(row[0]) is not int or row[:5] != expected):
            raise ValueError(f"expected block, job and orders {expected}")
        for times in row[5:7]:
            compare.check_times(times, 1 + guard.WARMUPS + guard.STEADY, row[1])
        for values in row[7:]:
            if (not isinstance(values, list) or len(values) != 5
                    or any(type(n) is not int or n < 0 for n in values) or min(values[:2]) <= 0):
                raise ValueError("invalid event counts")
        grouped[row[1]].append(row)
    return grouped


def distribution(rows, first):
    # Use the same unit for the percentiles as for the median sign interval.
    result = cost.timing(rows, first)
    sample = slice(0, 1) if first else slice(1 + guard.WARMUPS, None)
    changes = [median(100 * (b - a) / a for a, b in zip(r[5][sample], r[6][sample], strict=True))
               for r in rows]
    deciles = quantiles(changes, n=10, method="inclusive")
    result["p10_p90"] = [deciles[0], deciles[-1]]
    return result


def events(rows):
    # Miss counters may be zero. Summarize only cycles and instructions.
    result = {}
    for index, label in enumerate(("cycles", "instructions")):
        pairs = [(row[7][index], row[8][index]) for row in rows]
        result[label] = dict(delta=median(b - a for a, b in pairs),
                             pct=cost.summary([100 * (b - a) / a for a, b in pairs]))
    return result


def halves(rows):
    # Sensitivity to changing load, with every job represented exactly once
    # per block. Use chronological halves so no observation gets discarded.
    mid = len(rows) // 2
    return [{"first": cost.timing(part, True)["pct"], "steady": cost.timing(part, False)["pct"]}
            for part in (rows[:mid], rows[mid:])]


def analyze(report, replay=False):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        jobs, hits, design = verify.prepare(work)
        groups = validate(report, jobs, design)
        if replay:
            _, evidence = verify.preflight(work, jobs, hits)
            if evidence != report["evidence"]:
                raise ValueError("replay mismatch")
    return {job: dict(first=distribution(rows, True), steady=distribution(rows, False), halves=halves(rows),
                      counts=events(rows) if report["counter_sha256"] else None)
            for job, rows in groups.items()}


def interval(values, digits=2):
    mid, lo, hi = [f"{v:+.{digits}f}" for v in values]
    return f"{mid} [{lo}, {hi}]"


def split(values):
    return " / ".join(f"{v:+.2f}" for v in values)


def markdown(report, study):
    load = [row["load1"] for row in [*report["blocks"], report["end"]]]
    env = report["environment"]
    lines = [
        "# Linux x64 compiler costs", "",
        f"A is `bdf6d0c0` and B is `9b8bc89a`. CPU {env['core']} on {env['cpu']}. "
        f"One-minute load at block boundaries ranged from {min(load):.2f} to {max(load):.2f} "
        f"({load[0]:.2f} → {load[-1]:.2f}). See the [method and scope](README.md).", "",
        "Each row covers 64 independent executable file pairs. Positive changes mean B took longer. "
        "Brackets give individual 95% sign intervals. Bold marks a lower bound above +5%. "
        "P10 and P90 describe the spread of paired percentage changes. Order columns give median "
        "percentages with A first / B first. Slower counts positive changes across file pairs.", "",
    ]
    for phase, title in (("first", "First launch"), ("steady", "Steady launches")):
        lines.extend([
            f"## {title}", "",
            "| Job | A → B ms | Change % | P10 / P90 % | Change µs | Launched first | Written first | Slower |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for job, row in study.items():
            r = row[phase]
            times = " → ".join(f"{v:.3f}" for v in r["ms"])
            pct = interval(r["pct"])
            if r["regression"]:
                pct = f"**{pct}**"
            lines.append(f"| {job} | {times} | {pct} | {split(r['p10_p90'])} | {interval(r['us'], 1)} | "
                         f"{split(r['launch'])} | {split(r['write'])} | {r['slower']} |")
        lines.append("")
    lines.extend(["## Sensitivity to time of collection", "",
                  "Paired percentage changes by chronological half. Each half has 32 file pairs per job. "
                  f"One-minute load at block starts ranged from {min(load[:32]):.2f} to {max(load[:32]):.2f} "
                  f"in blocks 0–31 and from {min(load[32:-1]):.2f} to {max(load[32:-1]):.2f} in blocks 32–63. "
                  "These intervals are descriptive and the two halves can have different order balances.", "",
                  "| Job | First launch 0–31 | First launch 32–63 | Steady 0–31 | Steady 32–63 |",
                  "|---|---:|---:|---:|---:|"])
    for job, row in study.items():
        estimates = [interval(half[phase]) for phase in ("first", "steady") for half in row["halves"]]
        lines.append(f"| {job} | " + " | ".join(estimates) + " |")
    lines.append("")
    if report["counter_sha256"]:
        lines.extend(["## Separate user-mode counts", "",
                      "One additional invocation per file after timing. Median paired differences.", "",
                      "| Job | Extra instructions | Instructions % | Cycles % |",
                      "|---|---:|---:|---:|"])
        for job, row in study.items():
            ins, cycles = (row["counts"][k] for k in ("instructions", "cycles"))
            lines.append(f"| {job} | {ins['delta']:+,.1f} | {interval(ins['pct'], 3)} | {interval(cycles['pct'])} |")
    return "\n".join(lines).rstrip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=SAVED)
    parser.add_argument("--replay", action="store_true", help="rebuild and verify both Linux targets")
    parser.add_argument("--json", action="store_true", help="print unrounded estimates")
    args = parser.parse_args()
    report = cost.read(args.report)
    study = analyze(report, args.replay)
    print(json.dumps(study, indent=2, allow_nan=False) if args.json else markdown(report, study))


if __name__ == "__main__":
    main()
