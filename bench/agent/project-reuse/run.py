"""Compare oproject test reuse on identical locked edits with a shared x64 seed."""

import argparse
import contextlib
import json
import os
import platform
import random
import re
import shlex
import shutil
import statistics
import subprocess
import tempfile
import time
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from bench import gaps, selfhost
from bench.agent.regression import compare

graph = import_module("bench.agent.project-graph.run")
projects = graph.projects
equal, sha = graph.equal, graph.sha
PIN = "d55ba3ef1203da1ec5618d94948c2592c1393833"
UPDATE = "85b4cc2ef94a5c9e1cec9f94ef824f2daff3092d"
OLD = "114b828ee65657e2b8b0e0a2a4579a3a617376e3"
DRIVERS = {"old": Path("old") / graph.DRIVER, "new": graph.DRIVER}
FILES = ("oproject", "cache.sh", "suite.oil")
JOBS = ("full", "api")
EDITS = ("outside", "private", "signature", "constant", "test", "location",
         "manifest", "bad-private", "bad-signature", "bad-constant", "bad-test")
TIMED = ("outside", "constant", "bad-signature")
ROUNDS, WARMUPS, SHUFFLE = graph.ROUNDS, graph.WARMUPS, graph.SHUFFLE


def setup():
    with patch.object(graph, "PIN", PIN):
        info = graph.prepare()
    paths = [str(graph.DRIVER.with_name(name)) for name in FILES]
    selfhost.archive(Path("update"), UPDATE, paths)
    for path in paths:
        equal((Path("update") / path).read_bytes(), Path(path).read_bytes(), path)
    shutil.copytree("bootstrap", "old/bootstrap")
    selfhost.archive(Path("old"), OLD, paths)
    DRIVERS["old"].chmod(0o700)
    equal((Path("old") / graph.SEED).read_bytes(), graph.SEED.read_bytes(), "seed")
    return dict(prepared=info, update=UPDATE, previous=OLD,
                helpers={version: {name: sha(path.with_name(name).read_bytes()) for name in FILES}
                         for version, path in DRIVERS.items()})


def fixture(name, edit):
    original = projects.project

    def edited(project, label):
        inputs, expected, stdout = original(project, label)
        if label == "outside":
            inputs["main.oil"] += b"fn spare() -> u64 { 17 }\n"
            module, = [m for m in expected["modules"] if m["path"] == "main.oil"]
            module["sha256"] = sha(inputs["main.oil"])
        return inputs, expected, stdout

    with patch.object(projects, "project", edited):
        case = graph.Case(name, edit)
    if case.valid:
        # Both tests together reach both branches of these fixtures.
        # Place the driver after all retained declarations, unlike the
        # replacement in the old whole-project test build.
        file = case.folder / "main.oil"
        source = case.inputs["main.oil"].decode()
        start = source.index("fn main")
        stop = source.index("\n}", start) + 2
        tests = source[stop:].split("fn spare(")[0]
        file.write_text(source[:start] + tests + "\n" + projects.entry(projects.TESTS))
        case.images["standalone"] = graph.compile_image(case.folder, case.paths)
        file.write_bytes(case.inputs["main.oil"])
    return case


def request(version, case, job, cache, trace=False):
    command = [DRIVERS[version], "test", graph.APP]
    if job == "api":
        command.extend(["--only", "test_api"])
    if cache:
        command.extend(["--cache-dir", cache])
    case.install()
    options = dict(stdin=subprocess.DEVNULL, capture_output=True)
    if trace:
        with tempfile.TemporaryFile() as stream:
            fd = stream.fileno()
            p = subprocess.run(["bash", "-x", *command], env=dict(graph.ENV, BASH_XTRACEFD=str(fd)),
                               pass_fds=(fd,), timeout=60, **options)
            stream.seek(0)
            calls = stream.read().decode().splitlines()
        elapsed = None
    else:
        start = time.perf_counter_ns()
        p = subprocess.run(command, env=graph.ENV, **options)
        elapsed = time.perf_counter_ns() - start
        calls = []
    expected = case.expected(job)
    status = 2 if not case.valid else 0 if expected["ok"] else 1
    report = json.loads(p.stdout, object_pairs_hook=compare.unique_keys)
    cache_info = report.pop("cache") if cache else None
    equal((p.returncode, p.stderr, report), (status, b"", expected), (version, case.edit, job))
    return elapsed, cache_info, calls


