"""Compare the pinned checker with 15cafea7 on the signed-cost corpus, offline."""

import argparse
import json
import os
import subprocess
import tempfile
from importlib import import_module
from pathlib import Path

from bench import selfhost
from bench.agent.regression import compare
from bench.language import run as language
from bootstrap.tests.targets.check_elf import check_elf

signed = import_module("bench.agent.signed-cost.run")
original = signed.original
SOURCE = "6d73db0e6233b3da11ece4a16357ca183b5b182c"  # Git blob, bootstrap/oil.oil
REFERENCE = Path(signed.__file__).with_name("raw.json")
REFERENCE_SHA = "1918ea857f79cdded3445ba6039d0f88edfe89ce6a651561db588d274eef4122"
CORE, RUNS, WARMUPS, SEED = 7, signed.RUNS, signed.WARMUPS, 73550


def fixtures(work):
    data = REFERENCE.read_bytes()
    if selfhost.sha(data) != REFERENCE_SHA:
        raise ValueError("changed signed-cost study")
    prior = json.loads(data, object_pairs_hook=compare.unique_keys)
    cases, _, info = signed.prepare(work)
    if any(info[key] != prior[key] for key in ("inputs", "signed_inputs", "compilers", "outputs")):
        raise ValueError("changed corpus or baseline")
    source = subprocess.check_output(
        ["git", "--no-replace-objects", "cat-file", "blob", SOURCE],
        cwd=selfhost.ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    (work / "checker.oil").write_bytes(source)
    return cases, {
        "baseline": signed.CURRENT, "candidate_blob": SOURCE, "signed_cost_sha256": REFERENCE_SHA,
        "inputs": {**info["inputs"], **info["signed_inputs"]},
        "outputs": {**info["outputs"], **prior["preflight"]["signed_outputs"]},
        "before": {k: info["compilers"][signed.CURRENT][k] for k in ("source", *compare.TARGETS)},
        "after": {"source": original.identity(source)},
    }


def preflight(work, cases, info):
    runners = {t: language.runner(t, original.HOST) for t in compare.TARGETS}
    before = work / signed.CURRENT / original.SEED
    stages = {t: work / f"oil-{t}" for t in runners}
    for target, path in stages.items():
        subprocess.run([before, "build", "checker.oil", "-o", path, "--target", target],
                       cwd=work, env={}, check=True, timeout=30)
        info["after"][target] = original.identity(path.read_bytes())
    for host, compiler in stages.items():
        for target, path in stages.items():
            subprocess.run([*runners[host], compiler, "build", "checker.oil", "-o", "rebuilt",
                            "--target", target], cwd=work, check=True, timeout=30)
            if (work / "rebuilt").read_bytes() != path.read_bytes():
                raise ValueError(f"{host} failed to reproduce {target}")
            (work / "rebuilt").unlink()

    (work / "smoke").mkdir()
    (work / "smoke/a.oil").write_bytes(b"main\n")
    compilers = {"before": before, "after": stages[original.HOST]}
    images = {}

    def invoke(job, side):
        name, target = job.split("/")
        case = cases[name]
        root = work / original.BASE / "bootstrap" if name in original.APPS else work / name
        path = root / "image"
        elapsed, image = language.invoke(compilers[side], root, case, target)
        if job not in images:
            if original.identity(image) != info["outputs"][job]:
                raise ValueError(f"{job} differs from signed-cost")
            check_elf(image, target)
            original.smoke(work, path, case, target, runners[target], image)
            images[job] = image
        elif images[job] != image:
            raise ValueError(f"{job}/{side} output changed")
        path.unlink()
        return elapsed

    for job in signed.jobs(cases):
        for side in compare.SIDES:
            invoke(job, side)
    return invoke


def collect(work):
    if language.HOST != original.HOST or CORE not in os.sched_getaffinity(0):
        raise ValueError(f"requires Linux x64 and logical CPU {CORE}")
    os.sched_setaffinity(0, {CORE})
    env = original.environment(work, CORE)
    if env["affinity"] != [CORE]:
        raise ValueError("CPU pinning failed")
    cases, info = fixtures(work)
    invoke = preflight(work, cases, info)
    results = {job: {s: {"warmups_ns": [], "samples_ns": []} for s in compare.SIDES}
               for job in signed.jobs(cases)}
    order = signed.integrated.schedule(results, RUNS, SEED)
    signed.stamp(env, "build_start")
    for i, row in enumerate(order):
        for entry in row:
            job, first = entry.rsplit("/", 1)
            sides = compare.SIDES if first == "before" else reversed(compare.SIDES)
            for side in sides:
                ns = invoke(job, side)
                results[job][side]["warmups_ns" if i < WARMUPS else "samples_ns"].append(ns)
    signed.stamp(env, "build_end")
    return dict(**info, environment=env, clock="perf_counter_ns", runs=RUNS, warmups=WARMUPS,
                random_seed=SEED, pair_order_first_side=order, results=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON report, never overwritten")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="oil-unsigned-") as tmp, args.output.open("x") as out:
        json.dump(collect(Path(tmp)), out, indent=1, allow_nan=False)
        out.write("\n")
