"""Compare the two Linux x64 map writers on the original five compiler probes."""

import argparse
import json
import os
import platform
import random
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from bench.agent.regression import compare
from . import check, run


SAVED = Path(__file__).with_name("batch.json")
REVISIONS = {
    "before": "0f1aafc06eec89a3790acc3c2d45fcbd580544be",
    "after": "2c5b6ac4e50ed1cd76e813bc1e1a4658f5ed70d0",
}
JOBS = [f"{mode}/{name}" for mode in ("plain", "mapped") for name in run.PROBES]


def prepare(work):
    cases, metadata = run.prepare(work)
    original = json.loads(check.SAVED.read_bytes(), object_pairs_hook=compare.unique_keys)
    if any(original[k] != value for k, value in metadata.items()):
        raise ValueError("compiler-cost fixtures changed")
    expected = {"source_revision": run.BASE, "compilers": {},
                "inputs": {name: metadata["inputs"][name] for name in run.PROBES}}
    for field in ("outputs", "maps"):
        expected[field] = {name: original[field][f"{name}/{run.HOST}"] for name in run.PROBES}
    for side, pin in REVISIONS.items():
        root = work / pin
        run.selfhost.archive(root, pin, {"bootstrap/SHA256SUMS", "bootstrap/oil.oil", run.SEED})
        seed = root / run.SEED
        info = run.identity(seed.read_bytes())
        manifest = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
        if manifest.count(f"{info['sha256']}  {run.SEED.removeprefix('bootstrap/')}") != 1:
            raise ValueError(f"compiler digest mismatch for {pin}")
        seed.chmod(0o700)
        expected["compilers"][side] = {"revision": pin, **info}
    return cases, expected


