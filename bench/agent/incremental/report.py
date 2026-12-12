"""Check and summarize the recorded pairs without executing project code."""

import argparse
import json
import random
from pathlib import Path
from statistics import median

from bench.gaps import paired_wall

from .oracle import History, require, snapshots
from .run import COLUMNS, SCHEMA, SHUFFLE, TRACES, WARMUPS, inputs, validate

LOCAL = Path(__file__).with_name("local.json")


def check(data):
    require(data["schema"], SCHEMA, "schema")
    require(data["columns"], COLUMNS, "sample columns")
    meta = data["environment"]
    require(meta["warmups"], WARMUPS, "warmups")
    require(meta["shuffle"], SHUFFLE, "shuffle seed")
    runs = meta["runs"]
    if type(runs) is not int or runs <= 0:
        raise ValueError("expected positive runs")
    count = runs + WARMUPS
    traces = data["traces"]
    require(list(traces), list(TRACES), "traces")
    for name, make in TRACES.items():
        trace = traces[name]
        steps = trace["steps"]
        require(list(steps), [step.name for step in make()], name)
        require(len(trace["copy_ns"]), count, "fixture copies")
        if any(type(t) is not int or t <= 0 for t in trace["copy_ns"]):
            raise ValueError("invalid copy duration")
        history = History()
        for step, files, lock, refresh in snapshots(make()):
            row = steps[step.name]
            obs = row["observation"]
            validate(history, step, files, lock, obs)
            require(len(row["samples"]), count, step.name)
            timed = (bool(step.edits), refresh, True, True, obs["control"] is not None)
            for sample in row["samples"]:
                for column, value, planned in zip(COLUMNS[1:], sample[1:], timed, strict=True):
                    valid = type(value) is int and value > 0 if planned else value is None
                    if not valid:
                        raise ValueError(f"{name}/{step.name} invalid {column}: {value!r}")
    rng = random.Random(SHUFFLE)
    for i in range(count):
        for trace in traces.values():
            for key, row in trace["steps"].items():
                require(row["samples"][i][0], rng.choice(("fresh", "cached")), f"{key} order {i}")


def measures(samples):
    # Rows are already paired. Keep the per-round totals paired too.
    columns = list(zip(*samples, strict=True))
    medians = [None if col[0] is None else median(col) / 1e6 for col in columns]
    fresh, cached = columns[2:4]
    diff = paired_wall([(t / 1e6,) for t in cached], [(t / 1e6,) for t in fresh])
    return medians, diff


def summarize(data):
    check(data)
    for name, trace in data["traces"].items():
        copied = trace["copy_ns"][WARMUPS:]
        print(f"\n{name}    {len(copied)} pairs/step    copy median {median(copied)/1e6:.3f} ms")
        print("step                   edit    lock   fresh  cached control   paired Δ [95% interval]   wins")
        totals = [[0] * 5 for _ in copied]
        edited = [[0] * 5 for _ in copied]
        for key, row in trace["steps"].items():
            samples = [s[1:] for s in row["samples"][WARMUPS:]]
            for total, changes, sample in zip(totals, edited, samples, strict=True):
                for j, ns in enumerate(sample):
                    total[j] += ns or 0
                    if key != "cold" and sample[1] is not None:
                        changes[j] += ns or 0
            show(key, samples)
        show("relocks after cold", edited)
        show("sum per trace", totals)
        for index, mode in [(2, "fresh"), (3, "cached")]:
            elapsed = [copy + total[0] + total[1] + total[index]
                       for copy, total in zip(copied, totals, strict=True)]
            print(f"copy + edits + locks + {mode} median {median(elapsed)/1e6:.3f} ms")


def show(key, samples):
    medians, diff = measures(samples)
    times = " ".join("      -" if t is None else f"{t:7.2f}" for t in medians)
    interval = diff["interval_95_ms"]
    bounds = "[unavailable]" if interval is None else "[%.2f, %.2f]" % tuple(interval)
    print(f"{key:20} {times} {diff['median_ms']:+8.2f} {bounds:17} {diff['wins']:3}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=Path, default=LOCAL)
    parser.add_argument("--check-inputs", action="store_true",
                        help="also require matching hashes of the local runner, project and Oil toolchain")
    args = parser.parse_args()
    report = json.loads(args.file.read_bytes())
    if args.check_inputs:
        require(report["environment"]["inputs"], inputs(), "local inputs")
    summarize(report)
