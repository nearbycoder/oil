"""Regenerate the project reuse tables from a recording without executing Oil."""

import argparse
import json
from collections import Counter
from pathlib import Path

from bench.agent.regression import compare
from . import run


def interval(stats):
    lower, upper = stats["interval_95_ms"]
    return f"{stats['median_ms']:+.2f} [{lower:+.2f}, {upper:+.2f}]"


def tables(data):
    samples = data["samples_ns"]
    run.equal(data["samples_sha256"], run.graph.sample_digest(samples), "sample checksum")
    summary = run.summarize(samples)
    run.equal(data["summary"], summary, "summary")
    print("# Locked project tests after one edit\n")
    print("Times are milliseconds. Clean and cached times are separate medians. "
          "The three differences are paired medians with individual 95% sign intervals. "
          "Negative differences favor the cached or updated command, respectively.\n")
    print("| Project / edit / tests | Old clean | Old cached | Old cached − clean | "
          "New clean | New cached | New cached − clean | New cached − old cached |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for key, row in summary.items():
        cells = [f"`{key}`"]
        for version in run.DRIVERS:
            item = row[version]
            cells.extend([f"{item['clean_ms']:.2f}", f"{item['changed_ms']:.2f}", interval(item["paired"])])
        cells.append(interval(row["new_vs_old_changed"]))
        print("| " + " | ".join(cells) + " |")

    print("\n## Observed commands in the separate correctness run\n")
    print("Counts combine Diamond and Protocol. The 22 requests per row include "
          "eight rejected edits. The last column counts executions of the test program.\n")
    print("| Driver | Tests | Request | opack builds | Suite builds | Project checks | "
          "Runner builds | Runs |")
    print("|---|---|---|---:|---:|---:|---:|---:|")
    for version in run.DRIVERS:
        for job in run.JOBS:
            for phase in ("clean", "changed", "repeat"):
                counts = Counter(step for name in run.graph.NAMES for edit in run.EDITS
                                 for step in data["audit"][name][edit]["traces"][version + "/" + job][phase])
                values = [str(counts[k]) for k in ("build-opack", "build-suite", "check", "build-runner", "run")]
                print(f"| {version} | {job} | {phase} | " + " | ".join(values) + " |")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("recording", type=Path)
    tables(json.loads(cli.parse_args().recording.read_bytes(), object_pairs_hook=compare.unique_keys))
