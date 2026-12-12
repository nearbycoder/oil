"""Verify a pinned integrated-cost report and recompute paired build and phase intervals."""

import argparse
import json
import tempfile
from pathlib import Path
from statistics import median

from bench.agent.regression import compare
from . import run

SAVED = Path(__file__).with_name("raw.json")
MARGIN = 5


def validate(report, replay):
    if report["failures"] != []:
        raise ValueError(f"failed study: {report['failures']}")
    repeat = report["schema"] == run.REPEAT
    runs, seed = (run.REPEAT_RUNS, run.REPEAT_SEED) if repeat else (run.RUNS, run.RANDOM_SEED)
    if (report["runs"], report["warmups"], report["random_seed"]) != (
        runs, run.WARMUPS, seed
    ):
        raise ValueError("unexpected run count, warmups or seed")
    env = report["environment"]
    if type(env["core"]) is not int or env["core"] < 0 or env["affinity"] != [env["core"]]:
        raise ValueError("expected single-CPU affinity")
    if set(report["probes"]) != set(run.REVISIONS):
        raise ValueError("expected three probes")
    for revision, probe in report["probes"].items():
        compare.check_hash(probe["sha256"], revision)
        if type(probe["bytes"]) is not int or probe["bytes"] <= 0:
            raise ValueError("invalid probe size")
    with tempfile.TemporaryDirectory(prefix="oil-integrated-check-") as tmp:
        if replay:
            expected = {}
            run.collect(Path(tmp), expected, replay=True, records=repeat)
        else:
            _, expected = run.prepare(Path(tmp))
            if repeat:
                expected["schema"] = run.REPEAT
        for key, value in expected.items():
            if report[key] != value:
                raise ValueError(f"mismatched {key}")
    matrix = run.jobs(["records"] if repeat else expected["inputs"])
    if set(report["results"]) != set(matrix):
        raise ValueError("incomplete comparison matrix")
    compare.check_schedule(report, list(matrix))
    return matrix


def analyze(report, replay=False):
    matrix = validate(report, replay)
    order = [dict(entry.rsplit("/", 1) for entry in row)
             for row in report["pair_order_first_side"][run.WARMUPS:]]
    results = {pair: {} for pair in run.PAIRS}
    metrics = ("build", *run.PHASES)
    for key in matrix:
        pair, job = key.split("/", 1)
        data = report["results"][key]
        if set(data) != set(compare.SIDES):
            raise ValueError(f"{key}: missing comparison side")
        for side, samples in data.items():
            if set(samples) != set(metrics):
                raise ValueError(f"{key}/{side}: wrong timing metrics")
            for metric, series in samples.items():
                label = f"{key}/{side}/{metric}"
                compare.check_times(series["warmups_ns"], run.WARMUPS, label + " warmups")
                compare.check_times(series["samples_ns"], report["runs"], label)
        rows = {}
        samples = {metric: [data[side][metric]["samples_ns"] for side in compare.SIDES]
                   for metric in metrics}
        # Sum phases within each invocation before taking differences or medians.
        samples["probe_total"] = [
            list(map(sum, zip(*(samples[k][i] for k in run.PHASES), strict=True))) for i in (0, 1)
        ]
        for metric, (before, after) in samples.items():
            row = compare.compare(before, after, MARGIN)
            by_first = {s: [] for s in compare.SIDES}
            for first, b, a in zip(order, before, after, strict=True):
                by_first[first[key]].append(100 * (a - b) / b)
            row["median_pct_by_first_side"] = {s: median(vals) for s, vals in by_first.items()}
            rows[metric] = row
        results[pair][job] = rows
    original = json.loads(run.ORIGINAL.read_bytes(), object_pairs_hook=compare.unique_keys)
    prior = {}
    for job in next(iter(results.values())):
        sides = original["results"]["total/" + job]
        before, after = (sides[side]["samples_ns"] for side in compare.SIDES)
        prior[job] = compare.compare(before, after, MARGIN)
    return {"margin_pct": MARGIN, "original": summarize(prior),
            "builds": {p: summarize({k: v["build"] for k, v in rows.items()})
                       for p, rows in results.items()}, "results": results}


def summarize(rows):
    return {
        **{field: sum(row[field] for row in rows.values()) for field in ("wins", "ties", "losses")},
        **{status: [key for key, row in rows.items() if row["status"] == status]
           for status in ("regression", "slower", "inconclusive", "faster")},
        "includes_margin": [key for key, row in rows.items()
                            if row["interval_95_pct"][0] <= MARGIN <= row["interval_95_pct"][1]],
        "median_above_margin": [key for key, row in rows.items() if row["paired_median_pct"] > MARGIN],
    }


