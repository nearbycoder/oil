"""Compare locked x64 builds on identical edits using the project-graph oracles."""

import argparse
import contextlib
import itertools
import json
import os
import platform
import random
import shutil
import statistics
import tempfile
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from bench import gaps, selfhost
from bench.agent.regression import compare

graph = import_module("bench.agent.project-graph.run")
projects, equal, sha = graph.projects, graph.equal, graph.sha
PARENT = "8c1557bdd9204c4129cd0af3ab273b0191f54178"
DRIVERS = {label: Path(label) / graph.DRIVER for label in ("parent", "edited")}
PHASES = ("clean", "cold", "changed", "warm")
EDITS = ("constant", "private", "signature", "renamed", "bad-signature")
JOBS = [f"{name}/{edit}" for name in graph.NAMES for edit in EDITS]
CPU, WARMUPS, ROUNDS, SHUFFLE = 10, 2, 24, 73547


def prepare():
    with patch.object(graph, "PIN", PARENT):
        metadata = graph.prepare()
    hashes = {}
    for version, driver in DRIVERS.items():
        shutil.copytree("bootstrap", Path(version) / "bootstrap")
        hashes[version] = {}
        for name in ("oproject", "cache.sh"):
            path = driver.with_name(name)
            if version == "edited":
                shutil.copyfile(selfhost.ROOT / graph.DRIVER.with_name(name), path)
            hashes[version][name] = sha(path.read_bytes())
        equal(sha((Path(version) / graph.SEED).read_bytes()), metadata["seed"], "seed")
    return dict(inputs=metadata, scripts=hashes, cpu=CPU, warmups=WARMUPS, rounds=ROUNDS, shuffle=SHUFFLE)


def fixture(name, edit):
    if edit != "renamed":
        return graph.Case(name, edit)
    original = projects.project

    def renamed(project, label):
        inputs, expected, stdout = original(project, label)
        data = inputs["main.oil"].replace(b"fn test_api(", b"fn test_renamed(")
        inputs["main.oil"] = data
        main, = [m for m in expected["modules"] if m["path"] == "main.oil"]
        main["sha256"] = sha(data)
        return inputs, expected, stdout

    with patch.object(projects, "project", renamed), patch.object(projects, "TESTS", ("local", "renamed")):
        return graph.Case(name, edit)


def invoke(version, case, phase, cache, keys, base, timed=False):
    with patch.object(graph, "DRIVER", DRIVERS[version]):
        return graph.invoke(case, graph.X64, phase, cache, keys[version], base, timed)


def audit(keys):
    cases, evidence = {}, {}
    for name in graph.NAMES:
        base = graph.Case(name, "base")
        evidence[name] = {}
        for edit in ("base", *EDITS, "bad-constant", "bad-private", "bad-test"):
            case = base if edit == "base" else fixture(name, edit)
            cases[f"{name}/{edit}"] = case
            record = evidence[name][edit] = dict(lock=sha(case.lock), check=case.check)
            if case.valid:
                record.update(image=graph.describe(case.images[graph.X64]), stdout=case.stdout)
            for version, driver in DRIVERS.items():
                case.install()
                # Save isolated starting states for both the first changed
                # request and its repeat. Rejections must miss again.
                cache = case.folder / version
                if case != base:
                    shutil.copytree(base.folder / version, cache)
                    (graph.APP / "Oil.lock").write_bytes(base.lock)
                    changed, = [p for p in case.inputs if case.inputs[p] != base.inputs[p]]
                    raw = graph.execute([driver, "build", graph.APP, "-o", graph.IMAGE, "--cache-dir", cache], 2)
                    equal(json.loads(raw), dict(schema="oil.project.v1", command="build", locked=True,
                          target=graph.X64, ok=False, stage="pack", message=f"opack: Oil.lock mismatch: {changed}"),
                          "stale lock")
                    equal(os.path.lexists(graph.IMAGE), False, "published with stale lock")
                    case.install()
                invoke(version, case, "clean", None, keys, base)
                invoke(version, case, "cold" if case == base else "changed", cache, keys, base)
                invoke(version, case, "warm", cache, keys, base)
                if edit == "renamed":
                    before = base.folder / f"{version}.json"
                    before.write_bytes(graph.execute([driver, "test", base.folder]))
                    rejected = json.loads(graph.execute([driver, "test", graph.APP, "--baseline", before,
                                                         "--cache-dir", case.folder / f"{version}-tests"], 1))
                    equal(rejected["stage"], "baseline", "test rename")
                    equal("suite" in rejected, False, "ran after baseline failure")
                    equal(rejected["baseline"], dict(ok=False, required=2, discovered=2,
                          missing=[dict(name="test_api", file="main.oil")],
                          added=[dict(name="test_renamed", file="main.oil")]), "baseline identities")
                    record["baseline"] = rejected["baseline"]
        equal(evidence[name]["constant"]["check"], evidence[name]["base"]["check"], "same check")
        if evidence[name]["constant"]["image"] == evidence[name]["base"]["image"]:
            raise ValueError("expected changed image")
        equal(evidence[name]["signature"]["image"], evidence[name]["base"]["image"], "same image")
    return cases, evidence


