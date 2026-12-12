"""Measure the build key change with the existing project-edit fixtures and oracles."""

import argparse
import contextlib
import json
import os
import platform
import tempfile
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from bench.agent.regression import compare

edits = import_module("bench.agent.project-edits.run")
graph = edits.graph
BASE = "558679fc5c85dd555aae68dca145efaba0189108"
CPU = 14
# Each block covers every phase permutation and balances both pair orders.
SHUFFLES = (73547, 73548, 73549, 73550)
ROUNDS = edits.ROUNDS * len(SHUFFLES)
JOBS = [f"{name}/{edit}" for name in graph.NAMES
        for edit in (*edits.EDITS, "bad-constant", "bad-private", "bad-test")]


def schedule():
    for seed in SHUFFLES:
        with patch.multiple(edits, SHUFFLE=seed, JOBS=JOBS):
            rows = list(edits.schedule())
        yield from rows[edits.WARMUPS:]


def audit(keys):
    def contents(folder):
        return {p.name: p.read_bytes() for p in (folder / "oproject-v1").iterdir()}

    cases, evidence = edits.audit(keys)
    for job in JOBS:
        case = cases[job]
        if case.valid:
            continue
        base = cases[f"{case.name}/base"]
        case.install()
        for version in edits.DRIVERS:
            # A rejected edit leaves a populated cache byte-for-byte intact.
            # On an empty cache even a freshly built helper must stay private.
            graph.equal(contents(case.folder / version), contents(base.folder / version), job)
            cold = case.folder / f"{version}-cold"
            edits.invoke(version, case, "cold", cold, keys, base)
            graph.equal(contents(cold), {}, job)
        evidence[case.name][case.edit]["failure"] = dict(
            status=2, stage="check", published=False, cacheChanged=False, repeatHit=False)
    return cases, evidence


def measure(cases, keys):
    samples = {job: {v: {p: [] for p in edits.PHASES} for v in edits.DRIVERS} for job in JOBS}
    for seed in SHUFFLES:
        with patch.multiple(edits, SHUFFLE=seed, JOBS=JOBS):
            block = edits.measure(cases, keys)
        for job in JOBS:
            for version in edits.DRIVERS:
                for phase in edits.PHASES:
                    samples[job][version][phase].extend(block[job][version][phase])
        print(f"Completed block {seed}", flush=True)
    return samples


def summarize(samples):
    with patch.multiple(edits, ROUNDS=ROUNDS, JOBS=JOBS):
        summary = edits.summarize(samples)
    # Retain the order split so a second-command advantage is visible.
    orders = [{(j, p): pair[0] for j, p, pair in row} for row in schedule()]
    for job in JOBS:
        split = summary[job]["changed_by_first"] = {}
        for leader in edits.DRIVERS:
            indices = [i for i, row in enumerate(orders) if row[job, "changed"] == leader]
            graph.equal(len(indices), ROUNDS // 2, (job, leader))
            after, before = ([samples[job][v]["changed"][i] for i in indices]
                             for v in ("edited", "parent"))
            split[leader] = edits.paired(after, before)
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path)
    mode.add_argument("--verify", type=Path)
    args = cli.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        cli.error("requires Linux x64")
    if args.collect:
        os.sched_setaffinity(0, {CPU})
    saved = json.loads(args.verify.read_bytes(), object_pairs_hook=compare.unique_keys) if args.verify else None
    keys = {v: graph.Keys() for v in edits.DRIVERS}
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.object(graph, "CPU", CPU):
        with patch.multiple(edits, PARENT=BASE, CPU=CPU):
            study = edits.prepare()
        del study["shuffle"]
        study.update(shuffles=list(SHUFFLES), rounds=ROUNDS, warmupsPerBlock=study.pop("warmups"),
                     schedule_sha256=graph.sample_digest(list(schedule())))
        cases, evidence = audit(keys)
        samples = measure(cases, keys) if args.collect else saved["samples_ns"]
        host = edits.environment() if args.collect else saved["environment"]
    data = dict(schema="oil.project-edits-next.v1", study=study, environment=host, audit=evidence,
                identities={v: len(k.keys) for v, k in keys.items()}, samples_ns=samples,
                samples_sha256=graph.sample_digest(samples), summary=summarize(samples))
    if args.collect:
        with args.collect.open("x") as out:
            json.dump(data, out, indent=1, allow_nan=False)
            out.write("\n")
    else:
        graph.equal(data.keys(), saved.keys(), "fields")
        for key in data:
            graph.equal(data[key], saved[key], key)
    print(f"Verified {len(JOBS)} jobs, {ROUNDS} rounds and {data['identities']} build keys.")


if __name__ == "__main__":
    main()
