"""Paired local compiler builds or odu walks. Run with python3 -m bench.sprint01.run."""

import argparse
import json
import os
import random
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from .. import gaps, selfhost
from ..language import run as language

SEED = 73547
SIDES = ("before", "after")


def compiler_jobs(work, programs):
    runners = {t: language.runner(t, language.HOST) for t in language.MACHINES}
    inputs = {}
    for case in language.generate():
        inputs[case.name] = case
        reverse = case.with_reverse_order().forward
        inputs[reverse.name] = reverse
    language.prepare(work, inputs)
    jobs = {}
    images = {}
    for name, case in inputs.items():
        for target in runners:
            jobs[f"{name}/{target}"] = {
                "args": case.arguments(target),
                "input_sha256": language.sha(b"\n".join(case.files.values())),
                "stdout": case.stdout.decode(),
            }

    def invoke(key, side):
        name, target = key.split("/")
        directory = work / name
        elapsed, image = language.invoke(programs[side], directory, inputs[name], target)
        # Compare every output across both versions for this source order.
        if key not in images:
            language.execute(directory, runners[target], target, inputs[name], image)
            images[key] = image
            jobs[key]["output_sha256"] = language.sha(image)
        elif images[key] != image:
            raise ValueError(f"executable changed on {key}/{side}")
        (directory / "image").unlink()
        return elapsed

    return jobs, invoke


def odu_jobs(work, programs):
    tree = work / "tree"
    tree.mkdir()
    for i in range(128):
        folder = tree / f"pkg{i:03}"
        folder.mkdir()
        for j in range(128):
            ext = ("rs", "md", "oil", "tmp")[(i + j) % 4]
            (folder / f"part{j:03}.{ext}").write_bytes(b"x" * ((11 * j + i) % 128))
    subprocess.run(["sync", "-f", tree], check=True)
    env = {"LC_ALL": "C", "TZ": "UTC"}
    du = shutil.which("du")
    if not du:
        raise ValueError("GNU du required")
    jobs = {}
    filters = {"all": [], "suffix": ["--exclude=*.tmp"], "glob": ["--exclude=part???.tmp"]}
    for kind, flag in (("allocated", "-skl"), ("apparent", "-sbl")):
        for mode, options in filters.items():
            args = [flag, *options, "."]
            expected = subprocess.run(
                [du, *args], cwd=tree, env=env, check=True,
                stdin=subprocess.DEVNULL, capture_output=True,
            )
            if expected.stderr:
                raise ValueError(expected.stderr)
            jobs[f"{kind}/{mode}"] = {"args": args, "stdout": expected.stdout.decode()}

    def invoke(key, side):
        command = [programs[side], *jobs[key]["args"]]
        start = time.perf_counter_ns()
        result = subprocess.run(
            command, cwd=tree, env=env, stdin=subprocess.DEVNULL, capture_output=True, check=True
        )
        elapsed = time.perf_counter_ns() - start
        if result.stderr or result.stdout != jobs[key]["stdout"].encode():
            raise ValueError(f"{key}/{side} differs from GNU du: {result}")
        return elapsed

    return jobs, invoke


def order_effect(forward, direct):
    """How much did the per-round callers-first penalty change?"""
    penalty = {}
    for side in SIDES:
        pairs = zip(forward[side]["samples_ns"], direct[side]["samples_ns"], strict=True)
        penalty[side] = [[(f - d) / 1e6] for f, d in pairs]
    return gaps.paired_wall(penalty["after"], penalty["before"])


def measure(work, args):
    programs = {side: getattr(args, side).resolve() for side in SIDES}
    env = selfhost.host(args.core)
    env["filesystem"] = subprocess.check_output(["stat", "-f", "-c", "%T", work], text=True).strip()
    if args.study == "odu":
        env["oracle"] = subprocess.check_output(["du", "--version"], text=True).splitlines()[0]
        jobs, invoke = odu_jobs(work, programs)
    else:
        jobs, invoke = compiler_jobs(work, programs)
    rng = random.Random(SEED)
    order = []
    samples = {key: {side: [] for side in SIDES} for key in jobs}
    env["loadavg_start"] = os.getloadavg()
    for _ in range(args.warmups + args.runs):
        pairs = []
        for key in rng.sample(list(jobs), len(jobs)):
            sides = rng.sample(SIDES, 2)
            pairs.append(f"{key}/{sides[0]}")
            for side in sides:
                samples[key][side].append(invoke(key, side))
        order.append(pairs)
    env["loadavg_end"] = os.getloadavg()
    for key, row in jobs.items():
        for side in SIDES:
            values = samples[key][side]
            recorded = values[args.warmups:]
            row[side] = {
                "warmups_ns": values[:args.warmups],
                "samples_ns": recorded,
                "median_ms": statistics.median(recorded) / 1e6,
            }
        # paired_wall expects a list of measurements with wall time in column 0.
        times = {side: [[n / 1e6] for n in row[side]["samples_ns"]] for side in SIDES}
        row["paired_after_minus_before"] = gaps.paired_wall(times["after"], times["before"])
    if args.study == "compiler":
        for key, row in jobs.items():
            if "-forward/" in key:
                row["order_effect"] = order_effect(row, jobs[key.replace("-forward/", "/")])
    return {
        "study": args.study,
        "environment": env,
        "sha256": {side: language.sha(path.read_bytes()) for side, path in programs.items()},
        "clock": "perf_counter_ns",
        "random_seed": SEED,
        "warmups": args.warmups,
        "runs": args.runs,
        "pair_order_first_side": order,
        "results": jobs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", choices=("compiler", "odu"))
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--core", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--runs", type=int, default=31)
    parser.add_argument("--warmups", type=int, default=2)
    args = parser.parse_args()
    if language.HOST != "linux-x64":
        parser.error("requires a Linux x64 measurement host")
    if args.runs < 1 or args.warmups < 0 or args.core not in os.sched_getaffinity(0):
        parser.error("expected positive runs, nonnegative warmups and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory(prefix="oil-sprint01-") as tmp:
        print(json.dumps(measure(Path(tmp), args), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
