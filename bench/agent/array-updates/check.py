"""Validate both x64 collections and regenerate the tables offline."""

import argparse
from datetime import datetime, timezone
from importlib import import_module
import math
from pathlib import Path
import tempfile

from bench.agent.regression import compare
from . import run

reads = import_module("bench.agent.array-reads.check")
# Pinned tool, translation, ELF and mapped function sizes. Recompute with --replay.
MANIFEST = "4645c3919c40193d797a3e55c6040852335e6cdca3fee9daff8f46b346a7e78d"


def timestamp(stamp):
    when = datetime.fromisoformat(stamp["utc"])
    if (when.tzinfo != timezone.utc or stamp["affinity"] != [run.CPU] or len(stamp["load"]) != 3
            or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in stamp["load"])):
        raise ValueError("invalid timestamp, CPU affinity or load")
    return when


def analyze(report, study):
    if run.digest(report["plan"]) != run.digest(run.plan(study)):
        raise ValueError("different toolchain, inputs, oracle or settings")
    if run.digest(report["manifest"]) != MANIFEST:
        raise ValueError("different tools, translations or images")
    host = report["host"]
    if (host["core"] != run.CPU or not host["platform"].startswith("Linux-")
            or "x86_64" not in host["platform"] or not host["qemu"].startswith("qemu-aarch64")
            or not all(host[k] for k in ("cpu", "siblings", "governor", "filesystem", "python"))):
        raise ValueError("wrong host, emulator or CPU")
    start = timestamp(report["start"])
    samples = {job: [] for job in run.jobs()}
    for i, (row, expected) in enumerate(zip(report["rounds"], run.schedule(study), strict=True)):
        elapsed = 0
        for item, (job, order) in zip(row["samples"], expected, strict=True):
            if item[:2] != [job, order]:
                raise ValueError(f"wrong job or pair order in round {i} for {job}")
            compare.check_times(item[2:], 2, job)
            elapsed += sum(item[2:])
            if i >= run.base.measure.WARMUPS:
                lower, native = item[2:] if order == "LN" else item[2:][::-1]
                samples[job].append((order, lower, native))
        end = timestamp(row["end"])
        if elapsed > (end - start).total_seconds() * 1e9 + 1000:
            raise ValueError(f"timings exceed round {i} window")
        start = end
    return {job: reads.summarize(pairs) for job, pairs in samples.items()}


def table(report, study):
    rows = analyze(report, study)
    loads = [report["start"]["load"][0], *(row["end"]["load"][0] for row in report["rounds"])]
    yield f"## {study[0]} pairs per job, shuffle {study[1]}"
    yield ""
    yield (f"One-minute load went from {loads[0]:.2f} to {loads[-1]:.2f}. "
           f"Round boundary readings ranged from {min(loads):.2f} to {max(loads):.2f}.")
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
    if timestamp(first["rounds"][-1]["end"]) > timestamp(repeat["start"]):
        raise ValueError("overlapping or reversed collections")
    lines = ["# Checked updates on Linux", "",
             "L is lowered and N is native. Times are separate wall medians. Positive changes",
             "mean native took longer. Both build targets used the x64 compiler. Only the",
             "full build includes translation on L. See the [method and limits](README.md).", ""]
    lines.extend(table(first, run.MAIN))
    lines.extend(table(repeat, run.REPEAT))
    lines.extend(["## Code and file sizes in bytes", "",
                  "Function ranges include generated helpers and exclude the shared runtime and ELF headers.",
                  "", "| Program | Target | L functions | N functions | L ELF | N ELF | N − L ELF |",
                  "|---|---|---:|---:|---:|---:|---:|"])
    for name in run.cases.TRACES:
        images = first["manifest"]["programs"][name]["images"]
        for target in run.base.TARGETS:
            lower, native = (images[f"{side}-{target}"] for side in "LN")
            lines.append(f'| {name} | {target} | {lower["function_bytes"]} | {native["function_bytes"]} | '
                         f'{lower["bytes"]} | {native["bytes"]} | {native["bytes"] - lower["bytes"]:+d} |')
    return "\n".join(lines) + "\n"


def verify_archive():
    names = ("raw.json", "repeat.json", "results.md")
    sums = "".join(f"{run.selfhost.sha((run.HERE / name).read_bytes())}  {name}\n" for name in names)
    if sums != (run.HERE / "SHA256SUMS").read_text():
        raise ValueError("evidence checksums differ")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--directory", type=Path, default=run.HERE)
    cli.add_argument("--replay", action="store_true", help="rebuild and execute all correctness checks")
    args = cli.parse_args()
    first, repeat = (reads.read(args.directory / name) for name in ("raw.json", "repeat.json"))
    output = markdown(first, repeat)
    if args.directory.resolve() == run.HERE:
        verify_archive()
        if output != (run.HERE / "results.md").read_text():
            raise ValueError("results differ from archived tables")
    if args.replay:
        with tempfile.TemporaryDirectory() as tmp:
            if run.preflight(Path(tmp).resolve(), first["plan"]) != first["manifest"]:
                raise ValueError("rebuilt tools, translations or programs differ")
    print(output, end="")


if __name__ == "__main__":
    main()