def schedule():
    # Every job sees all 24 permutations of the four phases. For each
    # phase at each position, each version goes first three times.
    rng = random.Random(SHUFFLE)
    orders, first = {}, {}
    for job in JOBS:
        orders[job] = list(itertools.permutations(PHASES))
        rng.shuffle(orders[job])
        for phase in PHASES:
            for position in range(len(PHASES)):
                first[job, phase, position] = rng.sample(list(DRIVERS) * 3, 6)
    for i in range(-WARMUPS, ROUNDS):
        row = []
        for job in rng.sample(JOBS, len(JOBS)):
            phases = orders[job][i] if i >= 0 else rng.sample(PHASES, len(PHASES))
            for position, phase in enumerate(phases):
                leader = first[job, phase, position].pop() if i >= 0 else rng.choice(list(DRIVERS))
                row.append((job, phase, sorted(DRIVERS, key=lambda v: v != leader)))
        yield row


def measure(cases, keys):
    samples = {job: {v: {phase: [] for phase in PHASES} for v in DRIVERS} for job in JOBS}
    for i, row in enumerate(schedule()):
        for job, phase, versions in row:
            case = cases[job]
            base = cases[f"{case.name}/base"]
            for version in versions:
                case.install()
                with tempfile.TemporaryDirectory() as tmp:
                    cache = None if phase == "clean" else Path(tmp)
                    if phase in ("changed", "warm"):
                        source = base if phase == "changed" else case
                        shutil.copytree(source.folder / version, cache, dirs_exist_ok=True)
                    elapsed = invoke(version, case, phase, cache, keys, base, timed=True)
                if i >= WARMUPS:
                    samples[job][version][phase].append(elapsed)
    return samples


def paired(a, b):
    result = gaps.paired_wall([[v] for v in a], [[v] for v in b])
    result["median_ms"] /= 1e6
    result["interval_95_ms"] = [v / 1e6 for v in result["interval_95_ms"]]
    return result


def summarize(samples):
    equal(set(samples), set(JOBS), "jobs")
    summary = {}
    for job in JOBS:
        row = samples[job]
        equal(set(row), set(DRIVERS), "versions")
        result = summary[job] = {}
        for version, phases in row.items():
            equal(set(phases), set(PHASES), "phases")
            for values in phases.values():
                compare.check_times(values, ROUNDS, job)
            result[version] = dict(median_ms={p: statistics.median(a) / 1e6 for p, a in phases.items()},
                                   changed_vs_clean=paired(phases["changed"], phases["clean"]))
        result["edited_vs_parent"] = {p: paired(row["edited"][p], row["parent"][p]) for p in PHASES}
    return summary


def environment():
    cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    return dict(cpu=cpu, platform=platform.platform(), python=platform.python_version(),
                filesystem=graph.execute(["stat", "-f", "-c", "%T", "."]).decode().strip(),
                bash=graph.execute(["bash", "--version"]).decode().splitlines()[0])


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
    keys = {v: graph.Keys() for v in DRIVERS}
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.object(graph, "CPU", CPU):
        study = prepare()
        cases, evidence = audit(keys)
        samples = measure(cases, keys) if args.collect else saved["samples_ns"]
        host = environment() if args.collect else saved["environment"]
    data = dict(schema="oil.project-edits.v1", study=study, environment=host, audit=evidence,
                identities={v: len(k.keys) for v, k in keys.items()}, samples_ns=samples,
                samples_sha256=graph.sample_digest(samples), summary=summarize(samples))
    if args.collect:
        with args.collect.open("x") as out:
            json.dump(data, out, indent=1, allow_nan=False)
            out.write("\n")
    else:
        equal(data.keys(), saved.keys(), "fields")
        for key in data:
            equal(data[key], saved[key], key)
    print(f"Verified {len(JOBS)} jobs, {ROUNDS} rounds and {data['identities']} build keys.")


if __name__ == "__main__":
    main()
