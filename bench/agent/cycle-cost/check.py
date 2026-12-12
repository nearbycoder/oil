"""Recompute the paired build and DFS results from all recorded rounds."""

import argparse
import json
import tempfile
from datetime import datetime
from importlib import import_module
from pathlib import Path
from statistics import median

from bench import selfhost
from bench.agent.regression import compare
from . import run

integrated = import_module("bench.agent.integrated-cost.check")
SAVED = Path(__file__).with_name("raw.json")
PREFLIGHT_SHA = "37594867f58c24788eb75f9c496d46615b84137c943af44ddb6097e4f2e11a9e"


def analyze_suite(rows, jobs, seed):
    schedule = [[entry[0] for entry in row] for row in rows]
    if schedule != run.signed.integrated.schedule(jobs, run.RUNS, seed):
        raise ValueError("unexpected jobs, rounds or pair order")
    samples = {job: {side: [] for side in compare.SIDES} for job in jobs}
    orders = {job: {side: [] for side in compare.SIDES} for job in jobs}
    for i, row in enumerate(rows):
        for entry, a, b in row:
            job, first = entry.rsplit("/", 1)
            compare.check_times([a, b], 2, entry)
            if i >= run.WARMUPS:
                before, after = (a, b) if first == "before" else (b, a)
                samples[job]["before"].append(before)
                samples[job]["after"].append(after)
                orders[job][first].append(100 * (after - before) / before)
    results = {}
    for key, pair in samples.items():
        stats = compare.compare(**pair, margin=integrated.MARGIN)
        stats["first"] = {s: median(v) for s, v in orders[key].items()}
        results[key] = stats
    return results


def analyze(report, replay=False):
    env = report["environment"]
    if report["failures"] or env["core"] != run.CORE or env["affinity"] != [run.CORE]:
        raise ValueError("failed measurements or incorrect CPU")
    if selfhost.sha(json.dumps(report["preflight"], sort_keys=True).encode()) != PREFLIGHT_SHA:
        raise ValueError("unexpected stage or probe identities")
    with tempfile.TemporaryDirectory() as tmp:
        if replay:
            run.pin()
            expected = {}
            run.collect(Path(tmp), expected, replay=True)
        else:
            _, expected = run.prepare(Path(tmp))
        for key, value in expected.items():
            if report[key] != value:
                raise ValueError(f"mismatched {key}")
    suites = run.matrices(expected["inputs"])
    if report["rounds_ns"].keys() != suites.keys():
        raise ValueError("wrong suites")
    last = datetime.fromisoformat(env["utc_start"])
    results = {}
    for suite, jobs in suites.items():
        for point in ("start", "end"):
            stamp = datetime.fromisoformat(env[f"{suite}_{point}"])
            if stamp < last:
                raise ValueError("invalid timestamps")
            last = stamp
        results[suite] = analyze_suite(report["rounds_ns"][suite], jobs, run.SEEDS[suite])
    return results


def markdown(results):
    yield "# Linux build and walk timings\n"
    yield "From [raw.json](raw.json), checked with [check.py](check.py). See the [study](README.md) for methods.\n"
    yield ("Each row uses 201 pairs. Times are separate medians. Changes are paired medians with 95% sign-test "
           "intervals. W/T/L counts wins, ties and losses for the second compiler. "
           "The last columns split changes by order.\n")
    sections = {"build": "Default builds, 15cafea7 to candidate",
                "history": "Historical controls, step from 8d822e80 to 7347f6fd and endpoint from 1462112e to candidate",
                "walk": "Instrumented visit_functions, 15cafea7 to candidate"}
    for suite, rows in results.items():
        yield f"## {sections[suite]}\n"
        unit = "µs" if suite == "walk" else "ms"
        yield f"| Job | Before → after ({unit}) | Change % | Change µs | W/T/L | Before first % | After first % |"
        yield "|---|---:|---:|---:|---:|---:|---:|"
        for key, row in rows.items():
            times = [row[s + "_ms"] for s in compare.SIDES]
            pair = " → ".join(f"{v * 1000:.1f}" if suite == "walk" else f"{v:.3f}" for v in times)
            yield (f"| `{key}` | {pair} | {integrated.change(row, pct=True)} | {integrated.change(row)} "
                   f"| {row['wins']}/{row['ties']}/{row['losses']} | {row['first']['before']:+.2f} "
                   f"| {row['first']['after']:+.2f} |")
        yield ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=SAVED)
    parser.add_argument("--replay", action="store_true", help="also repeat untimed preflight")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    data = json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys)
    results = analyze(data, args.replay)
    if args.markdown:
        print("\n".join(markdown(results)).rstrip())
    else:
        print(json.dumps({"build": integrated.summarize(results["build"]), "results": results}, indent=2))


if __name__ == "__main__":
    main()
