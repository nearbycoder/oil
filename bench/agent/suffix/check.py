"""Recompute the saved wall-time summaries and check the README without running tools."""

import json
import random

from . import run

REFERENCE = {
    "du": "1063eaadb0bc3bf662f0c1c8d8598330a9fbbd1cb91f3f784c832f626742c6bb",
    "bdu": "f5383541aa159d9108b5f64696f900368fd0b46a7a820a63020d325e7bfcce5d",
}
OUTPUT_KIB = {"*.r?": 40960, "*.rs": 49152, "allocated": 65536}


def check(study, report):
    isolated = study == "isolated"
    rounds, seed, patterns = run.STUDIES[study]
    meta = report["metadata"]
    images = run.DRIVERS if isolated else run.IMAGES | REFERENCE
    for key, value in dict(runs=rounds, core=8, seed=seed, warmups=2, images=images,
                           compiler=run.COMPILER, revisions=run.REVISIONS).items():
        if meta[key] != value:
            raise ValueError(f"{study}: wrong {key}")
    if isolated:
        run.packed_listing()
        if meta["input_sha256"] != run.PACKED or meta["repeat"] != 4096:
            raise ValueError("wrong isolated workload")
    elif meta["filesystem"] != "tmpfs" or report["inputs"]["tree"]["sha256"] != run.TREE:
        raise ValueError(f"{study}: wrong tree")
    if tuple(report["tests"]) != patterns:
        raise ValueError(f"{study}: wrong case order")

    rng = random.Random(seed)
    for pattern, row in report["tests"].items():
        label = f"{study}/{pattern}"
        if not isolated:
            amount = 67108864 if pattern == "apparent" else OUTPUT_KIB[pattern]
            if row["flags"] != run.flags(pattern) or row["stdout"] != f"{amount}\t.\n":
                raise ValueError(f"{label}: wrong command or output")
        count = rounds + meta["warmups"]
        if row["order"] != [run.order(rng, isolated) for _ in range(count)]:
            raise ValueError(f"{label}: wrong round order")
        samples = row["samples"]
        if samples.keys() != images.keys():
            raise ValueError(f"{label}: wrong participants")
        for name, values in samples.items():
            if len(values) != count or any(
                not isinstance(t, list) or len(t) != 1 or type(t[0]) is not int or t[0] <= 0
                for t in values
            ):
                raise ValueError(f"{label}: bad samples for {name}")
        for key, expected in run.summarize(samples).items():
            if row[key] != expected:
                raise ValueError(f"{label}: inconsistent {key}")


def table_rows(study, report):
    for pattern, row in report["tests"].items():
        cells = [study, f"`{pattern}`"]
        cells.extend(f"{v['wall_ns'] / 1e6:.3f}" for v in row["median"].values())
        pair = row["paired_ms"]["after"]
        low, high = pair["interval_95_ms"]
        cells.extend([f"{pair['median_ms']:+.3f} [{low:+.3f}, {high:+.3f}]",
                      f"{pair['wins']}/{report['metadata']['runs']}"])
        yield "| " + " | ".join(cells) + " |"


if __name__ == "__main__":
    readme = (run.HERE / "README.md").read_text().splitlines()
    for study in run.STUDIES:
        data = json.loads((run.HERE / f"{study}.json").read_bytes())
        check(study, data)
        for line in table_rows(study, data):
            if readme.count(line) != 1:
                raise ValueError(f"expected one README row for {line}")
        print(f"Verified {study} with {len(data['tests'])} workloads")
