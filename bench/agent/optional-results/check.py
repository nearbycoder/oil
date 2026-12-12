"""Validate every paired sample and regenerate the tables without timing."""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import median
import tempfile

from bench.agent.regression import compare
from . import cases, run

# Sorted manifests cover compiler and program identities, function sizes and rejected offsets.
MANIFESTS = {
    "base": "edf08084da4e7c319705d825d20cac581d4c82629babc9d9fad9cd993efef41b",
    "first": "c601c2567f22f8aa4130ebf26d5a7e945121c8da2041ac2beb17621656788715",
    "swap": "fde7478404db66e9d62c5c28c14d6b237ebf35ec0cf047cb90c8612f7a6d2445",
}


def stamp(point):
    if point["affinity"] != [run.CPU] or not math.isfinite(point["load"]) or point["load"] < 0:
        raise ValueError("wrong affinity or load")
    return datetime.fromisoformat(point["utc"])


def analyze(report, study):
    host = report["host"]
    if (host["core"] != run.CPU or not host["platform"].startswith("Linux-")
            or "x86_64" not in host["platform"] or report["revision"] != run.REV
            or report["clock"] != "perf_counter_ns" or report["flags"] != run.STRICT
            or report["columns"] != ["job", "order", "first_ns", "second_ns"]
            or report["batches"] != list(map(list, run.STUDIES[study]))
            or report["warmups"] != run.measure.WARMUPS or report["fixtures"] != run.fixtures(study)):
        raise ValueError("different host, inputs, outputs or collection plan")
    if run.selfhost.sha(json.dumps(report["manifest"], sort_keys=True).encode()) != MANIFESTS[study]:
        raise ValueError("unexpected compiler, source, executable, map sizes or rejection locations")
    window = stamp(report["end"]) - stamp(report["start"])
    offset = elapsed = 0
    results = []
    for count, seed in run.STUDIES[study]:
        samples = {key: [] for key, *_ in cases.inputs(study)}
        stop = offset + count + run.measure.WARMUPS
        rows = report["rounds"][offset:stop]
        for i, (row, plan) in enumerate(zip(rows, run.schedule(count, seed, study), strict=True)):
            for item, (job, order) in zip(row, plan, strict=True):
                if item[:2] != [job, order]:
                    raise ValueError(f"wrong job or order at round {offset + i}")
                compare.check_times(item[2:], 2, job)
                elapsed += sum(item[2:])
                if i >= run.measure.WARMUPS:
                    r, d = item[2:] if order == "RD" else item[2:][::-1]
                    samples[job].append((order, r, d))
        offset = stop
        for job, values in samples.items():
            _, record, direct = zip(*values)
            stats = compare.compare(record, direct, 0)
            by_order = [median(100 * (d - r) / r for o, r, d in values if o == order)
                        for order in ("RD", "DR")]
            results.append((job, stats, *by_order))
    if len(report["rounds"]) != offset or elapsed > window.total_seconds() * 1e9 + 1000:
        raise ValueError("extra samples or durations exceed collection window")
    return results


def markdown(directory, replay):
    print("# Optional successes on Linux\n")
    print("R uses a record. D returns the option directly. [Method and limits](README.md)\n")
    print("| Program | Target | R functions | D functions | R ELF | D ELF | D − R bytes |")
    print("|---|---|---:|---:|---:|---:|---:|")
    results = []
    for study in run.STUDIES:
        report = json.loads((directory / f"{study}.json").read_bytes(), object_pairs_hook=compare.unique_keys)
        results.extend((study, *row) for row in analyze(report, study))
        manifest = report["manifest"]
        if replay:
            with tempfile.TemporaryDirectory() as tmp:
                if run.preflight(Path(tmp).resolve(), run.runner(run.ARM, run.X64), study) != manifest:
                    raise ValueError(f"{study} did not reproduce the recorded builds")
        for name in (["gauge", "alerts"] if study == "base" else [study]):
            for target in (run.X64, run.ARM):
                images = manifest[target][name]
                r, d = (images[s]["elf"]["bytes"] for s in "RD")
                fr, fd = (sum(images[s]["functions"].values()) for s in "RD")
                if d - r != fd - fr:
                    raise ValueError("image change outside mapped functions")
                print(f"| {name} | {target} | {fr} | {fd} | {r} | {d} | {d - r:+d} |")
    print("\n## Linux x64 elapsed time\n")
    print("Positive changes mean D took longer. RD launches the record first.\n")
    print("| Run | Trace | Pairs | R ms | D ms | Paired % [95%] | RD / DR % | D wins/ties/losses |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for study, job, row, rd, dr in results:
        lo, hi = row["interval_95_pct"]
        print(f'| {study} | {job} | {row["pairs"]} | {row["before_ms"]:.3f} | {row["after_ms"]:.3f} | '
              f'{row["paired_median_pct"]:+.2f} [{lo:+.2f}, {hi:+.2f}] | {rd:+.2f} / {dr:+.2f} | '
              f'{row["wins"]}/{row["ties"]}/{row["losses"]} |')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=cases.HERE)
    parser.add_argument("--replay", action="store_true", help="rebuild, execute and check all rejections")
    args = parser.parse_args()
    markdown(args.directory, args.replay)