def events(lines, case):
    """Keep command categories only. Shell traces include absolute scratch paths."""
    steps, runner = [], None
    for line in lines:
        match = re.fullmatch(r"\+ runner_key=([a-f0-9]{64})", line)
        if match:
            runner = match[1]
        if not line.startswith(("+ /", "+ '/")):
            continue
        cmd, *args = shlex.split(line[2:])
        name = Path(cmd).name
        if name == "build.sh":
            steps.append("build-opack")
        elif name == "opack":
            equal(args[0], "snapshot-locked", "pack")
            steps.append("pack")
        elif name == "suite":
            steps.append("report" if args[0] in ("report", "results") else "discover")
        elif name in ("seed", graph.SEED.name):
            if args[0] == "check":
                equal(args, ["check", "--json", *case.paths], "whole project check")
                steps.append("check")
            else:
                equal(args[0], "build", "compiler action")
                if Path(args[-1]).name == "suite":
                    steps.append("build-suite")
                else:
                    equal(Path(args[-1]).name, "tests", "test runner")
                    steps.append("build-runner")
        elif name == "tests":
            steps.append("run")
    return steps, runner


def expected_steps(version, case, stage, reuse):
    build_helpers = version == "old" or stage in ("clean", "prime")
    steps = (["build-opack"] if build_helpers else []) + ["pack"]
    if build_helpers:
        steps.append("build-suite")
    steps.append("discover")
    if stage != "repeat" or not case.valid:
        steps.append("check")
    if case.valid:
        if not reuse:
            steps.append("build-runner")
        steps += ["run", "report"]
    return steps


def unchanged(case, job):
    return case.edit in ("outside", "location") or (job == "api" and case.edit == "private")


def check_cache(version, case, job, stage, cache, keys, info, traced_runner=None, timed=False):
    folder = cache / "oproject-v1"
    key = info["key"]
    snapshot = (version, "snapshot", job, sha(case.lock))
    if timed:
        equal(key, keys.keys[snapshot], "timed snapshot")
    else:
        keys.bind(snapshot, key)
    hit = stage == "repeat" and case.valid
    want = dict(key=key, hit=hit)
    standalone = case.valid and (version == "new" or job == "api")
    if case.valid:
        payload = case.checked + (b"" if standalone else case.images["full"])
        graph.check_entry(folder, key, payload)
    else:
        equal((folder / key).exists(), False, "stored failed check")
    if standalone:
        same = unchanged(case, job)
        identity = (version, "runner", case.name, job, "base" if same else case.edit)
        if not timed:
            keys.bind(identity, traced_runner)
        runner = keys.keys[identity]
        graph.check_entry(folder, runner, case.images["api" if job == "api" else "standalone"])
        if job == "api":
            want["runner"] = dict(key=runner, hit=hit or (stage == "changed" and same))
    equal(info, want, "cache metadata")


def validate(version, case, job, stage, cache, keys):
    _, info, calls = request(version, case, job, cache, trace=True)
    steps, runner = events(calls, case)
    standalone = bool(cache and case.valid and (version == "new" or job == "api"))
    equal(runner is not None, standalone, "standalone lookup")
    reuse = ((stage == "repeat" and case.valid)
             or (stage == "changed" and standalone and unchanged(case, job)))
    equal(steps, expected_steps(version, case, stage, reuse), (version, case.edit, job, stage))
    if cache:
        check_cache(version, case, job, stage, cache, keys, info, traced_runner=runner)
    return steps


def seed_cache(name, version, job):
    return Path(name) / "base" / f"{version}-{job}"


def copy_cache(name, version, job, cache):
    shutil.copytree(seed_cache(name, version, job), cache)


