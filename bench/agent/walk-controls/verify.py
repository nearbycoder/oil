"""Audit the saved walk controls without compiling, running tools or constructing a tree."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median

from bench.agent.regression import compare
from . import run


# The published images are x64 only. Pin the separate, untimed cross-builds here.
ARM = {
    "before": {
        "ofd": (173964, "2efc24def016d49f779b0bc4ea5c4c97586690e8e1b9b357a04acf1621c4518c"),
        "odu": (85044, "be0ebc602d906c6a7c236692d1e8a6405056380c42f95fb024c9a551bc2f1f6c"),
    },
    "after": {
        "ofd": (190812, "f0ff1057321d00045c2bbfd276eb9e8382806808f0bc49fb2fdc92ad84e4eac0"),
        "odu": (89632, "42aff189d32ced3cc9466df490006c4a72acc255cb77d0c4eb577428eaff7d66"),
    },
}


def expect(value, expected, label):
    # JSON true, 1 and 1.0 must remain distinct even inside nested records.
    if json.dumps(value, sort_keys=True, allow_nan=False) != json.dumps(expected, sort_keys=True, allow_nan=False):
        raise ValueError(f"unexpected {label}")


def oracle(fs, refs):
    """Reconstruct every path and byte independently of the filesystem."""
    paths, total = [], 0
    digest = hashlib.sha256()
    for i in range(128):
        for j in range(128):
            ext = (b"rs", b"md", b"oil", b"txt")[(i + j) % 4]
            path = b"pkg%03d/part%03d." % (i, j) + ext
            data = b"x" * ((11 * j + i) % 128)
            total += len(data)
            digest.update(path + b"\0" + data + b"\0")
            paths.append(b"./" + path + b"\n")
    # The allocated count is pinned by both reports, not inferred from file sizes.
    fixture = dict(files=len(paths), sha256=digest.hexdigest(), allocated="65024\t.\n")
    if fs == "tmpfs":
        paths.reverse()  # Observed kernel enumeration order on this host.
    outputs = dict(allfiles=b"".join(paths), find=b"".join(p for p in paths if p.endswith(b".rs\n")),
                   usage=fixture["allocated"].encode(), apparent=f"{total}\t.\n".encode())
    expected = {}
    for task, data in outputs.items():
        normalized = run.identity(b"".join(sorted(data.splitlines(keepends=True))))
        expected[task] = {}
        for side in run.REVISIONS:
            expect(normalized, refs[side]["tasks"][task]["output"], f"{task} published output")
            expected[task][side] = dict(status=0, stderr_bytes=0, stdout_sha256=run.suite.sha(data),
                                        normalized=normalized)
    return fixture, expected


def check_clock(row):
    if type(row["unix_ns"]) is not int or row["unix_ns"] <= 0:
        raise ValueError("missing timestamp")
    load = row["loadavg"]
    if not isinstance(load, list) or len(load) != 3 or any(
        type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in load
    ):
        raise ValueError("invalid system load")


def check_rounds(study):
    rounds = study["rounds"]
    check_clock(study["end"])
    for row, (number, order), following in zip(rounds, run.schedule(), [*rounds[1:], study["end"]], strict=True):
        check_clock(row)
        expect(row["round"], number, "round index")
        elapsed = 0
        for pair, (task, first) in zip(row["pairs"], order, strict=True):
            expect([pair["task"], pair["first"]], [task, first], "shuffled order")
            if pair.keys() != {"task", "first", "before", "after"}:
                raise ValueError("changed pair members")
            for side in run.REVISIONS:
                wall, cpu, rss, status = pair[side]
                if any(type(x) is not int or x <= 0 for x in (wall, cpu, rss)) or wall % 100 or cpu % 1000:
                    raise ValueError(f"invalid meter reading for {task}/{side}")
                expect(status, 0, "exit status")
                elapsed += wall
        if following["unix_ns"] - row["unix_ns"] < elapsed:
            raise ValueError("elapsed time cannot contain the measured commands")
    expect(study["summary"], run.summarize(rounds), "paired summaries")


def balanced_blocks(study, task):
    # A sensitivity check for second-position effects. Weight both orders
    # equally within a block and treat the whole block as one observation.
    pairs = [p for row in study["rounds"] if row["round"] >= 0 for p in row["pairs"] if p["task"] == task]
    blocks = []
    for start in range(0, len(pairs), 8):
        block = pairs[start:start + 8]
        changes = []
        for first in run.REVISIONS:
            values = [p["after"][0] - p["before"][0] for p in block if p["first"] == first]
            if len(values) != 4:
                raise ValueError("unbalanced first positions")
            changes.append(median(values))
        blocks.append(sum(changes) / 2e6)
    return median(blocks), compare.interval(blocks)


def verify(report):
    plan = run.protocol()
    expect(report["protocol"], plan, "source, command or harness identity")
    host = report["host"]
    expect(host["affinity"], [9], "CPU affinity")
    if not host["platform"].startswith("Linux-") or "x86_64" not in host["platform"]:
        raise ValueError("expected Linux x64")
    for field in ("cpu", "python", "siblings", "bwrap", "clang", "qemu"):
        if not isinstance(host[field], str) or not host[field].strip():
            raise ValueError(f"missing {field}")
    compare.check_hash(host["meter"]["sha256"], "meter")
    if type(host["meter"]["bytes"]) is not int or host["meter"]["bytes"] <= 0:
        raise ValueError("invalid meter size")
    expect(report["arm64_binaries"],
           {side: {p: dict(bytes=size, sha256=h) for p, (size, h) in binaries.items()}
            for side, binaries in ARM.items()}, "ARM64 images")
    studies = report["studies"]
    expect([s["filesystem"] for s in studies], ["tmpfs", "btrfs"], "filesystem coverage")
    results = []
    for study in studies:
        fs = study["filesystem"]
        fixture, parity = oracle(fs, plan["revisions"])
        expect(study["fixture"], fixture, f"{fs} fixture")
        for key in ("pre", "post", "arm64"):
            expect(study[key], parity, f"{fs} {key} output or status")
        check_rounds(study)
        for task in run.TASKS:
            wall = study["summary"][task]["wall"]
            point, (low, high) = balanced_blocks(study, task)
            lo, hi = wall["interval_95_pct"]
            results.append(f"{fs:5} {task:8}  {wall['paired_median_pct']:+6.2f}% [{lo:+6.2f}, {hi:+6.2f}]"
                           f"   {point:+.4f} ms [{low:+.4f}, {high:+.4f}]")
    if studies[0]["end"]["unix_ns"] >= studies[1]["rounds"][0]["unix_ns"]:
        raise ValueError("overlapping studies")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=run.HERE / "raw.json")
    args = parser.parse_args()
    try:
        report = json.loads(args.path.read_bytes(), object_pairs_hook=compare.unique_keys)
        results = verify(report)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
        parser.error(str(error))
    print("Verified 128 measured pairs per task and filesystem, two warmups each and 16 ARM64 replays.")
    print("                 Paired wall change [95%]    Order-balanced blocks [95%]")
    print(*results, sep="\n")


if __name__ == "__main__":
    main()
