"""Validate signed-cost evidence and recompute paired intervals from raw nanoseconds."""

import argparse
import json
import math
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
# Pin the probe binaries, four signed ELF identities and untimed baseline errors.
PREFLIGHT_SHA = "a3c5dbb9ddac1b04eb2995d0b83b06df3c956a72864a625b003ae767be32b827"


def validate(report, replay):
    if report["failures"] != []:
        raise ValueError(f"failed study: {report['failures']}")
    steps = report["schema"] == run.STEP_SCHEMA
    env = report["environment"]
    if type(env["core"]) is not int or env["core"] != run.CORE or env["affinity"] != [run.CORE]:
        raise ValueError(f"expected affinity to logical CPU {run.CORE} alone")
    last = datetime.fromisoformat(env["utc_start"])
    modes = ("steps",) if steps else ("build", "probe", "signed")
    for mode in modes:
        for point in ("start", "end"):
            label = mode + "_" + point
            stamp = datetime.fromisoformat(env[label])
            load = env[label + "_loadavg"]
            if stamp < last or len(load) != 3 or not all(math.isfinite(n) and n >= 0 for n in load):
                raise ValueError(f"invalid environment at {label}")
            last = stamp
    if not steps and selfhost.sha(json.dumps(report["preflight"], sort_keys=True).encode()) != PREFLIGHT_SHA:
        raise ValueError("mismatched preflight results")
    with tempfile.TemporaryDirectory(prefix="oil-signed-check-") as tmp:
        if replay:
            run.pin()
            expected = {}
            suites = run.collect(Path(tmp), expected, replay=True, steps=steps)
        else:
            _, suites, expected = run.prepare(Path(tmp), steps)
    for key, value in expected.items():
        if report[key] != value:
            raise ValueError(f"mismatched {key}")
    if set(report).intersection(run.METRICS) != set(suites):
        raise ValueError("unexpected timing suites")
    return suites


def analyze_suite(data, suite, matrix, *, expected_runs=run.RUNS):
    if (data["runs"], data["warmups"], data["random_seed"]) != (
        expected_runs, run.WARMUPS, run.RANDOM_SEEDS[suite]
    ):
        raise ValueError(f"{suite}: wrong number of runs, warmups or shuffle seed")
    if set(data["results"]) != set(matrix):
        raise ValueError(f"{suite}: incomplete job matrix")
    compare.check_schedule(data, list(matrix))
    orders = [dict(item.rsplit("/", 1) for item in row)
              for row in data["pair_order_first_side"][run.WARMUPS:]]
    rows = {}
    for key in matrix:
        pair = data["results"][key]
        if set(pair) != set(compare.SIDES):
            raise ValueError(f"{key}: expected both sides")
        for side, metrics in pair.items():
            if set(metrics) != set(run.METRICS[suite]):
                raise ValueError(f"{key}/{side}: wrong metrics")
            for metric, series in metrics.items():
                label = f"{key}/{side}/{metric}"
                if set(series) != {"warmups_ns", "samples_ns"}:
                    raise ValueError(f"{label}: expected only warmups and samples")
                compare.check_times(series["warmups_ns"], run.WARMUPS, label + " warmups")
                compare.check_times(series["samples_ns"], expected_runs, label)
        samples = {k: [pair[s][k]["samples_ns"] for s in compare.SIDES] for k in run.METRICS[suite]}
        if suite == "default":
            # The five durations are from one invocation, separate from the seed timing.
            samples["probe_total"] = [
                list(map(sum, zip(*(samples[k][i] for k in run.integrated.PHASES), strict=True)))
                for i in (0, 1)
            ]
        rows[key] = {k: compare.compare(before, after, integrated.MARGIN)
                     for k, (before, after) in samples.items()}
        by_first = {s: [] for s in compare.SIDES}
        for order, before, after in zip(orders, *samples["build"], strict=True):
            by_first[order[key]].append(100 * (after - before) / before)
        rows[key]["build"]["median_pct_by_first_side"] = {s: median(v) for s, v in by_first.items()}
    return {"summary": integrated.summarize({k: v["build"] for k, v in rows.items()}), "results": rows}


def analyze(report, replay=False):
    matrices = validate(report, replay)
    return {name: analyze_suite(report[name], name, matrix) for name, matrix in matrices.items()}