def audit():
    cases, evidence = {}, {}
    keys = graph.Keys()
    for name in graph.NAMES:
        cases[name], evidence[name] = {}, {}
        for edit in ("base", *EDITS):
            case = cases[name][edit] = fixture(name, edit)
            row = evidence[name][edit] = dict(lock=sha(case.lock), check=case.check, traces={})
            if case.valid:
                row.update(suite=case.suites["full"],
                           images={j: graph.describe(case.images[j]) for j in (*JOBS, "standalone")})
            if edit == "base":
                row["graph"] = case.record["graph"]
            for version in DRIVERS:
                for job in JOBS:
                    record = row["traces"][version + "/" + job] = {}
                    if edit == "base":
                        cache = seed_cache(name, version, job)
                        record["prime"] = validate(version, case, job, "prime", cache, keys)
                        continue
                    cache = case.folder / f"{version}-{job}"
                    copy_cache(name, version, job, cache)
                    base = cases[name]["base"]
                    if job == "api":
                        base.install()
                        with patch.object(graph, "DRIVER", DRIVERS[version]):
                            graph.stale_lock(case, base, cache)
                        row["stale_lock"] = case.record["stale_lock"]
                    for stage in ("clean", "changed", "repeat"):
                        directory = None if stage == "clean" else cache
                        record[stage] = validate(version, case, job, stage, directory, keys)
    return cases, evidence, keys


def design():
    return [f"{name}/{edit}/{job}" for name in graph.NAMES for edit in TIMED for job in JOBS]


def schedule():
    rng = random.Random(SHUFFLE)
    for _ in range(ROUNDS + WARMUPS):
        jobs = design()
        rng.shuffle(jobs)
        row = []
        for job in jobs:
            versions = list(DRIVERS)
            rng.shuffle(versions)
            for version in versions:
                pair = ["clean", "changed"]
                rng.shuffle(pair)
                row.append((job, version, pair))
        yield row


def measure(cases, keys):
    samples = {job: {version: {"clean": [], "changed": []} for version in DRIVERS} for job in design()}
    for i, row in enumerate(schedule()):
        for label, version, pair in row:
            name, edit, job = label.split("/")
            case = cases[name][edit]
            cache = Path("edit-cache")
            copy_cache(name, version, job, cache)
            for stage in pair:
                if os.sched_getaffinity(0) != {graph.CPU}:
                    raise ValueError("lost CPU affinity")
                elapsed, info, _ = request(version, case, job, cache if stage == "changed" else None)
                if stage == "changed":
                    check_cache(version, case, job, stage, cache, keys, info, timed=True)
                if i >= WARMUPS:
                    samples[label][version][stage].append(elapsed)
            shutil.rmtree(cache)
    return samples


def paired(a, b):
    return gaps.paired_wall([[v / 1e6] for v in a], [[v / 1e6] for v in b])


def summarize(samples):
    equal(set(samples), set(design()), "jobs")
    summary = {}
    for key in design():
        row = samples[key]
        equal(set(row), set(DRIVERS), "driver versions")
        entry = summary[key] = {}
        for version, phases in row.items():
            equal(set(phases), {"clean", "changed"}, "timing phases")
            for values in phases.values():
                compare.check_times(values, ROUNDS, key)
            entry[version] = dict(clean_ms=statistics.median(phases["clean"]) / 1e6,
                                  changed_ms=statistics.median(phases["changed"]) / 1e6,
                                  paired=paired(phases["changed"], phases["clean"]))
        entry["new_vs_old_changed"] = paired(row["new"]["changed"], row["old"]["changed"])
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path, help="new file for audited samples")
    mode.add_argument("--verify", type=Path, help="repeat untimed checks and recompute statistics")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("requires Linux x64")
    if args.collect:
        os.sched_setaffinity(0, {graph.CPU})
    saved = json.loads(args.verify.read_bytes(), object_pairs_hook=compare.unique_keys) if args.verify else None
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
        study = dict(setup(), rounds=ROUNDS, warmups=WARMUPS, shuffle=SHUFFLE)
        cases, evidence, keys = audit()
        samples = measure(cases, keys) if args.collect else saved["samples_ns"]
    data = dict(schema="oil.project-reuse.v1", study=study, identities=len(keys.keys),
                audit=evidence, samples_ns=samples, samples_sha256=graph.sample_digest(samples),
                summary=summarize(samples))
    if args.collect:
        with args.collect.open("x") as out:
            json.dump(data, out, indent=1, allow_nan=False)
            out.write("\n")
    else:
        for key, value in data.items():
            equal(saved[key], value, key)
        equal(saved.keys(), data.keys(), "report fields")
    print(f"Verified {len(keys.keys)} cache identities and {len(samples)} timing jobs.")


if __name__ == "__main__":
    main()
