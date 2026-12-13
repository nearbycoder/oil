"""Audit both runs offline and regenerate the PERF-3 result tables."""

import argparse
import json
from pathlib import Path
from statistics import median

from . import run
from .run import HERE, expect, study

# Pinned independently of both records. This covers all commands, ordered sources,
# build flags, peer and image hashes, input/answer hashes and control outcomes.
PLAN = "4ed451813a263781cad2c12cb16c5638541959c3a5dad586c4765f98a313624d"
PEERS = {"S": "Scalar", "R": "Strict release", "B": "Blood", "N": "Native"}


def check_plan(plan):
    # Case insertion order feeds the seeded schedule. Preserve it in the digest.
    data = json.dumps(plan, separators=(",", ":"), allow_nan=False).encode()
    expect(run.sha(data), PLAN, "plan")
    for path, digest in plan["harness"].items():
        expect(run.sha((HERE / path).read_bytes()), digest, path)
    for task, case in plan["cases"].items():
        if case["mode"] != "unsupported":
            for result in case["expected"].values():
                expect(result, case["expected"]["O"], f"{task} parity")


def check_parity(plan, observed):
    expect(list(observed), list(plan["preflight_order"]), "baseline order")
    for side, jobs in observed.items():
        expect(list(jobs), list(plan["cases"]), "parity jobs")
        for task, got in jobs.items():
            want = plan["cases"][task]["expected"][side]
            expect(got["exit"], want["exit"], f"{task}/{side} exit")
            expect(got["stdout"], want["stdout"]["sha256"], f"{task}/{side} stdout")
            if not isinstance(got["stderr"], str) or bool(got["stderr"]) != want["diagnostic"]:
                raise ValueError(f"{task}/{side} diagnostic")


def check_rounds(plan, record, seed):
    tasks = [k for k, v in plan["cases"].items() if v["mode"] == "timed"]
    samples = {name: [] for name in tasks}
    rows = record["rounds"]
    study.check_stamp(record["end"])
    for i, (row, following, order) in enumerate(zip(
            rows, [*rows[1:], record["end"]], run.schedule(tasks, seed), strict=True)):
        study.check_stamp(row)
        total = 0
        for trial, (name, sides) in zip(row["trials"], order, strict=True):
            expect(trial[:2], [name, sides], "launch order")
            readings = dict(zip(sides, trial[2:], strict=True))
            for side, reading in readings.items():
                wall, cpu, rss, code, digest = reading
                if (any(type(x) is not int or x <= 0 for x in (wall, cpu, rss))
                        or wall % 100 or cpu % 1000):
                    raise ValueError(f"{name}/{side} invalid meter sample")
                expect(code, 0, f"{name}/{side} measured exit")
                expect(digest, plan["cases"][name]["expected"][side]["stdout"]["sha256"],
                       f"{name}/{side} measured stdout")
                total += wall
            if i >= plan["warmups"]:
                samples[name].append(readings)
        if following["unix_ns"] - row["unix_ns"] < total:
            raise ValueError("impossible collection window")
    return samples


def audit(plan, records):
    check_plan(plan)
    builds = set(plan["oil"]["images"]) | {f"{k}/{s}" for k in ("tag", "current") for s in ("first", "rebuilt")}
    samples, previous_end = [], 0
    for record, seed in zip(records, run.SEEDS, strict=True):
        expect(record["seed"], seed, "seed")
        expect(record["affinity"], [run.CORE], "affinity")
        expect(record["host"], records[0]["host"], "host")
        expect(record["host"]["filesystem"], "tmpfs", "filesystem")
        if set(record["build_ns"]) != builds or any(type(t) is not int or t <= 0
                                                     for t in record["build_ns"].values()):
            raise ValueError("invalid build timings")
        for phase in ("preflight", "postflight"):
            check_parity(plan, record[phase])
            expect(record[phase], records[0]["preflight"], phase)
        samples.append(check_rounds(plan, record, seed))
        if record["rounds"][0]["unix_ns"] <= previous_end:
            raise ValueError("overlapping runs")
        previous_end = record["end"]["unix_ns"]
    if samples[0] == samples[1]:
        raise ValueError("duplicate samples")
    return samples


