"""Verify the source, outputs and copy schedule, then compute paired estimates."""

import argparse
import json
import tempfile
from datetime import datetime
from importlib import import_module
from pathlib import Path

from bench.agent.regression import compare
from bench.selfhost import sha
from . import run

guard = run.guard
cost = import_module("bench.agent.guard-cost.check")
SAVED = [run.HERE / f"{name}.json" for name in ("reproduce", "raw", "repeat", "net")]
# SHA-256 of the sorted compiler and output manifests for each workload set.
MANIFESTS = {
    "mixed": "a2157c69ad4a4dcd73df46a5f797264145f7a4c22d8a8a1b4b49607f07b54a4f",
    "full": "18bf012ed74cf1fed26fb602d7e01bc1a58684bb038963bf5886085e47d526b8",
}


def analyze(report, replay=False):
    pair = report["pair"]
    jobs, design = run.design(pair)
    if "failure" in report or any(report.get(k) != v for k, v in design.items()):
        raise ValueError("incomplete collection or changed inputs")
    metadata = {k: report[k] for k in ("compilers", "outputs")}
    expected = MANIFESTS["full" if pair == "fix" else "mixed"]
    if sha(json.dumps(metadata, sort_keys=True).encode()) != expected:
        raise ValueError("compiler or output manifest mismatch")
    env = report["environment"]
    if type(env["core"]) is not int or env["affinity"] != [env["core"]]:
        raise ValueError("expected single CPU affinity")
    if datetime.fromisoformat(report["start"]["utc"]) >= datetime.fromisoformat(report["end"]["utc"]):
        raise ValueError("unexpected time window")
    counters = report["counter_sha256"]
    if counters is not None and counters != sha(guard.COUNTER.read_bytes()):
        raise ValueError("unexpected counter helper")
    if report["shuffle"] not in guard.SHUFFLES:
        raise ValueError("unexpected shuffle")
    grouped = {job: [] for job in jobs}
    for row, plan in zip(report["rows"], guard.schedule(jobs, report["shuffle"]), strict=True):
        if (not isinstance(row, list) or len(row) != (9 if counters else 7)
                or type(row[0]) is not int or row[:5] != plan):
            raise ValueError(f"expected {plan}")
        for values in row[5:7]:
            compare.check_times(values, 1 + guard.WARMUPS + guard.STEADY, row[1])
        for values in row[7:]:
            compare.check_times(values, 5, row[1])
        grouped[row[1]].append(row)
    if replay:
        with tempfile.TemporaryDirectory() as tmp:
            _, results = run.preflight(Path(tmp).resolve(), jobs, pair)
            if results != metadata:
                raise ValueError("preflight replay mismatch")
    return {job: dict(first=cost.timing(rows, True), steady=cost.timing(rows, False),
                      counts=cost.counters(rows) if counters else None) for job, rows in grouped.items()}


def markdown(studies):
    def interval(values, digits=2):
        mid, lo, hi = [f"{v:+.{digits}f}" for v in values]
        return f"{mid} [{lo}, {hi}]"

    def split(values):
        return " / ".join(f"{v:+.2f}" for v in values)

    lines = [
        "# Callback ordering measurements", "",
        "See the [compiler pairs and method](README.md). Each row covers 64 distinct "
        "file pairs. Positive means B took longer. Brackets show individual 95% sign "
        "intervals. Both order columns show percentages with A first / B first. "
        "Slower counts positive per-copy median percentages.", "",
    ]
    for phase, title in (("first", "First launch"), ("steady", "Steady state")):
        lines.extend([f"## {title}", "",
                      "| A → B | Shuffle | Input / target | A → B ms | Change % | Change µs | "
                      "Launched first | Written first | Slower |",
                      "|---|---|---|---:|---:|---:|---:|---:|---:|"])
        for sides, shuffle, jobs in studies:
            for job, study in jobs.items():
                r = study[phase]
                times = " → ".join(f"{v:.3f}" for v in r["ms"])
                lines.append(f"| {sides} | {shuffle} | {job.replace('/linux-', ' / ')} | {times} | "
                             f"{interval(r['pct'])} | {interval(r['us'], 1)} | {split(r['launch'])} | "
                             f"{split(r['write'])} | {r['slower']} |")
        lines.append("")
    lines.extend(["## Separate counter pass", "",
                  "| A → B | Shuffle | Input / target | Instruction difference | Instructions % | Cycles % |",
                  "|---|---|---|---:|---:|---:|"])
    for sides, shuffle, jobs in studies:
        for job, study in jobs.items():
            counts = study["counts"]
            if counts:
                ins = counts["instructions"]
                lines.append(f"| {sides} | {shuffle} | {job.replace('/linux-', ' / ')} | "
                             f"{ins['change']:+,.1f} | {ins['pct'][0]:+.3f} | {interval(counts['cycles']['pct'])} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="*", type=Path, default=SAVED)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    studies = []
    for path in args.reports:
        r = cost.read(path)
        studies.append((" → ".join(r["sides"]), r["shuffle"], analyze(r, args.replay)))
    print(markdown(studies))


if __name__ == "__main__":
    main()
