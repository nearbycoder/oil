"""Check paired compiler timings offline, using the raw rounds in each report."""

import argparse
import hashlib
import json
import math
import random
import re
from pathlib import Path
from statistics import median

from bench.language.workloads import generate

AGENT = Path(__file__).resolve().parents[1]
DEFAULTS = (AGENT / "compiler.json", AGENT / "applications.json")
SIDES = ("before", "after")
TARGETS = ("linux-x64", "linux-arm64")
APPS = ("oil", "ojq", "gallery")


def interval(values):
    """Invert the two-sided sign test for the median, as in bench/gaps.py."""
    ordered = sorted(values)
    n = len(ordered)
    if n < 6:
        raise ValueError("need at least six pairs for a finite 95% interval")
    tail = 0
    # At most 2.5% in each tail. Use integer arithmetic for the binomial CDF.
    for rank in range(n):
        tail += math.comb(n, rank)
        if 40 * tail > (1 << n):
            return [ordered[rank - 1], ordered[-rank]]


def compare(before, after, margin):
    deltas = [a - b for b, a in zip(before, after, strict=True)]
    changes = [100 * d / b for d, b in zip(deltas, before, strict=True)]
    low, high = interval(changes)
    if low > margin:
        status = "regression"
    elif low > 0:
        status = "slower"
    elif high < 0:
        status = "faster"
    else:
        status = "inconclusive"
    return {
        "status": status,
        "pairs": len(deltas),
        "wins": sum(d < 0 for d in deltas),
        "ties": deltas.count(0),
        "losses": sum(d > 0 for d in deltas),
        "before_ms": median(before) / 1e6,
        "after_ms": median(after) / 1e6,
        "paired_median_ms": median(deltas) / 1e6,
        "interval_95_ms": [d / 1e6 for d in interval(deltas)],
        "paired_median_pct": median(changes),
        "interval_95_pct": [low, high],
    }


def check_hash(value, label, size=64):
    if not isinstance(value, str) or not re.fullmatch(f"[0-9a-f]{{{size}}}", value):
        raise ValueError(f"{label}: invalid digest")


def check_times(values, count, label):
    if not isinstance(values, list) or len(values) != count:
        raise ValueError(f"{label}: expected {count} durations")
    for i, value in enumerate(values, 1):
        if type(value) is not int or not 0 < value < 2**63:
            raise ValueError(
                f"{label} round {i}: expected positive integer nanoseconds"
            )


def check_schedule(report, jobs):
    runs, warmups = report["runs"], report["warmups"]
    if type(runs) is not int or runs < 6 or type(warmups) is not int or warmups < 0:
        raise ValueError("expected at least six runs and nonnegative warmups")
    if report["clock"] != "perf_counter_ns" or type(report["random_seed"]) is not int:
        raise ValueError("expected perf_counter_ns and integer random_seed")
    order = report["pair_order_first_side"]
    if not isinstance(order, list) or len(order) != runs + warmups:
        raise ValueError("incomplete pair schedule")
    rng = random.Random(report["random_seed"])
    for i, recorded in enumerate(order, 1):
        expected = [
            f"{key}/{rng.sample(SIDES, 2)[0]}" for key in rng.sample(jobs, len(jobs))
        ]
        if recorded != expected:
            raise ValueError(f"pair schedule disagrees with seed in round {i}")


def synthetic_inputs():
    cases = {}
    for case in generate():
        for program in (case, case.with_reverse_order().forward):
            digest = hashlib.sha256(b"\n".join(program.files.values())).hexdigest()
            cases[program.name] = (program, digest)
    return cases


def analyze(report, margin):
    if not isinstance(report, dict):
        raise TypeError("expected a paired compiler report")
    if report.get("study") == "compiler":
        suite = "compiler"
        hashes = report["sha256"]
        inputs = synthetic_inputs()
    elif "study" not in report and "compilers" in report:
        suite = "applications"
        compilers = report["compilers"]
        hashes = {s: compilers[s]["sha256"] for s in SIDES}
        for side in SIDES:
            check_hash(compilers[side]["revision"], f"{side} revision", 40)
        inputs = report["inputs"]
        if not isinstance(inputs, dict) or inputs.keys() != set(APPS):
            raise ValueError("expected oil, ojq and gallery inputs")
        for name in APPS:
            check_hash(inputs[name]["input_sha256"], f"{name} input")
    else:
        raise ValueError("unsupported study")
    if not isinstance(hashes, dict) or hashes.keys() != set(SIDES):
        raise ValueError("expected before and after compiler hashes")
    for side in SIDES:
        check_hash(hashes[side], f"{side} compiler")

    # Derive runner order independently of JSON object key ordering.
    names = inputs if suite == "compiler" else APPS
    jobs = [f"{name}/{target}" for name in names for target in TARGETS]
    results = report["results"]
    if not isinstance(results, dict) or results.keys() != set(jobs):
        raise ValueError(f"expected all {len(jobs)} {suite} jobs exactly once")
    check_schedule(report, jobs)
    rows = {}
    for key in jobs:
        row = results[key]
        check_hash(row["output_sha256"], f"{key} output")
        if suite == "compiler":
            name, target = key.split("/")
            program, digest = inputs[name]
            if (
                row["input_sha256"] != digest
                or row["args"] != program.arguments(target)
                or row["stdout"] != program.stdout.decode()
            ):
                raise ValueError(f"{key}: generated workload mismatch")
            for side in SIDES:
                check_times(
                    row[side]["warmups_ns"], report["warmups"], f"{key}/{side} warmup"
                )
            samples = {s: row[s]["samples_ns"] for s in SIDES}
        else:
            if key == "oil/linux-x64" and row["output_sha256"] != hashes["after"]:
                raise ValueError("oil/linux-x64 output differs from the after compiler")
            samples = row["samples_ns"]
        if not isinstance(samples, dict) or samples.keys() != set(SIDES):
            raise ValueError(f"{key}: expected paired samples")
        for side in SIDES:
            check_times(samples[side], report["runs"], f"{key}/{side}")
        rows[key] = compare(samples["before"], samples["after"], margin)
    return suite, hashes, rows


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "reports", type=Path, nargs="*", help="one or both paired studies"
    )
    parser.add_argument(
        "--margin", type=float, default=5, help="slowdown allowance in %% (default 5)"
    )
    args = parser.parse_args()
    if not math.isfinite(args.margin) or args.margin < 0:
        parser.error("margin must be finite and nonnegative")
    studies = {}
    pair = None
    revisions = None
    for path in args.reports or DEFAULTS:
        try:
            report = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
            suite, hashes, rows = analyze(report, args.margin)
            if suite in studies:
                raise ValueError(f"duplicate {suite} study")
            if pair is not None and hashes != pair:
                raise ValueError("reports compare different compiler hashes")
            if suite == "applications":
                revisions = {s: report["compilers"][s]["revision"] for s in SIDES}
            pair = hashes
            studies[suite] = rows
        except (OSError, ValueError, TypeError, KeyError) as error:
            parser.error(f"{path}: {error}")
    regressions = sorted(
        f"{suite}/{key}"
        for suite, rows in studies.items()
        for key, row in rows.items()
        if row["status"] == "regression"
    )
    summary = {
        "sha256": pair,
        "revisions": revisions,
        "margin_pct": args.margin,
        "regressions": regressions,
        "studies": studies,
    }
    print(json.dumps(summary, sort_keys=True, indent=2, allow_nan=False))
    return int(bool(regressions))


if __name__ == "__main__":
    raise SystemExit(main())
