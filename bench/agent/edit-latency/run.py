"""Measure or replay BUILD-4 on native Linux x64. Run as a module from the checkout root."""

import argparse
import itertools
import json
import os
from pathlib import Path
import platform
import statistics
import tempfile

from bench.agent.regression import compare
from bench.selfhost import host, sha
from . import builds
from .builds import EDITS, JOBS, PHASES, STALE, equal, execute, fixtures, oracle

HERE = Path(__file__).resolve().parent
CPU, ROUNDS, WARMUPS = 20, 36, 2
GROUPS = {
    "valid": ("body", "signature", "constant", "effect", "dependency", "rename", "delete",
              "layout", "location", "test-rename", "test-move"),
    "transitive": ("body", "signature", "constant", "effect", "dependency", "rename",
                   "delete", "layout"),
    "rejected": tuple(oracle.REJECTIONS),
    "failed-test": ("bad-test",),
    "rollback": ("rollback",),
    "stale": STALE,
}


def digest(obj):
    return sha(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def shuffled(items, *key):
    # Stable across Python versions. Never depend on hash-randomized set order.
    return sorted(items, key=lambda item: digest(["BUILD-4", *key, item]))


def schedule():
    # Each 12-round block balances order within the pair and all permutations
    # of three units: adjacent clean/first, cold and repeat.
    orders = [sum(parts, ()) for pair in (("clean", "first"), ("first", "clean"))
              for parts in itertools.permutations((pair, ("cold",), ("repeat",)))]
    for block in range(ROUNDS // len(orders)):
        plans = {job: shuffled(orders, block, job) for job in JOBS}
        for i in range(-WARMUPS if block == 0 else 0, len(orders)):
            yield [(job, plans[job][i]) for job in shuffled(JOBS, block, i)]


def pairing(first, control):
    gaps = [f - c for f, c in zip(first, control, strict=True)]
    ratios = [c / f for f, c in zip(first, control, strict=True)]
    low, high = compare.interval(gaps)
    return dict(pairs=len(gaps), wins=sum(d < 0 for d in gaps), ties=gaps.count(0),
                medianNs=statistics.median(gaps), interval95Ns=[low, high],
                speedup=statistics.median(ratios), interval95Speedup=compare.interval(ratios),
                outcome="regression" if low > 0 else "faster" if high < 0 else "inconclusive")


def summary(row):
    return dict(medianNs={p: statistics.median(values) for p, values in row.items()},
                firstVsClean=pairing(row["first"], row["clean"]),
                firstVsCold=pairing(row["first"], row["cold"]),
                repeatVsClean=pairing(row["repeat"], row["clean"]))


def summarize_builds(samples):
    equal(set(samples), set(JOBS), "build job inventory")
    for job, row in samples.items():
        equal(set(row), set(PHASES), job)
        for values in row.values():
            compare.check_times(values, WARMUPS + ROUNDS, job)
    out = {}
    for name in fixtures.PROJECTS:
        def pool(edits):
            return summary({p: [v for edit in edits for v in samples[f"{name}/{edit}"][p][WARMUPS:]]
                            for p in PHASES})
        groups = {key: pool(edits) for key, edits in GROUPS.items()}
        valid = groups["valid"]["firstVsClean"]
        out[name] = dict(edits={edit: pool([edit]) for edit in EDITS}, groups=groups,
                         targetMet=valid["speedup"] >= 2 and valid["interval95Ns"][1] < 0)
    return out


def load_point():
    return dict(affinity=sorted(os.sched_getaffinity(0)), load1=os.getloadavg()[0])


def measure_builds(trials, environment):
    samples = {job: {p: [] for p in PHASES} for job in JOBS}
    for i, row in enumerate(schedule(), -WARMUPS):
        if i % 12 == 0:
            environment["load"].append(load_point())
            print(f"Measuring build rounds {i+1}–{i+12}", flush=True)
        for job, order in row:
            for phase in order:
                samples[job][phase].append(trials[job].request(phase))
    return samples


def machine(root):
    return dict(**host(CPU), filesystem=execute(["stat", "-f", "-c", "%T", root], root).decode().strip(),
                launcherPython=execute(["python3", "--version"], root).decode().strip(),
                load=[load_point()])


def report(kind, toolchain, audit, env, samples, design, summary):
    equal(env["core"], CPU, "CPU")
    equal(len(env["load"]), 5 if kind == "builds" else 2, "load samples")
    for point in env["load"]:
        equal(point["affinity"], [CPU], "affinity")
    return dict(schema=f"oil.edit-latency.{kind}.v1", clock="perf_counter_ns", design=design,
                toolchain=toolchain, audit=audit, environment=env, samplesNs=samples,
                recordingSha256=digest([env, samples]), summary=summary)


def run(kind, saved=None):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        toolchain = builds.prepare(root)
        if saved is not None:
            env, samples = saved["environment"], saved["samplesNs"]
        else:
            env = machine(root)
        if kind == "builds":
            trials, audit = builds.audit(root)
            if saved is None:
                samples = measure_builds(trials, env)
            summary = summarize_builds(samples)
            design = dict(rounds=ROUNDS, warmups=WARMUPS, groups={k: list(v) for k, v in GROUPS.items()},
                          scheduleSha256=digest(list(schedule())))
        else:
            from . import editor
            toolchain["editor"] = editor.prepare(root)
            audit, measured = editor.exercise(root, saved is None)
            if saved is None:
                samples = measured
            summary = editor.summarize(samples)
            design = editor.design()
        if saved is None:
            env["load"].append(load_point())
        data = report(kind, toolchain, audit, env, samples, design, summary)
        if saved is not None:
            verify_recording(data, saved)
        return data


def verify_recording(data, saved):
    equal(set(data), set(saved), "report fields")
    for key, value in data.items():
        equal(digest(value), digest(saved[key]), key)


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=compare.unique_keys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["builds", "editor"])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--collect", type=Path, metavar="NEW_JSON")
    group.add_argument("--verify", type=Path, metavar="SAVED_JSON")
    args = parser.parse_args()
    equal((platform.system(), platform.machine()), ("Linux", "x86_64"), "host")
    if args.collect:
        if os.path.lexists(args.collect):
            parser.error("choose a new output file")
        os.sched_setaffinity(0, {CPU})
        data = run(args.kind)
        with args.collect.open("x") as out:
            json.dump(data, out, indent=1, allow_nan=False)
            out.write("\n")
    else:
        data = run(args.kind, read(args.verify))
    print(f"Verified {args.kind} on {len(data['summary'])} graphs, {data['design']['rounds']} rounds.")


if __name__ == "__main__":
    main()
