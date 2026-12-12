"""Audit both records without running the commands. Optionally replay exact outputs."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median

from bench import gaps
from bench.agent.regression import compare
from . import collect
from .collect import expect


def read(directory):
    return [json.loads((directory / f"run-{i}.json").read_bytes(), object_pairs_hook=compare.unique_keys)
            for i in (1, 2)]


def check_stamp(row):
    load = row["loadavg"]
    if (type(row["unix_ns"]) is not int or row["unix_ns"] <= 0 or
            not isinstance(load, list) or len(load) != 3 or
            any(not gaps.finite_number(x) or x < 0 for x in load)):
        raise ValueError("invalid time or load reading")


def check_rounds(record, seed):
    rows = record["rounds"]
    check_stamp(record["end"])
    samples = {task: [] for task in collect.CASES}
    for i, (row, following, order) in enumerate(zip(
            rows, [*rows[1:], record["end"]], collect.schedule(seed), strict=True)):
        check_stamp(row)
        total = 0
        for trial, (task, sides) in zip(row["trials"], order, strict=True):
            expect(trial[:2], [task, sides], "launch order")
            values = dict(zip(sides, trial[2:], strict=True))
            for side, reading in values.items():
                wall, cpu, rss = reading
                if (any(type(x) is not int or x <= 0 for x in reading)
                        or wall % 100 or cpu % 1000):
                    raise ValueError(f"{task}/{side}: invalid meter data")
                total += wall
            if i >= collect.WARMUPS:
                samples[task].append(values)
        if following["unix_ns"] - row["unix_ns"] < total:
            raise ValueError("impossible collection window")
    return samples


def verify(records):
    plan = collect.protocol()
    archive = read(collect.HERE.parent / "commands-current")[0]
    host = {k: archive["collection"][k] for k in
            ("bwrap", "python", "filesystem", "governor", "logical_cpus", "siblings")}
    host.update({k: archive["environment"][k] for k in ("cpu", "platform")})
    host["clang"] = plan["versions"]["clang"]
    outputs = {name: {side: case["stdout"]["sha256"] for side in "OBN"}
               for name, case in plan["cases"].items()}
    previous_end = 0
    results = []
    for record, seed in zip(records, collect.SEEDS, strict=True):
        for key, expected in (("plan", plan), ("host", host), ("affinity", [collect.CORE]),
                              ("seed", seed), ("preflight", outputs), ("postflight", outputs)):
            expect(record[key], expected, key)
        samples = check_rounds(record, seed)
        if record["rounds"][0]["unix_ns"] <= previous_end:
            raise ValueError("overlapping runs")
        previous_end = record["end"]["unix_ns"]
        results.append(samples)
    if results[0] == results[1]:
        raise ValueError("duplicate measurements")
    return results


def paired(trials, side):
    oil, peer, gaps_ns, earlier = [], [], [], []
    for trial in trials:
        order = list(trial)
        oil.append(trial["O"][0])
        peer.append(trial[side][0])
        gaps_ns.append(oil[-1] - peer[-1])
        earlier.append(order.index("O") < order.index(side))

    # Equal weight for each relative order within a complete six-order block.
    def split(start, stop):
        return [median(gaps_ns[i] for i in range(start, stop) if earlier[i] == first)
                for first in (True, False)]

    blocks = []
    for start in range(0, len(trials), 6):
        orders = sorted("".join(trial) for trial in trials[start:start + 6])
        expect(orders, sorted(collect.ORDERS), "balanced block")
        blocks.append(sum(split(start, start + 6)) / 2)
    return dict(oil=median(oil), peer=median(peer), gap=median(gaps_ns),
                interval=compare.interval(gaps_ns), order=split(0, len(trials)),
                blocks=compare.interval(blocks), wins=sum(x < 0 for x in gaps_ns),
                ties=gaps_ns.count(0), losses=sum(x > 0 for x in gaps_ns))


def stamp(row):
    return datetime.fromtimestamp(row["unix_ns"] / 1e9, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def bounds(values):
    return f"[{values[0] / 1e6:+.4f}, {values[1] / 1e6:+.4f}]"


def markdown(records):
    samples = verify(records)
    yield "# Wall times on Linux x64"
    yield ""
    yield ("All times are in milliseconds. Negative paired differences favor Oil. Each "
           "comparison has 36 rounds, 18 in each relative order. The last column shows "
           "the range of six order-balanced block estimates. See [methods and limits](README.md).")
    for i, (record, tasks) in enumerate(zip(records, samples, strict=True), 1):
        start, end = record["rounds"][0], record["end"]
        load = [row["loadavg"][0] for row in [*record["rounds"], end]]
        yield ""
        yield f"## Run {i}"
        yield ""
        yield (f"{stamp(start)} to {stamp(end)} UTC, including warmups. One-minute system "
               f"load ranged from {min(load):.2f} to {max(load):.2f}.")
        for side, label in (("B", "Blood"), ("N", "Native")):
            yield ""
            yield f"### {label}"
            yield ""
            yield ("| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | "
                   "Paired median [95% interval] | Oil earlier / later | Block range |")
            yield "|---|---|---:|---:|---:|---:|---:|---:|"
            for task, trials in tasks.items():
                name = Path(record["plan"]["cases"][task]["commands"][side][0]).name
                result = paired(trials, side)
                before, after = result["order"]
                yield (f'| {task} | {name} | {result["oil"] / 1e6:.4f} | {result["peer"] / 1e6:.4f} '
                       f'| {result["wins"]} / {result["ties"]} / {result["losses"]} '
                       f'| {result["gap"] / 1e6:+.4f} {bounds(result["interval"])} '
                       f'| {before / 1e6:+.4f} / {after / 1e6:+.4f} | {bounds(result["blocks"])} |')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=collect.HERE)
    parser.add_argument("--replay", type=Path, metavar="BLOOD_DIR",
                        help="also rebuild and execute all commands without timing")
    args = parser.parse_args()
    records = read(args.directory)
    table = "\n".join(markdown(records))
    if args.replay:
        replay = collect.collect(args.replay)
        for key in ("plan", "affinity", "preflight", "postflight"):
            expect(replay[key], records[0][key], f"replay {key}")
    print(table)


if __name__ == "__main__":
    main()
