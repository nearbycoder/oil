"""Rebuild the pinned odu suffix comparison and run one series on Linux x64."""

import argparse
import fnmatch
import json
import os
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from bench import freestanding, gaps, selfhost
from bench.agent.commands import run as commands

HERE = Path(__file__).parent
REVISIONS = {
    "compiler": "1e0e2619b1093ef319f6d583dfc8a45e1d6bacad",
    "before": "eda50d27393af5a4cd99948c768096dc96d9a5e4",
    "after": "639e21d6c7547c9ed635d4fee82f3e44925dd170",
}
COMPILER = "30f1686a9beebaaad06d1a66b67ca59aa6e624d4a71873e6c3f94316fff49bd6"
IMAGES = {
    "before": "63700281efea2e2c5952de91604e0981c69f7380fb59b4e94a3995ca9f120cea",
    "after": "388490eeff726b9ebdc14c609d69ff4b722a5ec7105e1b45529aad584cedaa91",
}
DRIVERS = {
    "before": "8f0e549c41c2095e14ba9e7fcea38421a160d58ddc2aebf3a832f98ce88e9095",
    "after": "4807f887f729272bf93458ce828ec20a387f18078feb6e5de321e97b307cebff",
}
PACKED = "eca6412a8b83acdda109805ccd319646650c0b545361407f22d7a00c9be017af"
TREE = "937c2387f61f948a18845f08d8ba00669f207605eee72874b47747bb7a0412a3"
STUDIES = {
    "isolated": (41, 47731, ("*.r?", "*.rs", "*.rust", "*.zzz", "*t")),
    "first": (101, 73547, ("*.r?", "allocated", "apparent", "*.rs")),
    "repeat": (101, 883431, ("*.rs", "apparent", "allocated", "*.r?")),
    "long": (251, 41062026, ("*.r?", "*.rs", "allocated", "apparent")),
}


def build(work, isolated):
    path = "bootstrap/seeds/oil-linux-x64"
    selfhost.archive(work, REVISIONS["compiler"], [path])
    compiler = work / path
    if selfhost.sha(compiler.read_bytes()) != COMPILER:
        raise ValueError("wrong pinned compiler")
    compiler.chmod(0o700)
    sources = ["bootstrap/" + name for name in freestanding.SOURCES["odu"]]
    images = {}
    for side in commands.SIDES:
        dest = work / side
        selfhost.archive(dest, REVISIONS[side], sources)
        if isolated:
            # Replace only main, preserving the measured function and runtime.
            walker = dest / sources[-1]
            prefix, _ = walker.read_text().split("fn main()")
            driver = (HERE / "filter.oil").read_text()
            if side == "after":
                driver = driver.replace("du_filter_suffix(", "du_filter_blocks(")
            walker.write_text(prefix + driver)
        image = dest / (f"filter-{side}-x64" if isolated else f"{side}-x64")
        subprocess.run([compiler, "build", *sources, "-o", image.name], cwd=dest,
                       env={}, check=True)
        if selfhost.sha(image.read_bytes()) != (DRIVERS if isolated else IMAGES)[side]:
            raise ValueError(f"unexpected {side} image")
        images[side] = image
    return images


def packed_listing():
    names = (HERE / "pkg000.txt").read_bytes().splitlines()
    data = b"".join(b"\x08" + name + b"\0" for name in names)
    if selfhost.sha(data) != PACKED:
        raise ValueError("wrong packed listing")
    return data


def flags(pattern):
    mode = "-sbl" if pattern == "apparent" else "-skl"
    filtered = pattern not in ("allocated", "apparent")
    args = [mode, *([f"--exclude={pattern}"] if filtered else []), "."]
    return {
        **{name: [f"{name}-x64", *args] for name in commands.SIDES},
        "du": ["du", *args],
        "bdu": ["bdu", "-j", "1", mode, *(["--exclude", pattern] if filtered else []), "."],
    }


def order(rng, isolated):
    pair = rng.sample(commands.SIDES, 2)
    if isolated:
        return pair
    groups = [pair, ["du"], ["bdu"]]
    rng.shuffle(groups)
    return [side for group in groups for side in group]


