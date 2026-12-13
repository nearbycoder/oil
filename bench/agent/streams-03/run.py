"""Rebuild and exercise the PERF-3 workloads on Linux x64, offline."""

import argparse
from importlib import import_module
from itertools import permutations
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from . import cases

baseline = import_module("bench.agent.perf-baseline.verify")
lab, study = baseline.lab, baseline.study
expect, identity, sha = lab.expect, cases.identity, baseline.sha
HERE = Path(__file__).resolve().parent
CORE = 14
SEEDS = (73547, 868660)
ORDERS = tuple(map("".join, permutations(cases.SIDES)))
STRICT = ["--must-use", "--strict-borrows"]
SCALAR = {
    "ojq": ("let enabled = (cell(8) & 4608) == 0;", "let enabled = false;"),
    "oawk": ("if cell(330) == 0 && cell(374) == 0 && column > 0 && column <= 1048577",
             "if false && cell(330) == 0 && cell(374) == 0 && column > 0 && column <= 1048577"),
    "ogrep": ("if cell(16) <= 32 && cell(26) == 0 {", "if false && cell(16) <= 32 && cell(26) == 0 {"),
    "ofd": ("if plain && !metadata && selected_type(8) {", "if false && plain && !metadata && selected_type(8) {"),
}


def schedule(tasks, seed):
    rng = random.Random(seed)
    first = {name: rng.choice(ORDERS) for name in tasks}
    for step in (1, -1):
        yield [[name, first[name][::step]] for name in rng.sample(tasks, len(tasks))]
    orders = {name: rng.sample(ORDERS, len(ORDERS)) for name in tasks}
    for i in range(len(ORDERS)):
        yield [[name, orders[name][i]] for name in rng.sample(tasks, len(tasks))]


def compile_image(compiler, boot, args, output, costs):
    report = json.loads(subprocess.check_output([compiler, "check", "--json", "--all", *args],
                                                cwd=boot, env={}, timeout=60))
    if not report["ok"] or report["diagnostics"]:
        raise ValueError(f"{output} check failed: {report}")
    start = perf_counter_ns()
    subprocess.check_output([compiler, "build", *args, "-o", output], cwd=boot, env={}, timeout=60)
    costs[output.parent.name + "/" + output.name] = perf_counter_ns() - start
    data = output.read_bytes()
    lab.check_elf(data, "linux-x64")
    expect(len(data), report["imageBytes"], str(output))
    return identity(data)


def build(work, directory, plan, costs):
    builds, images = {}, {}
    sources = {tool: plan["sources"][tool] for tool in cases.TOOLS}
    paths = {p for entries in sources.values() for p, _ in entries}
    for group, revision in (("tag", baseline.TAGGED), ("current", cases.REVISION)):
        root = work / group
        lab.selfhost.archive(root, revision, ["bootstrap/" + p for p in paths | {lab.SEED, "oil.oil", "SHA256SUMS"}])
        boot = root / "bootstrap"
        manifest = (boot / "SHA256SUMS").read_bytes()
        seed = boot / lab.SEED
        expect(sha(manifest), plan["build"]["manifest_sha256"], "manifest")
        expect(identity(seed.read_bytes()), plan["build"]["seed"], "release seed")
        expect([h for h, p in map(str.split, manifest.decode().splitlines()) if p == lab.SEED],
               [plan["build"]["seed"]["sha256"]], "manifest entry")
        seed.chmod(0o700)
        for entries in sources.values():
            for path, digest in entries:
                expect(sha((boot / path).read_bytes()), digest, path)
        first, rebuilt = root / "first", root / "rebuilt"
        stage = compile_image(seed, boot, ["oil.oil"], first, costs)
        expect(compile_image(first, boot, ["oil.oil"], rebuilt, costs), stage, "self-rebuild")
        builds[group] = dict(revision=revision, target="linux-x64", seed=plan["build"]["seed"],
                             manifest_sha256=sha(manifest), stage1_and_rebuild=stage,
                             **{"oil.oil": identity((boot / "oil.oil").read_bytes())})
        if group == "tag":
            expect(builds[group], dict(plan["build"], revision=revision), "release compiler")
        else:
            scalar = work / "fallback"
            shutil.copytree(boot, scalar)
            changes = {}
            for tool, (old, new) in SCALAR.items():
                path = f"tools/{tool}/main.oil"
                text = (scalar / path).read_text()
                expect(text.count(old), 1, path)
                (scalar / path).write_text(text.replace(old, new))
                changes[path] = sha((scalar / path).read_bytes())
            builds[group]["scalar_sources"] = changes

        variants = [("release", boot)] if group == "tag" else [("scalar", scalar), ("optimized", boot)]
        for variant, folder in variants:
            out = directory / variant
            out.mkdir()
            for tool, entries in sources.items():
                args = [*STRICT, *(p for p, _ in entries)]
                image = compile_image(rebuilt, folder, args, out / tool, costs)
                if variant == "scalar":
                    if image == plan["images"][tool]:
                        raise ValueError(f"{tool} scalar build unchanged")
                else:
                    expect(image, plan["images"][tool], f"{variant}/{tool}")
                images[variant + "/" + tool] = image
    return dict(compilers=builds, sources=sources, images=images, flags=STRICT)


