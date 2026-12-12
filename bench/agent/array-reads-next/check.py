"""Check both archives and regenerate the paired results without running Oil."""

import argparse
import json
from pathlib import Path
import tempfile

from bench.agent.regression import compare
from . import run
from .run import base, original

MANIFEST = "6902c276ea9e7d82c806159ee62f02d27c585ba4be355c2036d930c37e6b51a1"


def analyze(report, study):
    if report["plan"] != run.plan(study):
        raise ValueError("incorrect revisions, workloads, oracle or settings")
    if run.selfhost.sha(json.dumps(report["manifest"], sort_keys=True).encode()) != MANIFEST:
        raise ValueError("unexpected tools, sources or executable bytes")
    host = report["host"]
    if (host["core"] != base.CPU or not host["platform"].startswith("Linux-")
            or "x86_64" not in host["platform"]):
        raise ValueError("incorrect host or CPU")
    window = original.timestamp(report["end"]) - original.timestamp(report["start"])
    samples = {key: [] for key in run.jobs()}
    elapsed = 0
    for i, (row, expected) in enumerate(zip(report["rounds"], run.schedule(study), strict=True)):
        for item, (key, order) in zip(row, expected, strict=True):
            if item[:2] != [key, order]:
                raise ValueError(f"wrong job or order in round {i} for {key}")
            compare.check_times(item[2:], 2, key)
            elapsed += sum(item[2:])
            if i >= base.measure.WARMUPS:
                # The original estimator calls its reference L and its candidate N.
                first, second = item[2:]
                samples[key].append(("LN", first, second) if order == key[:2]
                                    else ("NL", second, first))
    if elapsed > window.total_seconds() * 1e9 + 1000:
        raise ValueError("samples exceed the timing window")
    return {key: original.summarize(values) for key, values in samples.items()}


def table(report, study):
    rows = analyze(report, study)
    start, end = (report[k]["load"][0] for k in ("start", "end"))
    yield f"## {study[0]} pairs per job, shuffle {study[1]}"
    yield ""
    yield f"One-minute load went from {start:.2f} to {end:.2f}."
    yield ""
    yield "| Pair and job | A ms | B ms | B vs A % [95%] | A first / B first % | B wins/ties/losses |"
    yield "|---|---:|---:|---:|---:|---:|"
    for key, row in rows.items():
        lo, hi = row["interval_95_pct"]
        ab, ba = row["by_order"]
        yield (f'| `{key}` | {row["before_ms"]:.3f} | {row["after_ms"]:.3f} | '
               f'{row["paired_median_pct"]:+.2f} [{lo:+.2f}, {hi:+.2f}] | {ab:+.2f} / {ba:+.2f} | '
               f'{row["wins"]}/{row["ties"]}/{row["losses"]} |')
    yield ""


def markdown(first, repeat):
    lines = ["# Direct array reads on Linux", "",
             "Each prefix names A then B. L is lowered, P is previous native and N is new",
             "native. Times are separate wall medians. Positive means B took longer.",
             "ARM64 builds time only x64 processes. See the [method and limits](README.md).", ""]
    lines.extend(table(first, run.MAIN))
    lines.extend(table(repeat, run.REPEAT))
    lines.extend(["## Whole ELF files", "",
                  "| Program | Target | L bytes | P bytes | N bytes | N − L | N − P |",
                  "|---|---|---:|---:|---:|---:|---:|"])
    manifest = first["manifest"]
    for name, images in manifest["images"].items():
        previous = manifest["previous"]["programs"][name]["images"]
        for target in base.TARGETS:
            lower, new = (images[f"{side}-{target}"]["bytes"] for side in "LN")
            old = previous[f"N-{target}"]["bytes"]
            lines.append(f"| {name} | {target} | {lower} | {old} | {new} | "
                         f"{new - lower:+d} | {new - old:+d} |")
    return "\n".join(lines)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--directory", type=Path, default=run.HERE)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--replay", action="store_true", help="rebuild and check all images")
    modes.add_argument("--replay-combined", action="store_true",
                       help="verify all program images without the isolated compiler object")
    args = cli.parse_args()
    first, repeat = (original.read(args.directory / file) for file in ("raw.json", "repeat.json"))
    output = markdown(first, repeat)
    if args.replay or args.replay_combined:
        expected = first["manifest"].copy()
        if args.replay_combined:
            del expected["direct"]
        with tempfile.TemporaryDirectory() as tmp:
            rebuilt = run.preflight(Path(tmp).resolve(), first["plan"],
                                    combined_only=args.replay_combined)
            if rebuilt != expected:
                raise ValueError("different tools, lowered source or executable bytes")
    print(output)


if __name__ == "__main__":
    main()