def summarize(samples):
    times = {name: [[n / 1e6] for n, in rows[commands.WARMUPS:]]
             for name, rows in samples.items()}
    result = {
        "median": {name: {"wall_ns": statistics.median(n for n, in rows[commands.WARMUPS:])}
                   for name, rows in samples.items()},
        "paired_ms": {name: gaps.paired_wall(t, times["before"])
                      for name, t in times.items() if name != "before"},
    }
    if "du" in samples:
        result["vs_external"] = {
            name: {ref: gaps.paired_wall(times[name], times[ref]) for ref in ("du", "bdu")}
            for name in commands.SIDES
        }
    return result


def measure(work, study, core, runs, blood_dir):
    isolated = study == "isolated"
    images = build(work, isolated)
    _, seed, patterns = STUDIES[study]
    rng = random.Random(seed)
    meta = {**selfhost.host(core), "revisions": REVISIONS, "compiler": COMPILER,
            "seed": seed, "warmups": commands.WARMUPS, "runs": runs}
    report = {"metadata": meta, "tests": {}}
    if isolated:
        source = work / "sample-pkg000.dat"
        source.write_bytes(packed_listing())
        meta.update(input=source.name, input_sha256=PACKED, repeat=4096)
    else:
        images.update(du=Path("/usr/bin/du"), bdu=(blood_dir / "bdu").resolve())
        if selfhost.sha(images["bdu"].read_bytes()) != commands.blood_hashes()["bdu"]:
            raise ValueError("bdu does not match the pinned Blood executable")
        meta["filesystem"] = subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip()
        meta["start_loadavg"] = os.getloadavg()
        report["inputs"], expected = commands.fixtures(work)
        if report["inputs"]["tree"]["sha256"] != TREE:
            raise ValueError("tree fixture changed")
    meta["images"] = {name: selfhost.sha(p.read_bytes()) for name, p in images.items()}

    for pattern in patterns:
        samples = {name: [] for name in images}
        row = {"order": [], "samples": samples}
        if isolated:
            answer = b"".join(b"\x08" + name + b"\0" for name in
                              (HERE / "pkg000.txt").read_bytes().splitlines()
                              if not fnmatch.fnmatchcase(name, pattern.encode()))
        else:
            argv = flags(pattern)
            cmds = {name: [path, *argv[name][1:]] for name, path in images.items()}
            answer = expected["odu"] if pattern == "*.r?" else subprocess.check_output(
                cmds["du"], cwd=work / "tree", env=commands.ENV)
            for cmd in cmds.values():
                commands.validate("odu", commands.invoke(work, "odu", cmd)[1], answer)
            row.update(flags=argv, stdout=answer.decode())
        for _ in range(runs + commands.WARMUPS):
            jobs = order(rng, isolated)
            row["order"].append(jobs)
            for name in jobs:
                if isolated:
                    # Unlike the commands runner's odu job, the driver reads a file.
                    cmd = [images[name], f"--exclude={pattern}"]
                    with source.open("rb") as stdin:
                        start = time.perf_counter_ns()
                        proc = subprocess.run(cmd, cwd=work, env=commands.ENV, stdin=stdin,
                                              capture_output=True, check=True)
                        ns = time.perf_counter_ns() - start
                else:
                    ns, proc = commands.invoke(work, "odu", cmds[name])
                commands.validate("odu", proc, answer)
                samples[name].append([ns])
        report["tests"][pattern] = {**row, **summarize(samples)}
    if not isolated:
        meta["end_loadavg"] = os.getloadavg()
        if commands.allocated(work / "tree") != expected["odu"]:
            raise ValueError("tree allocation changed")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", choices=STUDIES)
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--blood-dir", type=Path, default=Path("out"))
    parser.add_argument("--runs", type=int, help="override the recorded number of pairs")
    args = parser.parse_args()
    runs = STUDIES[args.study][0] if args.runs is None else args.runs
    if args.core not in os.sched_getaffinity(0) or runs < 1:
        parser.error("choose an available core and positive number of pairs")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory(prefix="odu-suffix-") as tmp:
        data = measure(Path(tmp), args.study, args.core, runs, args.blood_dir)
        print(json.dumps(data, indent=2, allow_nan=False))
