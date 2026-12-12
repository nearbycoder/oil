"""Validate copy pairs and recompute the guard-cost tables offline."""

import argparse
import json
import tempfile
from datetime import datetime
from pathlib import Path
from statistics import median

from bench.agent.regression import compare
from bench.selfhost import sha
from . import run

SAVED = [run.HERE / name for name in ("raw.json", "repeat.json")]
OUTPUTS_SHA = "d426cd6cd9d22340aceb80451bdd787971d37248d7bd7f87f96f7ca06e310fe3"


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=compare.unique_keys)


def validate(report, jobs, inputs):
    if "failure" in report:
        raise ValueError("incomplete collection")
    expected = dict(inputs, schema="oil.guard-cost.v1", clock="perf_counter_ns",
                    copies=run.COPIES, warmups=run.WARMUPS, steady=run.STEADY)
    if sha(json.dumps(report["outputs"], sort_keys=True).encode()) != OUTPUTS_SHA:
        raise ValueError("output manifest mismatch")
    for key, value in expected.items():
        if report[key] != value:
            raise ValueError(f"unexpected {key}")
    env = report["environment"]
    if type(env["core"]) is not int or env["affinity"] != [env["core"]]:
        raise ValueError("expected a single pinned CPU")
    if datetime.fromisoformat(report["start"]["utc"]) >= datetime.fromisoformat(report["end"]["utc"]):
        raise ValueError("unexpected time window")
    counters = report["counter_sha256"]
    if counters is not None and counters != sha(run.COUNTER.read_bytes()):
        raise ValueError("counter helper mismatch")
    if report["shuffle"] not in run.SHUFFLES:
        raise ValueError("unexpected shuffle")
    plan = run.schedule(jobs, report["shuffle"])
    grouped = {job: [] for job in jobs}
    for row, schedule in zip(report["rows"], plan, strict=True):
        if (not isinstance(row, list) or len(row) != (9 if counters else 7)
                or type(row[0]) is not int or row[:5] != schedule):
            raise ValueError(f"expected block, job and orders {schedule}")
        for times in row[5:7]:
            compare.check_times(times, 1 + run.WARMUPS + run.STEADY, row[1])
        for counts in row[7:]:
            compare.check_times(counts, 5, row[1])
        grouped[row[1]].append(row)
    return grouped


def summary(values):
    return [median(values), *compare.interval(values)]


def timing(rows, first):
    # Reduce the paired changes inside each matched copy pair *before*
    # constructing intervals or stratifying by which file was written first.
    sample = slice(0, 1) if first else slice(1 + run.WARMUPS, None)
    before, after, deltas, changes = [], [], [], []
    launched = {"A": [], "B": []}
    created = {"A": [], "B": []}
    for row in rows:
        a, b = (times[sample] for times in row[5:7])
        before.append(median(a))
        after.append(median(b))
        delta = [y - x for x, y in zip(a, b, strict=True)]
        pct = [100 * d / x for d, x in zip(delta, a, strict=True)]
        deltas.append(median(delta) / 1000)
        changes.append(median(pct))
        created[row[2]].append(changes[-1])
        order = row[3][sample]
        for side in set(order):
            launched[side].append(median(p for s, p in zip(order, pct, strict=True) if s == side))
    result = summary(changes)
    return {
        "ms": [median(before) / 1e6, median(after) / 1e6],
        "us": summary(deltas), "pct": result,
        "launch": [median(launched[s]) for s in "AB"],
        "write": [median(created[s]) for s in "AB"],
        "slower": sum(p > 0 for p in changes), "ties": changes.count(0),
        "regression": result[1] > 5,
    }


def counters(rows):
    a, b = zip(*(row[7:9] for row in rows), strict=True)
    data = {}
    names = ("cycles", "instructions", "L1I", "L1D", "iTLB")
    for i, event in enumerate(names):
        diffs = [y[i] - x[i] for x, y in zip(a, b, strict=True)]
        data[event] = {"change": median(diffs),
                       "pct": summary([100 * d / x[i] for d, x in zip(diffs, a, strict=True)])}
    return data


def analyze(report, replay=False):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        jobs, inputs = run.prepare(work)
        grouped = validate(report, jobs, inputs)
        if replay:
            images = run.preflight(work, jobs)
            if report["outputs"] != {key: run.original.identity(data) for key, data in images.items()}:
                raise ValueError("output replay mismatch")
    result = {"first": {}, "steady": {}, "counters": {}}
    for job, rows in grouped.items():
        result["first"][job] = timing(rows, first=True)
        result["steady"][job] = timing(rows, first=False)
        if report["counter_sha256"]:
            result["counters"][job] = counters(rows)
    return result


def markdown(studies):
    def interval(values, digits=2):
        middle, lo, hi = [f"{v:+.{digits}f}" for v in values]
        return f"{middle} [{lo}, {hi}]"

    def split(values):
        return " / ".join(f"{v:+.2f}" for v in values)

    lines = [
        "# Oil build times by executable copy", "",
        "A is `480db0b7` and B is `2e2fd1ef`. Both run on Linux x64. "
        "ARM64 is the output target. Each row uses 64 distinct A/B file pairs. "
        "See the [method](README.md) and [checker](check.py).", "",
        "Positive means B took longer. Brackets give individual 95% sign intervals. "
        "Bold marks a lower bound above +5%. The two order columns show paired "
        "percentages with A first / B first. Slower counts file pairs with a positive "
        "median percentage change.", "",
    ]
    for phase, title in (("first", "First launch"), ("steady", "Steady state")):
        lines.extend([
            f"## {title}", "",
            "| Input / target | Run | A → B ms | Change % | Change µs | Launched first | Written first | Slower |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ])
        for key in studies[0][1][phase]:
            for name, study in studies:
                r = study[phase][key]
                ms = " → ".join(f"{x:.3f}" for x in r["ms"])
                pct = interval(r["pct"])
                if r["regression"]:
                    pct = f"**{pct}**"
                lines.append(f"| {key.replace('/linux-', ' / ')} | {name} | {ms} | {pct} | "
                             f"{interval(r['us'], 1)} | {split(r['launch'])} | "
                             f"{split(r['write'])} | {r['slower']} |")
        lines.append("")
    lines.extend(["## Separate user-mode counts", "",
                  "One further build per file after all timing. Changes are paired medians.", "",
                  "| Input / target | Run | Extra instructions | Instructions % | Cycles % | L1I read misses % |",
                  "|---|---|---:|---:|---:|---:|"])
    for key in studies[0][1]["first"]:
        for name, study in studies:
            if study["counters"]:
                c = study["counters"][key]
                lines.append(f"| {key.replace('/linux-', ' / ')} | {name} | "
                             f"{c['instructions']['change']:+,.1f} | {c['instructions']['pct'][0]:+.3f} | "
                             f"{interval(c['cycles']['pct'])} | {c['L1I']['pct'][0]:+.2f} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="*", default=SAVED)
    parser.add_argument("--replay", action="store_true", help="rebuild and verify all outputs")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    studies = []
    for path in args.reports:
        report = read(path)
        studies.append((str(report["shuffle"]), analyze(report, args.replay)))
    if args.markdown:
        print(markdown(studies))
    else:
        print(json.dumps(studies, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