def change(row, *, pct=False):
    unit, scale, digits = ("pct", 1, 2) if pct else ("ms", 1000, 1)
    point = row["paired_median_" + unit] * scale
    low, high = (n * scale for n in row["interval_95_" + unit])
    return f"{point:+.{digits}f} [{low:.{digits}f}, {high:.{digits}f}]"


def markdown(report, stats):
    repeat = report["schema"] == run.REPEAT
    raw = "records.json" if repeat else "raw.json"
    lines = [
        "# Paired records repeat" if repeat else "# Paired build results", "",
        f"Generated from [{raw}]({raw}) with [check.py](check.py). See the [study](README.md) "
        "for the timing boundaries and limitations.", "",
        "| Revision | Compiler source bytes | x64 seed bytes | ARM64 seed bytes |",
        "|---|---:|---:|---:|",
    ]
    for revision in run.REVISIONS:
        info = report["compilers"][revision]
        lines.append(f"| `{revision}` | {info['source']['bytes']:,} | "
                     f"{info['linux-x64']['bytes']:,} | {info['linux-arm64']['bytes']:,} |")
    lines.extend([
        "", "## Default builds", "",
        f"Counts refer to {2 if repeat else 34} jobs per comparison. Wins, ties and losses count "
        "individual pairs from the perspective of the second compiler. The first row uses the "
        f"original 61 pairs per job. The other rows use {report['runs']} pairs per job.", "",
        "| Comparison | Wins | Ties | Losses | Faster | Inconclusive | 0 < lower bound ≤ 5% "
        "| Lower bound >5% | Contains 5% | Median >5% |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for name, summary in [("Original 048f3c5 → 1e0e261", stats["original"]), *stats["builds"].items()]:
        lines.append(f"| {name.replace('-', ' → ')} | {summary['wins']:,} | {summary['ties']} "
                     f"| {summary['losses']:,} | {len(summary['faster'])} | {len(summary['inconclusive'])} "
                     f"| {len(summary['slower'])} | {len(summary['regression'])} "
                     f"| {len(summary['includes_margin'])} | {len(summary['median_above_margin'])} |")
    lines.extend([
        "", "The last two columns can overlap the preceding categories.", "",
        "Times in ms are separate medians. Changes are paired medians with 95% intervals. "
        "Bold marks an unrounded lower bound above 5%. The order columns give the median "
        "percentage change when the older or newer compiler went first. Image sizes are common "
        "to all three compilers.",
    ])
    for pair, jobs in stats["results"].items():
        lines.extend(["", "### " + pair.replace("-", " → "), "",
                      "| Job | ELF bytes | Build ms | Change % | Change µs | Older first % | Newer first % |",
                      "|---|---:|---:|---:|---:|---:|---:|"])
        for job, metrics in jobs.items():
            row = metrics["build"]
            first = row["median_pct_by_first_side"]
            pct = change(row, pct=True)
            if row["status"] == "regression":
                pct = f"**{pct}**"
            lines.append(f"| `{job}` | {report['outputs'][job]['bytes']:,} | "
                         f"{row['before_ms']:.3f} → {row['after_ms']:.3f} | {pct} | {change(row)} "
                         f"| {first['before']:+.2f} | {first['after']:+.2f} |")
    lines.extend([
        "", "## Separate instrumented builds", "",
        "The first five measurements are paired median differences in µs with 95% intervals. "
        "Declarations includes dependency ordering, checking, code generation and linking. "
        "Finish includes probe output. The last two columns give paired percentage changes "
        "for declarations and the full instrumented process. Compare the latter with the "
        "unmodified seeds above to assess how well the probe timings transfer.",
    ])
    for pair, jobs in stats["results"].items():
        lines.extend(["", "### Probes for " + pair.replace("-", " → "), "",
                      "| Job | Startup | Driver and input | Setup and lexing | Declarations | Finish "
                      "| Declarations % | Probe total % |",
                      "|---|---:|---:|---:|---:|---:|---:|---:|"])
        for job, metrics in jobs.items():
            cells = " | ".join(change(metrics[k]) for k in run.PHASES)
            lines.append(f"| `{job}` | {cells} | {change(metrics['declarations'], pct=True)} "
                         f"| {change(metrics['probe_total'], pct=True)} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", nargs="?", type=Path, default=SAVED)
    parser.add_argument("--replay", action="store_true", help="rebuild all outputs and rerun smoke tests")
    parser.add_argument("--markdown", action="store_true", help="print the published tables")
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys)
        stats = analyze(report, args.replay)
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.error(str(error))
    if args.markdown:
        print(markdown(report, stats), end="")
    else:
        print(json.dumps(stats, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
