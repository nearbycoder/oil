"""Time pinned Linux Oil seeds on the original corpus and separate signed workloads."""

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from importlib import import_module
from itertools import pairwise
from pathlib import Path

from bench import selfhost
from bench.agent.regression import compare
from bench.language import run as language
from bench.language.workloads import Case
from bootstrap.tests.targets.check_elf import check_elf

integrated = import_module("bench.agent.integrated-cost.run")
original = integrated.original
BASE = "1462112ec78cf6fb10185046fe16157f439fb0ae"
SIGNED = "8d822e80b956ea03289a95ef103cd54b53533f49"
CURRENT = "15cafea740fef3fc42b397a493d69f8c0f9204c0"
PAIRS = {"default": [BASE, CURRENT], "signed": [SIGNED, CURRENT]}
EXTRAS = ("arithmetic", "guards")
# All distinct x64 seeds in the range. The last changed at 1e62d99e.
REVISIONS = (BASE, "ae9e60eeb83e491c99ada9e3b7bfbe1fd7188bc2", SIGNED,
             "7347f6fdde4f48d005ed5e07fb222b2306ba893b", CURRENT)
STEPS = {"repeat": [BASE, CURRENT], **{b[:8]: [a, b] for a, b in pairwise(REVISIONS)}}
FOCUS = ("deep_chain-forward", "deep_chain", "fanout-forward")
STEP_SCHEMA = "oil.signed-cost.steps.v1"
CORE, RUNS, WARMUPS = 6, 201, integrated.WARMUPS
RANDOM_SEEDS = {"default": 73547, "signed": 73548, "steps": 73549}
METRICS = {"default": ("build", *integrated.PHASES), "signed": ("build",), "steps": ("build",)}


def signed_cases(root):
    # Run the exact test generators in isolation. Their imports modify sys.path.
    generator = "bootstrap/tests/signed-native/verify.py"
    selfhost.archive(root, CURRENT, {generator, "bootstrap/tests/generics/verify.py"})
    code = """
import json, runpy, sys
tests = runpy.run_path(sys.argv[1])
for name in sys.argv[2:]:
    source, output, *_ = tests[name]()
    print(json.dumps([name, source, output.decode()]))
"""
    data = subprocess.check_output([sys.executable, "-IB", "-c", code, generator, *EXTRAS], cwd=root)
    return {name: Case(name, {"main.oil": source.encode()}, output.encode())
            for name, source, output in map(json.loads, data.splitlines())}


def jobs(names, targets=compare.TARGETS):
    return [f"{name}/{target}" for name in names for target in targets]


def prepare(work, steps=False):
    data = integrated.ORIGINAL.read_bytes()
    if selfhost.sha(data) != integrated.ORIGINAL_SHA:
        raise ValueError("original compiler-cost report changed")
    saved = json.loads(data, object_pairs_hook=compare.unique_keys)
    cases, metadata = original.prepare(work)
    if (any(saved[k] != v for k, v in metadata.items()) or len(jobs(cases)) != 34
            or set(jobs(cases)) != saved["outputs"].keys()):
        raise ValueError("expected the 34 original jobs and inputs")

    compilers = {}
    revisions = REVISIONS if steps else (BASE, SIGNED, CURRENT)
    for rev in revisions:
        root = work / rev
        selfhost.archive(root, rev, {"bootstrap/oil.oil", "bootstrap/SHA256SUMS", *integrated.SEEDS.values()})
        manifest = (root / "bootstrap/SHA256SUMS").read_bytes()
        entries = [line.split() for line in manifest.decode("ascii").splitlines()]
        source = (root / "bootstrap/oil.oil").read_bytes()
        info = {"source": original.identity(source), "manifest_sha256": selfhost.sha(manifest)}
        if not steps and rev in PAIRS["default"]:
            probe = integrated.instrument(source.decode())
            (root / "probe.oil").write_bytes(probe)
            info["probe_source"] = original.identity(probe)
        for target, path in integrated.SEEDS.items():
            seed = (root / path).read_bytes()
            if [h for h, p in entries if p == path.removeprefix("bootstrap/")] != [selfhost.sha(seed)]:
                raise ValueError(f"bad seed manifest for {rev}/{target}")
            info[target] = original.identity(seed)
        (root / original.SEED).chmod(0o700)
        compilers[rev] = info

    evidence = {"compilers": compilers, "original_sha256": integrated.ORIGINAL_SHA,
                "source_revision": original.BASE}
    if steps:
        selected = jobs(FOCUS, (original.HOST,))
        matrix = {f"{label}/{key}": (key, pair) for label, pair in STEPS.items() for key in selected}
        return cases, {"steps": matrix}, {
            **evidence, "schema": STEP_SCHEMA, "pairs": STEPS,
            "inputs": {k: metadata["inputs"][k] for k in FOCUS},
            "outputs": {k: saved["outputs"][k] for k in selected},
        }

    matrix = {"default": {key: (key, PAIRS["default"]) for key in jobs(cases)},
              "signed": {key: (key, PAIRS["signed"]) for key in jobs(EXTRAS)}}
    extras = signed_cases(work / CURRENT)
    language.prepare(work, extras)
    inputs = {name: {"files": list(case.files), **original.identity(case.files["main.oil"]),
                     "stdout": original.identity(case.stdout), "lines": len(case.stdout.splitlines())}
              for name, case in extras.items()}
    return {**cases, **extras}, matrix, {
        **evidence, "schema": "oil.signed-cost.v1", "pairs": PAIRS,
        "inputs": metadata["inputs"], "outputs": saved["outputs"],
        "signed_source_revision": CURRENT, "signed_inputs": inputs,
    }


