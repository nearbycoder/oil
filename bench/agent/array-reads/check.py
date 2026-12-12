"""Verify the observations offline and regenerate the paired estimates."""

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import median
import tempfile

from bench.agent.regression import compare
from . import run

# Sorted SHA-256 and byte-count manifest of both tools, lowered sources and eight ELFs.
MANIFEST = "285275b47ee1ccc79909bdc4a8b467b7623c64f7a4a789876b13f5663ef3c153"


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=compare.unique_keys)


def timestamp(stamp):
    if (stamp["affinity"] != [run.CPU] or len(stamp["load"]) != 3 or
            any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in stamp["load"])):
        raise ValueError("invalid CPU affinity or load")
    return datetime.fromisoformat(stamp["utc"])


def summarize(samples):
    _, lower, native = zip(*samples)
    row = compare.compare(lower, native, 0)
    row["by_order"] = [median(100 * (n - base) / base for order, base, n in samples if order == key)
                       for key in ("LN", "NL")]
    return row


def analyze(report, study):
    if report["plan"] != run.plan(study):
        raise ValueError("wrong toolchain revision, inputs, oracle or settings")
    if run.selfhost.sha(json.dumps(report["manifest"], sort_keys=True).encode()) != MANIFEST:
        raise ValueError("wrong tools, lowered source or images")
    host = report["host"]
    if (host["core"] != run.CPU or not host["platform"].startswith("Linux-")
            or "x86_64" not in host["platform"]):
        raise ValueError("wrong host or CPU")
    window = timestamp(report["end"]) - timestamp(report["start"])
    elapsed = 0
    samples = {job: [] for job in run.jobs()}
    for i, (row, jobs) in enumerate(zip(report["rounds"], run.schedule(study), strict=True)):
        for item, (job, order) in zip(row, jobs, strict=True):
            if item[:2] != [job, order]:
                raise ValueError(f"wrong pair in round {i} for {job}")
            compare.check_times(item[2:], 2, job)
            elapsed += sum(item[2:])
            if i >= run.measure.WARMUPS:
                lower, native = item[2:] if order == "LN" else item[2:][::-1]
                samples[job].append((order, lower, native))
    if elapsed > window.total_seconds() * 1e9 + 1000:
        raise ValueError("timings exceed the collection window")
    return {job: summarize(values) for job, values in samples.items()}


def table(report, study):
    rows = analyze(report, study)
    start, end = (report[k]["load"][0] for k in ("start", "end"))
    yield f"## {study[0]} pairs per job, shuffle {study[1]}"
    yield ""
    yield f"One-minute load went from {start:.2f} to {end:.2f}."
    yield ""
    yield "| Job | L ms | N ms | Paired % [95%] | L first / N first % | N wins/ties/losses |"
    yield "|---|---:|---:|---:|---:|---:|"
    for job, row in rows.items():
        lo, hi = row["interval_95_pct"]
        ln, nl = row["by_order"]
        yield (f'| `{job}` | {row["before_ms"]:.3f} | {row["after_ms"]:.3f} | '
               f'{row["paired_median_pct"]:+.2f} [{lo:+.2f}, {hi:+.2f}] | {ln:+.2f} / {nl:+.2f} | '
               f'{row["wins"]}/{row["ties"]}/{row["losses"]} |')
    yield ""


def markdown(first, repeat):
    lines = ["# Checked reads on Linux", "",
             "L is lowered and N is native. Times are separate wall medians. Positive changes",
             "mean native took longer. See the [method and limits](README.md).", ""]
    lines.extend(table(first, run.MAIN))
    lines.extend(table(repeat, run.REPEAT))
    lines.extend(["## Whole ELF files", "", "| Program | Target | L bytes | N bytes | N − L |",
                  "|---|---|---:|---:|---:|"])
    for name in run.cases.TRACES:
        images = first["manifest"]["programs"][name]["images"]
        for target in run.TARGETS:
            lower, native = (images[f"{side}-{target}"]["bytes"] for side in "LN")
            lines.append(f"| {name} | {target} | {lower} | {native} | {native - lower:+d} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=run.HERE)
    parser.add_argument("--replay", action="store_true", help="rebuild and rerun correctness checks")
    args = parser.parse_args()
    first = read(args.directory / "raw.json")
    repeat = read(args.directory / "repeat.json")
    output = markdown(first, repeat)
    if args.replay:
        with tempfile.TemporaryDirectory() as tmp:
            if run.preflight(Path(tmp).resolve(), first["plan"]) != first["manifest"]:
                raise ValueError("rebuilt tools, translations or executables differ")
    print(output)


if __name__ == "__main__":
    main()