def count_writes(command, directory):
    # As in writes.py, wait for exit but keep /proc/PID/io until after reading.
    with subprocess.Popen(command, cwd=directory, env={}, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        lines = Path(f"/proc/{child.pid}/io").read_text().splitlines()
        if child.wait() != 0:
            raise ValueError(f"counter build failed for {command}")
    counters = dict(line.split(": ") for line in lines)
    return {k: int(counters[k]) for k in ("syscw", "wchar")}


def expected_writes(info, key, side):
    mode, name = key.split("/")
    size = info["outputs"][name]["bytes"]
    if mode == "plain":
        return {"syscw": 1, "wchar": size}
    files = len(info["inputs"][name]["files"])
    table = info["maps"][name]
    rows = 4 * table["functions"] if side == "before" else 1
    return {"syscw": 11 + 3 * files + rows, "wchar": size + table["bytes"]}


def collect(work, report, replay=False):
    cases, expected = prepare(work)
    report.update(expected, writes={})
    (work / "smoke").mkdir()
    images, maps = {}, {}

    def build(key, side, count=False):
        mode, name = key.split("/")
        case = cases[name]
        if mode == "mapped":
            case = run.Mapped(name, case.files, case.stdout)
        seed = work / REVISIONS[side] / run.SEED
        directory = work / run.BASE / "bootstrap" if name in run.APPS else work / name
        exe, path = directory / "image", directory / "image.map"
        if count:
            counters = count_writes([seed, *case.arguments(run.HOST)], directory)
            report["writes"].setdefault(key, {})[side] = counters
            if counters != expected_writes(expected, key, side):
                raise ValueError(f"{key}/{side}: unexpected write counts {counters}")
            image = exe.read_bytes()
            elapsed = None
        else:
            elapsed, image = run.language.invoke(seed, directory, case, run.HOST)
        if name not in images:
            if run.identity(image) != expected["outputs"][name]:
                raise ValueError(f"{key}: image differs from original study")
            run.smoke(work, exe, case, run.HOST, [], image)
            images[name] = image
        if image != images[name]:
            raise ValueError(f"{key}/{side}: image bytes changed")
        exe.unlink()
        if mode == "mapped":
            data = path.read_bytes()
            if name not in maps:
                if run.map_info(data, image) != expected["maps"][name]:
                    raise ValueError(f"{key}: map differs from original study")
                maps[name] = data
            if data != maps[name]:
                raise ValueError(f"{key}/{side}: map bytes changed")
            path.unlink()
        elif path.exists():
            raise ValueError(f"{key}/{side}: unexpected map")
        return elapsed

    for side, pin in REVISIONS.items():
        root = work / pin / "bootstrap"
        seed = work / pin / run.SEED
        subprocess.run([seed, "build", "oil.oil", "-o", "rebuilt"], cwd=root, env={}, check=True)
        if (root / "rebuilt").read_bytes() != seed.read_bytes():
            raise ValueError(f"{side}: seed did not reproduce itself")
    # All counter reads, smoke tests and full hash checks precede timing.
    for key in JOBS:
        for side in compare.SIDES:
            build(key, side, count=True)
    if replay:
        return

    report.update(clock="perf_counter_ns", runs=run.RUNS, warmups=run.WARMUPS,
                  random_seed=run.RANDOM_SEED, pair_order_first_side=[], results={})
    rng = random.Random(run.RANDOM_SEED)
    for key in JOBS:
        report["results"][key] = {s: {"warmups_ns": [], "samples_ns": []} for s in compare.SIDES}
    report["environment"]["loadavg_start"] = os.getloadavg()
    for i in range(run.WARMUPS + run.RUNS):
        order = []
        report["pair_order_first_side"].append(order)
        series = "warmups_ns" if i < run.WARMUPS else "samples_ns"
        for key in rng.sample(JOBS, len(JOBS)):
            sides = rng.sample(compare.SIDES, 2)
            order.append(f"{key}/{sides[0]}")
            for side in sides:
                elapsed = build(key, side)
                report["results"][key][side][series].append(elapsed)
    report["environment"]["loadavg_end"] = os.getloadavg()
    report["environment"]["utc_end"] = datetime.now(timezone.utc).isoformat()


def analyze(report, replay=False):
    if report["failures"] != []:
        raise ValueError(f"failed study: {report['failures']}")
    if (report["runs"], report["warmups"], report["random_seed"]) != (
        run.RUNS, run.WARMUPS, run.RANDOM_SEED
    ):
        raise ValueError("unexpected schedule parameters")
    env = report["environment"]
    if type(env["core"]) is not int or env["core"] < 0 or env["affinity"] != [env["core"]]:
        raise ValueError("expected single-CPU affinity")
    compare.check_schedule(report, JOBS)
    with tempfile.TemporaryDirectory(prefix="oil-batch-check-") as tmp:
        if replay:
            expected = {}
            collect(Path(tmp), expected, replay=True)
        else:
            _, expected = prepare(Path(tmp))
        for field, value in expected.items():
            if report[field] != value:
                raise ValueError(f"mismatched {field}")
    if any(set(report[field]) != set(JOBS) for field in ("results", "writes")):
        raise ValueError("incomplete comparison matrix")
    order = [dict(x.rsplit("/", 1) for x in row)
             for row in report["pair_order_first_side"][run.WARMUPS:]]
    rows = {}
    for key in JOBS:
        samples = report["results"][key]
        counters = report["writes"][key]
        if set(samples) != set(compare.SIDES) or set(counters) != set(compare.SIDES):
            raise ValueError(f"{key}: missing comparison side")
        for side in compare.SIDES:
            if (counters[side] != expected_writes(expected, key, side)
                    or any(type(v) is not int for v in counters[side].values())):
                raise ValueError(f"{key}/{side}: wrong write counts")
            compare.check_times(samples[side]["warmups_ns"], run.WARMUPS, key)
            compare.check_times(samples[side]["samples_ns"], run.RUNS, key)
        before, after = (samples[s]["samples_ns"] for s in compare.SIDES)
        rows[key] = compare.compare(before, after, check.MARGIN)
        rows[key]["median_pct_by_first_side"] = {
            side: median(100 * (a - b) / b for o, b, a in zip(order, before, after, strict=True) if o[key] == side)
            for side in compare.SIDES
        }
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true", help="write new samples to a new report path")
    mode.add_argument("--replay", action="store_true", help="rebuild outputs and recount writes")
    parser.add_argument("--core", type=int, default=18)
    parser.add_argument("report", type=Path, nargs="?", default=SAVED)
    args = parser.parse_args()
    if args.measure or args.replay:
        if platform.system() != "Linux" or run.language.HOST != run.HOST:
            parser.error("building requires Linux x64")
    if args.measure:
        if args.core not in os.sched_getaffinity(0):
            parser.error("select an available CPU")
        os.sched_setaffinity(0, {args.core})
        with tempfile.TemporaryDirectory(prefix="oil-batch-") as tmp, args.report.open("x") as out:
            work = Path(tmp)
            cpu = Path(f"/sys/devices/system/cpu/cpu{args.core}")
            report = {"failures": [], "environment": {
                **run.selfhost.host(args.core),
                "utc_start": datetime.now(timezone.utc).isoformat(),
                "affinity": sorted(os.sched_getaffinity(0)),
                "siblings": (cpu / "topology/thread_siblings_list").read_text().strip(),
                "filesystem": subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
            }}
            try:
                collect(work, report)
            except Exception as exc:
                report["failures"].append(str(exc))
                raise
            finally:
                json.dump(report, out, indent=2, allow_nan=False)
                out.write("\n")
    report = json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys)
    print(json.dumps(analyze(report, args.replay), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