def rebuild(work, compilers):
    probes = {}
    for rev, info in compilers.items():
        root = work / rev
        seed = root / original.SEED
        for target, path in integrated.SEEDS.items():
            subprocess.run([seed, "build", "bootstrap/oil.oil", "-o", "rebuilt", "--target", target],
                           cwd=root, env={}, check=True, timeout=15)
            if (root / "rebuilt").read_bytes() != (root / path).read_bytes():
                raise ValueError(f"{rev}: failed to reproduce {target} seed")
            (root / "rebuilt").unlink()
        if "probe_source" in info:
            subprocess.run([seed, "build", "probe.oil", "-o", "probe", "--target", original.HOST],
                           cwd=root, env={}, check=True, timeout=15)
            probes[rev] = original.identity((root / "probe").read_bytes())
    return probes


def rejection(work, case, target):
    """Confirm the old compiler cannot be used as a signed timing baseline."""
    directory = work / case.name
    p = subprocess.run([work / BASE / original.SEED, *case.arguments(target)], env={}, cwd=directory,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
    offset = case.files["main.oil"].index(b"i64")
    if ((p.returncode, p.stdout, p.stderr) != (2, b"", f"unknown type {offset}\n".encode())
            or (directory / "image").exists()):
        raise ValueError(f"unexpected signed preflight result: {p}")
    return p.stderr.decode().strip()


def stamp(env, label):
    env[label] = datetime.now(timezone.utc).isoformat()
    env[label + "_loadavg"] = os.getloadavg()


def collect(work, report, replay=False, steps=False):
    if time.get_clock_info("perf_counter").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise ValueError("the parent and Oil probes must share CLOCK_MONOTONIC")
    cases, suites, metadata = prepare(work, steps)
    report.update(metadata)
    probes = rebuild(work, metadata["compilers"])
    if not steps:
        report["preflight"] = {"probes": probes, "signed_outputs": {}, "rejections": {}}
    runners = {t: language.runner(t, original.HOST) for t in compare.TARGETS}
    (work / "smoke").mkdir()
    (work / "smoke/a.oil").write_bytes(b"main\n")
    images = {}

    def invoke(key, rev, probe):
        name, target = key.split("/")
        case = cases[name]
        root = work / rev
        directory = work / original.BASE / "bootstrap" if name in original.APPS else work / name
        if probe:
            times, image = integrated.profile(root / "probe", directory, case, target)
        else:
            ns, image = language.invoke(root / original.SEED, directory, case, target)
            times = {"build": ns}
        path = directory / "image"
        if key not in images:
            identity = original.identity(image)
            if name in EXTRAS:
                report["preflight"]["signed_outputs"][key] = identity
            elif identity != metadata["outputs"][key]:
                raise ValueError(f"{key}: differs from original image: {identity}")
            check_elf(image, target)
            original.smoke(work, path, case, target, runners[target], image)
            images[key] = image
        elif image != images[key]:
            raise ValueError(f"{key}/{rev}: image changed to {original.identity(image)}")
        path.unlink()
        return times

    # Smoke each distinct image once. No execution or emulation inside the rounds.
    for suite, matrix in suites.items():
        seen = set()
        for key, pair in matrix.values():
            if suite == "signed":
                name, target = key.split("/")
                report["preflight"]["rejections"][key] = rejection(work, cases[name], target)
            for rev in pair:
                if (key, rev) in seen:
                    continue
                seen.add((key, rev))
                invoke(key, rev, False)
                if suite == "default":
                    invoke(key, rev, True)
    if replay:
        return suites

    for suite, matrix in suites.items():
        order = integrated.schedule(matrix, RUNS, RANDOM_SEEDS[suite])
        results = {key: {side: {metric: {"warmups_ns": [], "samples_ns": []} for metric in METRICS[suite]}
                         for side in compare.SIDES} for key in matrix}
        report[suite] = dict(clock="perf_counter_ns", runs=RUNS, warmups=WARMUPS,
                             random_seed=RANDOM_SEEDS[suite], pair_order_first_side=order, results=results)
        # Repeat the original schedule separately for the probes.
        modes = ("build", "probe") if suite == "default" else (suite,)
        for mode in modes:
            stamp(report["environment"], mode + "_start")
            for i, row in enumerate(order):
                series = "warmups_ns" if i < WARMUPS else "samples_ns"
                for entry in row:
                    key, first = entry.rsplit("/", 1)
                    job, pair = matrix[key]
                    sides = compare.SIDES if first == "before" else reversed(compare.SIDES)
                    for side in sides:
                        try:
                            values = invoke(job, pair[compare.SIDES.index(side)], mode == "probe")
                        except Exception as exc:
                            raise ValueError(f"{mode} round {i + 1} {key}/{side}: {exc}") from exc
                        for metric, value in values.items():
                            results[key][side][metric][series].append(value)
            stamp(report["environment"], mode + "_end")


def pin():
    if platform.system() != "Linux" or language.HOST != original.HOST or CORE not in os.sched_getaffinity(0):
        raise ValueError(f"requires Linux x64 and logical CPU {CORE}")
    os.sched_setaffinity(0, {CORE})
    if os.sched_getaffinity(0) != {CORE}:
        raise ValueError("CPU pinning failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON report, never overwritten")
    parser.add_argument("--steps", action="store_true", help="repeat three x64 jobs across seed changes")
    args = parser.parse_args()
    pin()
    with tempfile.TemporaryDirectory(prefix="oil-signed-") as tmp, args.output.open("x") as out:
        work = Path(tmp)
        report = {"environment": original.environment(work, CORE), "failures": []}
        try:
            collect(work, report, steps=args.steps)
        except Exception as exc:
            report["failures"].append(str(exc))
            raise
        finally:
            json.dump(report, out, indent=1, allow_nan=False)
            out.write("\n")


if __name__ == "__main__":
    main()
