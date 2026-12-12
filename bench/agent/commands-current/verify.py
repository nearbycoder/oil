"""Audit both saved runs offline and reproduce the paired wall-time tables."""

import argparse
import json
import random
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from bench import gaps, run, series
from bench.agent.regression.compare import unique_keys
from . import collect

HERE = Path(__file__).resolve().parent
# Of the five Oil images, only ofd changed from the two archived studies.
OFD = (172965, "69824fdebbaf0bc0f7b2072b9b28006996b139fdaa1f8fdc65c1785ddd21cb25")


def check_stamp(stamp):
    load = stamp["loadavg"]
    if len(load) != 3 or any(not gaps.finite_number(x) or x < 0 for x in load):
        raise ValueError("invalid load averages")
    if type(stamp["unix_ns"]) is not int or stamp["unix_ns"] <= 0:
        raise ValueError("invalid timestamp")
    return stamp["unix_ns"]


def verify(studies):
    if len(studies) != 2:
        raise ValueError("expected two runs")
    # Check every sample and median, full coverage, CLI arguments, equal
    # environments and executable identities, and reject duplicate runs.
    summary = series.summarize(studies)
    archived = collect.reference()
    prior = archived["environment"]
    versions = dict(prior["versions"], oil=f"bootstrap linux-x64 {collect.COMPILER[:12]}")
    previous_end = 0
    previous_host = None
    for study in studies:
        meta = study["environment"]
        if (meta["suite"], meta["core"], meta["runs"]) != ("freestanding", collect.CORE, collect.ROUNDS):
            raise ValueError("expected 31 freestanding rounds on CPU 9")
        for key in ("cpu", "platform", "columns", "warmups", "inputs", "files"):
            if meta[key] != prior[key]:
                raise ValueError(f"changed {key}")
        if meta["versions"] != versions:
            raise ValueError("changed versions")
        collect.check_build(meta["compiler_sha256"], meta["compiler_source_sha256"], meta["sources"])
        if list(study["results"]) != list(run.CASES):
            raise ValueError("changed workload order")
        for task, row in study["results"].items():
            size, digest, (oil, blood, native) = series.identity(task, archived["results"][task])
            if run.CASES[task][1] == "bfd":
                oil = OFD
            if series.identity(task, row) != (size, digest, (oil, blood, native)):
                raise ValueError(f"{task}: unexpected output or executable")

        context = study["collection"]
        if context["revision"] != collect.REVISION or context["archives"] != collect.ARCHIVES:
            raise ValueError("changed source or archive revision")
        if context["harness"] != collect.harness():
            raise ValueError("changed harness")
        host = {key: context[key] for key in ("filesystem", "logical_cpus", "siblings", "governor",
                                             "python", "bwrap", "meter_sha256")}
        if host["filesystem"] != "tmpfs" or host["siblings"] != "9,25" or host["logical_cpus"] != 32:
            raise ValueError("unexpected filesystem or CPU topology")
        if previous_host is not None and host != previous_host:
            raise ValueError("changed host or timer")
        previous_host = host
        start, end = check_stamp(context["start"]), check_stamp(context["end"])
        wall_ms = sum(s[0] for row in study["results"].values()
                      for tool in row["tools"].values() for s in tool["samples"])
        if previous_end >= start or end - start < wall_ms * 1e6:
            raise ValueError("overlapping or impossible collection windows")
        previous_end = end
    return summary


def orders():
    # Reconstruct run.measure's continuous shuffle, including the warmups.
    rng = random.Random(42)
    for task, (native, blood, *_) in run.CASES.items():
        order = ["oil", native, blood]
        rounds = []
        for i in range(2 + collect.ROUNDS):
            rng.shuffle(order)
            if i >= 2:
                rounds.append(order.copy())
        yield task, rounds


def by_order(row, peer, schedule):
    groups = [[], []]
    samples = row["tools"]
    for order, oil, other in zip(schedule, samples["oil"]["samples"], samples[peer]["samples"],
                                 strict=True):
        groups[order.index("oil") > order.index(peer)].append(oil[0] - other[0])
    return len(groups[0]), median(groups[0]), median(groups[1])


def markdown(studies):
    summary = verify(studies)
    schedule = dict(orders())
    yield "# Linux x64 paired wall times"
    yield ""
    yield ("Times are in milliseconds. Each difference is Oil minus its peer in the same "
           "round. Negative favors Oil. See [method and limits](README.md).")
    for i, study in enumerate(studies):
        yield ""
        yield f"## Run {i + 1}"
        yield ""
        start, end = (study["collection"][key] for key in ("start", "end"))
        timestamps = [datetime.fromtimestamp(s["unix_ns"] / 1e9, timezone.utc) for s in (start, end)]
        yield (f'{timestamps[0]:%Y-%m-%d %H:%M:%S} to {timestamps[1]:%H:%M:%S} UTC. '
               f'One-minute load went from {start["loadavg"][0]:.2f} to {end["loadavg"][0]:.2f}.')
        for group in ("Blood", "Native"):
            rows = [r for r in summary["comparisons"] if (r["rival"] in run.PINS) == (group == "Blood")]
            pairs = [r["batches"][i]["paired"] for r in rows]
            wins, ties, losses = (sum(p[k] for p in pairs) for k in ("wins", "ties", "losses"))
            below = sum(p["interval_95_ms"][1] < 0 for p in pairs)
            yield ""
            yield f"### {group}"
            yield ""
            yield (f"Oil had {wins} wins, {ties} ties and {losses} losses. "
                   f"{below} of {len(rows)} intervals fell entirely below zero.")
            yield ""
            yield ("| Task | Peer | Oil median | Peer median | Wins / ties / losses | Paired median [95% interval] "
                   "| Oil earlier, rounds | Median when earlier / later |")
            yield "|---|---|---:|---:|---:|---:|---:|---:|"
            for r, p in zip(rows, pairs, strict=True):
                task, peer = r["task"], r["rival"]
                b = r["batches"][i]
                low, high = p["interval_95_ms"]
                n, first, last = by_order(study["results"][task], peer, schedule[task])
                yield (f'| {task} | {peer} | {b["oil_ms"]:.4f} | {b["rival_ms"]:.4f} '
                       f'| {p["wins"]} / {p["ties"]} / {p["losses"]} '
                       f'| {p["median_ms"]:+.4f} [{low:+.4f}, {high:+.4f}] '
                       f'| {n} | {first:+.4f} / {last:+.4f} |')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=HERE)
    args = parser.parse_args()
    studies = [json.loads((args.directory / f"run-{i}.json").read_bytes(), object_pairs_hook=unique_keys)
               for i in (1, 2)]
    print("\n".join(markdown(studies)))


if __name__ == "__main__":
    main()