def paired(trials, side):
    gaps = [row["O"][0] - row[side][0] for row in trials]
    earlier = [list(row).index("O") < list(row).index(side) for row in trials]
    split = [median(g for g, e in zip(gaps, earlier) if e == first) for first in (True, False)]
    interval = study.compare.interval(gaps)
    return dict(delta=median(gaps), interval=interval, order=split,
                wins=sum(d < 0 for d in gaps), ties=gaps.count(0), losses=sum(d > 0 for d in gaps),
                outcome=run.baseline.replay.verdict(interval))


def markdown(plan, records):
    samples = audit(plan, records)
    yield "# PERF-3 on Linux x64"
    yield ""
    yield (f"CPU {plan['core']}, {plan['rounds']} measured rounds per workload in each run. "
           "See [inputs, controls and method](README.md) and [exact commands and pins](plan.json).")
    yield ""
    yield "## Build costs"
    yield ""
    yield "One wall measurement per build in each run, excluding the preceding check. No build speed inference."
    yield ""
    yield "| Image | Bytes | Run 1 ms | Run 2 ms |"
    yield "|---|---:|---:|---:|"
    for name in records[0]["build_ns"]:
        group = name.split("/")[0]
        item = (plan["oil"]["compilers"][group]["stage1_and_rebuild"] if group in ("tag", "current")
                else plan["oil"]["images"][name])
        a, b = [record["build_ns"][name] / 1e6 for record in records]
        yield f"| {name} | {item['bytes']:,} | {a:.3f} | {b:.3f} |"
    for i, (record, jobs) in enumerate(zip(records, samples), 1):
        start, end = record["rounds"][0], record["end"]
        loads = [r["loadavg"][0] for r in [*record["rounds"], end]]
        yield ""
        yield f"## Run {i}"
        yield ""
        yield (f"{study.stamp(start)} to {study.stamp(end)} UTC including warmups. "
               f"One-minute load ranged from {min(loads):.2f} to {max(loads):.2f}.")
        yield ""
        yield ("Separate wall medians in ms. CPU time, peak RSS and whole-process wall ns per input byte "
               "are medians for optimized Oil. Directory listing uses ns per file visited. "
               "The small startup controls have no rate.")
        yield ""
        yield "| Task | Optimized | Scalar | Release | Blood | Native | CPU ms | KiB | ns/unit |"
        yield "|---|---:|---:|---:|---:|---:|---:|---:|---:|"
        for name, trials in jobs.items():
            info = plan["inputs"][plan["cases"][name]["input"]]
            wall = [median(t[s][0] for t in trials) for s in "OSRBN"]
            cpu, rss = [median(t["O"][k] for t in trials) for k in (1, 2)]
            units = info["files" if name == "extension" else "bytes"]
            rate = "—" if name.startswith("start-") else f"{wall[0] / units:.2f}"
            cells = " | ".join(f"{x / 1e6:.4f}" for x in wall)
            yield f"| {name} | {cells} | {cpu / 1e6:.4f} | {rss:g} | {rate} |"
        for side, peer in PEERS.items():
            yield ""
            yield f"### Optimized Oil against {peer}"
            yield ""
            yield ("Wall differences in ms, optimized minus peer. The split gives median differences "
                   "when optimized Oil ran earlier and later, 60 pairs each.")
            yield ""
            yield "| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |"
            yield "|---|---:|---:|---:|---|"
            for task, trials in jobs.items():
                row = paired(trials, side)
                a, b = row["order"]
                yield (f"| {task} | {row['wins']} / {row['ties']} / {row['losses']} "
                       f"| {row['delta'] / 1e6:+.4f} {study.bounds(row['interval'])} "
                       f"| {a / 1e6:+.4f} / {b / 1e6:+.4f} | {row['outcome']} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=HERE)
    args = parser.parse_args()
    plan = run.baseline.read_json(args.directory / "plan.json")
    print("\n".join(markdown(plan, study.read(args.directory))))


if __name__ == "__main__":
    main()