def markdown(report, stats):
    steps = "steps" in stats
    raw = "steps.json" if steps else "raw.json"
    lines = [
        "# Focused x64 repeat" if steps else "# Paired Oil build times", "",
        f"Generated from [{raw}]({raw}) with [check.py](check.py). "
        "See the [study](README.md) for methods and limits.", "",
        "| Revision | Source bytes | x64 seed bytes | ARM64 seed bytes |",
        "|---|---:|---:|---:|",
    ]
    revisions = run.REVISIONS if steps else (run.BASE, run.SIGNED, run.CURRENT)
    for rev in revisions:
        info = report["compilers"][rev]
        lines.append(f"| `{rev}` | {info['source']['bytes']:,} | {info['linux-x64']['bytes']:,} "
                     f"| {info['linux-arm64']['bytes']:,} |")
    lines.extend([
        "", "## Unmodified seeds", "",
        f"Each comparison has {run.RUNS} pairs. Wins, ties and losses count individual pairs for "
        "the second compiler. The remaining counts refer to comparisons. The last two columns may overlap "
        "other categories.", "",
        "| Suite | Comparisons | Wins | Ties | Losses | Faster | Inconclusive | 0 < lower ≤ 5% | Lower > 5% "
        "| Includes 5% | Median > 5% |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for name, data in stats.items():
        s = data["summary"]
        lines.append(f"| {name} | {len(data['results'])} | {s['wins']:,} | {s['ties']} | {s['losses']:,} "
                     f"| {len(s['faster'])} | {len(s['inconclusive'])} | {len(s['slower'])} "
                     f"| {len(s['regression'])} | {len(s['includes_margin'])} | {len(s['median_above_margin'])} |")
    lines.extend([
        "", "Build times are separate medians. Changes are paired medians with 95% intervals. "
        "Bold marks an unrounded lower bound above +5%. The order columns split percentage "
        "changes by which compiler ran first. ELF sizes are shared by both compilers in each pair.",
    ])
    if steps:
        lines.extend([
            "", "The repeat compares the endpoints directly. Subsequent sections compare "
            "consecutive seeds in the same shuffled rounds. Each pair used two fresh builds.",
        ])
    images = {**report["outputs"], **report.get("preflight", {}).get("signed_outputs", {})}
    titles = {"default": "Original 34 jobs", "signed": "Separate signed workloads", "repeat": "Repeat"}
    pairs = run.STEPS if steps else run.PAIRS
    for label, (before, after) in pairs.items():
        title = titles.get(label, "Seed change")
        lines.extend([
            "", f"### {title} (`{before[:8]}` → `{after[:8]}`)", "",
            "| Job | ELF bytes | Build ms | Change % | Change µs | W/T/L | Older first % | Newer first % |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ])
        rows = stats["steps" if steps else label]["results"]
        for key, metrics in rows.items():
            if steps:
                step, key = key.split("/", 1)
                if step != label:
                    continue
            row = metrics["build"]
            first = row["median_pct_by_first_side"]
            pct = integrated.change(row, pct=True)
            if row["status"] == "regression":
                pct = f"**{pct}**"
            lines.append(f"| `{key}` | {images[key]['bytes']:,} | {row['before_ms']:.3f} → {row['after_ms']:.3f} "
                         f"| {pct} | {integrated.change(row)} | {row['wins']}/{row['ties']}/{row['losses']} "
                         f"| {first['before']:+.2f} | {first['after']:+.2f} |")
    if steps:
        return "\n".join(lines) + "\n"
    lines.extend([
        "", "## Instrumented builds of the original 34 jobs", "",
        "Paired median changes with 95% intervals. The five phases are in µs. The total uses "
        "their sum for each invocation. Declarations includes ordering, checking, code generation "
        "and linking. Finish includes writing the timestamps.", "",
        "| Job | Startup | Driver and input | Setup and lexing | Declarations | Finish "
        "| Declarations % | Probe total % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for key, metrics in stats["default"]["results"].items():
        cells = " | ".join(integrated.change(metrics[k]) for k in run.integrated.PHASES)
        lines.append(f"| `{key}` | {cells} | {integrated.change(metrics['declarations'], pct=True)} "
                     f"| {integrated.change(metrics['probe_total'], pct=True)} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", nargs="?", type=Path, default=SAVED)
    parser.add_argument("--replay", action="store_true", help="rebuild all images and run smoke checks")
    parser.add_argument("--markdown", action="store_true", help="regenerate the published tables")
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys)
        stats = analyze(report, args.replay)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    if args.markdown:
        print(markdown(report, stats), end="")
    else:
        print(json.dumps(stats, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
