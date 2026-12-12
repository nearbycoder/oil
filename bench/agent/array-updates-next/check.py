"""Verify the archived array_set measurements offline or replay the binaries."""

import argparse
from importlib import import_module
from math import comb
from pathlib import Path
import tempfile

from bench.agent.regression import compare
from . import run

original = import_module("bench.agent.array-updates.check")
# Sorted manifest of compiler sources, tools, translations, images and map sizes.
MANIFEST = "69f91ce6ae8a55405d1cbbbb5ccff0dac55e518792e39ba22da70d0ee4ad9296"
RUNTIME = [key for key in run.jobs() if "/run/" in key]


def simultaneous(changes):
    """Invert the sign test with a Bonferroni bound over both runs' runtime comparisons."""
    values = sorted(changes)
    n = len(values)
    tail = 0
    for rank in range(n):
        tail += comb(n, rank)
        # At most 0.05 / (2 tails * 2 collections * number of jobs) in each tail.
        if 40 * 2 * len(RUNTIME) * tail > 2**n:
            if not rank:
                raise ValueError("too few observations for a finite interval")
            return values[rank - 1], values[-rank]
    raise ValueError("empty sample")


def analyze(report, study):
    if run.prior.digest(report["plan"]) != run.prior.digest(run.plan(study)):
        raise ValueError("different source, patch, traces, oracle or settings")
    if run.prior.digest(report["manifest"]) != MANIFEST:
        raise ValueError("different tools, translations or programs")
    host = report["host"]
    if (host["core"] != run.prior.CPU or not host["platform"].startswith("Linux-")
            or "x86_64" not in host["platform"] or not host["qemu"].startswith("qemu-aarch64")
            or not all(host[k] for k in ("cpu", "siblings", "governor", "filesystem", "python"))):
        raise ValueError("wrong host, emulator or CPU")
    start = original.timestamp(report["start"])
    samples = {key: [] for key in run.jobs()}
    for i, (row, expected) in enumerate(zip(report["rounds"], run.schedule(study), strict=True)):
        elapsed = 0
        for item, (key, order) in zip(row["samples"], expected, strict=True):
            if item[:2] != [key, order]:
                raise ValueError(f"wrong job or pair order in round {i} for {key}")
            compare.check_times(item[2:], 2, key)
            elapsed += sum(item[2:])
            if i >= run.base.measure.WARMUPS:
                # The original estimator names the reference L and the candidate N.
                first, second = item[2:]
                samples[key].append(("LN", first, second) if order == key[:2]
                                    else ("NL", second, first))
        end = original.timestamp(row["end"])
        if elapsed > (end - start).total_seconds() * 1e9 + 1000:
            raise ValueError(f"timings exceed round {i} window")
        start = end
    rows = {key: original.reads.summarize(pairs) for key, pairs in samples.items()}
    for key in RUNTIME:
        rows[key]["simultaneous"] = simultaneous(100 * (b - a) / a for _, a, b in samples[key])
    return rows


def estimate(row, interval):
    lo, hi = row[interval]
    return f'{row["paired_median_pct"]:+.2f} [{lo:+.2f}, {hi:+.2f}]'


def table(report, study, rows):
    loads = [report["start"]["load"][0], *(row["end"]["load"][0] for row in report["rounds"])]
    yield f"## {study[0]} pairs per job, shuffle {study[1]}"
    yield ""
    yield (f"One-minute load went from {loads[0]:.2f} to {loads[-1]:.2f}. "
           f"Round boundary readings ranged from {min(loads):.2f} to {max(loads):.2f}.")
    yield ""
    yield "Each interval below covers one comparison. A and B times are separate wall medians."
    yield ""
    yield "| Pair and job | A ms | B ms | B vs A % [95%] | A first / B first % | B wins/ties/losses |"
    yield "|---|---:|---:|---:|---:|---:|"
    for key, row in rows.items():
        ab, ba = row["by_order"]
        yield (f'| `{key}` | {row["before_ms"]:.3f} | {row["after_ms"]:.3f} | '
               f'{estimate(row, "interval_95_pct")} | {ab:+.2f} / {ba:+.2f} | '
               f'{row["wins"]}/{row["ties"]}/{row["losses"]} |')
    yield ""


def markdown(first, repeat):
    main = analyze(first, run.MAIN)
    again = analyze(repeat, run.REPEAT)
    if original.timestamp(first["rounds"][-1]["end"]) > original.timestamp(repeat["start"]):
        raise ValueError("overlapping or reversed collections")
    lines = ["# Checked update results on Linux", "",
             "Each prefix names A then B. C is current native, P is patched native and L",
             "is lowered. A positive median paired change means B took longer. Only x64",
             "processes were timed. See the [method and limits](README.md).", "",
             "## Runtime with simultaneous 95% intervals", "",
             "These sign intervals use a Bonferroni correction across all 48 runtime comparisons.",
             "", "| Pair and trace | 64 pairs % | 32 fresh pairs % |", "|---|---:|---:|"]
    for key in RUNTIME:
        lines.append(f'| `{key}` | {estimate(main[key], "simultaneous")} | '
                     f'{estimate(again[key], "simultaneous")} |')
    lines.append("")
    lines.extend(table(first, run.MAIN, main))
    lines.extend(table(repeat, run.REPEAT, again))
    lines.extend(["## Code and file sizes in bytes", "",
                  "Function ranges include generated helpers and exclude the runtime and ELF headers.",
                  "", "| Program | Target | L functions | C functions | P functions | L ELF | C ELF | P ELF | P − C ELF | P − L ELF |",
                  "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for name in run.prior.cases.TRACES:
        images = first["manifest"]["programs"][name]["images"]
        for target in run.base.TARGETS:
            sizes = [images[f"{side}-{target}"] for side in "LCP"]
            columns = " | ".join(str(item[key]) for key in ("function_bytes", "bytes") for item in sizes)
            lower, current, patched = (item["bytes"] for item in sizes)
            lines.append(f"| {name} | {target} | {columns} | {patched - current:+d} | {patched - lower:+d} |")
    return "\n".join(lines) + "\n"


def verify_archive():
    names = ("candidate.patch", "raw.json", "repeat.json", "results.md")
    sums = "".join(f"{run.selfhost.sha((run.HERE / name).read_bytes())}  {name}\n" for name in names)
    if sums != (run.HERE / "SHA256SUMS").read_text():
        raise ValueError("evidence checksums differ")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--directory", type=Path, default=run.HERE)
    cli.add_argument("--replay", action="store_true", help="rebuild and run all correctness checks")
    args = cli.parse_args()
    first, repeat = (original.reads.read(args.directory / name) for name in ("raw.json", "repeat.json"))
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