def peers(directory, blood, plan):
    versions, images = {}, {}
    for blood_name, native_name in cases.TOOLS.values():
        for name in (blood_name, native_name):
            path = blood / name if name == blood_name else shutil.which(name)
            if not path:
                raise ValueError(f"missing {name}")
            target = directory / name
            shutil.copyfile(path, target)
            images[name] = identity(target.read_bytes())
            expect(images[name], plan["images"][name], name)
            target.chmod(0o700)
            version = subprocess.check_output([target, "--version"], env={"LC_ALL": "C"},
                                              timeout=10, text=True).splitlines()[0]
            expected = plan["versions"][name]
            expect(version, f"{name} {expected}" if name == blood_name else expected, name)
            versions[name] = version
    return dict(versions=versions, images=images)


def collect(blood, seed=None):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("requires Linux x64")
    os.sched_setaffinity(0, {CORE})
    baseline.check_tag()
    _, _, release = baseline.audit()
    with TemporaryDirectory(prefix="oil-streams-03-") as tmp:
        work = Path(tmp)
        directory = work / "lab"
        directory.mkdir()
        costs = {}
        oil = build(work, directory, release, costs)
        tools = peers(directory, blood, release)
        meter = directory / "meter"
        subprocess.run(["clang", "-O2", lab.suite.HERE / "meter.c", "-o", meter], check=True,
                       env={**os.environ, "TMPDIR": tmp})
        expect(sha(meter.read_bytes()), release["meter_sha256"], "meter")
        inputs, jobs = cases.fixtures(directory)
        shutil.copyfile(HERE / "inside.py", directory / "inside.py")
        with patch.object(lab, "CORE", CORE):
            host = lab.host(work)
        expect(host["filesystem"], "tmpfs", "scratch filesystem")
        expect(host["clang"], release["versions"]["clang"], "Clang version")
        harness = {p: sha((HERE / p).read_bytes()) for p in ("run.py", "inside.py", "cases.py")}
        plan = dict(schema="oil.streams-03.v1", oil=oil, peers=tools, inputs=inputs, cases=jobs,
                    core=CORE, rounds=len(ORDERS), warmups=2, harness=harness, sink="memfd",
                    environment=lab.walk.ENV, preflight_order="RSBNO",
                    meter_sha256=release["meter_sha256"], columns=["wall_ns", "cpu_ns", "peak_rss_KiB",
                                                                 "exit", "stdout_sha256"])
        tasks = [k for k, v in jobs.items() if v["mode"] == "timed"]
        orders = [] if seed is None else list(schedule(tasks, seed))
        result = subprocess.check_output([*lab.walk.jail(directory, meter), "/usr/bin/python3",
                                          "-B", "/lab/inside.py"], input=json.dumps([CORE, jobs, orders]).encode(),
                                         timeout=600)
        for name, expected in inputs.items():
            path = directory / name
            actual = cases.tree_oracles(path)[0] if path.is_dir() else identity(path.read_bytes())
            expect(actual, expected, name + " after run")
        return plan, dict(seed=seed, host=host, build_ns=costs, **json.loads(result))


def save(path, data, indent=None):
    with path.open("x") as stream:
        json.dump(data, stream, indent=indent, separators=None if indent else (",", ":"), allow_nan=False)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blood", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path, metavar="NEW_DIRECTORY")
    mode.add_argument("--replay", type=Path, metavar="DIRECTORY")
    args = parser.parse_args()
    if args.collect:
        args.collect.mkdir()
        for i, seed in enumerate(SEEDS, 1):
            plan, record = collect(args.blood, seed)
            if i == 1:
                save(args.collect / "plan.json", plan, 2)
            else:
                expect(plan, baseline.read_json(args.collect / "plan.json"), "shared plan")
            save(args.collect / f"run-{i}.json", record)
    else:
        plan, record = collect(args.blood)
        expect(plan, baseline.read_json(args.replay / "plan.json"), "replay plan")
        expect(record["rounds"], [], "untimed replay")
        for run in study.read(args.replay):
            for key in ("affinity", "preflight", "postflight"):
                expect(record[key], run[key], "replay " + key)
        print("Rebuilt and checked all commands and controls without timing.")


if __name__ == "__main__":
    main()
