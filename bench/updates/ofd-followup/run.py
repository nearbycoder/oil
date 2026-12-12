"""Compare local ofd sources with b7478b0 and fd on two warm directory trees."""

import argparse
import fnmatch
import json
import os
import random
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path

from bench.agent.commands import run

REVISION = "b7478b0e605b759a37538315e47a0d26633a641c"
TARGET = run.CASES["ofd"][1]
COMMON = TARGET[:-3]
# Arguments and an independent basename oracle for each control.
CASES = {
    "target": (TARGET, "*.rs"),
    "suffix": ([*COMMON, "-g", "*.toml", "."], "*.toml"),
    "prefix": ([*COMMON, "-g", "part01*", "."], "part01*"),
    "substring": ([*COMMON, "-F", "art01", "."], "*art01*"),
    "long": ([*COMMON, "-g", "*art001.rs", "."], "*art001.rs"),
    "wildcards": ([*COMMON, "-g", "part0??.*", "."], "part0??.*"),
    "extension": ([*COMMON, "-e", "rs", "", "."], "*.rs"),
    "all": ([*COMMON, "", "."], "*"),
}


def build(work):
    native = shutil.which("fd")
    if not native:
        raise SystemExit("Need fd on PATH")
    pinned = work / "pinned"
    before = run.build(pinned, REVISION)
    paths = run.freestanding.SOURCES["ofd"]
    sources = [
        run.selfhost.ROOT / "bootstrap" / p if p.startswith("tools/ofd/") else pinned / "bootstrap" / p
        for p in paths
    ]
    paths_by_label = {"before": pinned / "ofd", "after": work / "ofd", "fd": Path(native).absolute()}
    subprocess.run(
        [pinned / "oil", "build", *sources, "-o", paths_by_label["after"]], check=True, env={}
    )
    run.check_elf(paths_by_label["after"].read_bytes(), "linux-x64")
    info = {
        "revision": REVISION,
        "compiler_sha256": before["compiler_sha256"],
        "before_sha256": before["source_sha256"]["ofd"],
        "after_sha256": {p: run.selfhost.sha(s.read_bytes()) for p, s in zip(paths, sources, strict=True)},
        "native": subprocess.check_output([paths_by_label["fd"], "--version"], text=True).strip(),
        "executables": {
            label: {"bytes": path.stat().st_size, "sha256": run.selfhost.sha(path.read_bytes())}
            for label, path in paths_by_label.items()
        },
    }
    return paths_by_label, info


def measure(work, tools, runs, cases, seed):
    inputs, expected = run.fixtures(work)
    names = sorted("./" + str(p.relative_to(work / "tree")) for p in (work / "tree").glob("*/*"))
    oracles = {
        key: "".join(n + "\n" for n in names if fnmatch.fnmatchcase(n.split("/")[-1], pattern)).encode()
        for key, (_, pattern) in cases.items()
    }
    if oracles["target"] != expected["ofd"]:
        raise ValueError("expected path set differs from the command benchmark")
    rows = {
        key: {
            "args": args,
            "records": oracles[key].count(b"\n"),
            "output_sha256": run.selfhost.sha(oracles[key]),
            "warmups_ns": [],
            "samples_ns": [],
        }
        for key, (args, _) in cases.items()
    }
    load = os.getloadavg()
    rng = random.Random(seed)
    for i in range(runs + run.WARMUPS):
        for key in rng.sample(list(cases), len(cases)):
            groups = [rng.sample(run.SIDES, 2), ["fd"]]
            rng.shuffle(groups)
            trial = {}
            for group in groups:
                for label in group:
                    ns, result = run.invoke(work, "ofd", [tools[label], *rows[key]["args"]])
                    run.validate("ofd", result, oracles[key])
                    trial[label] = ns
            rows[key]["warmups_ns" if i < run.WARMUPS else "samples_ns"].append(trial)
    for row in rows.values():
        ms = {k: [[trial[k] / 1e6] for trial in row["samples_ns"]] for k in tools}
        row["median_ms"] = {k: statistics.median(t[0] for t in samples) for k, samples in ms.items()}
        for peer in ("before", "fd"):
            row["after_minus_" + peer] = run.gaps.paired_wall(ms["after"], ms[peer])
    return {"tree": inputs["tree"], "loadavg": [load, os.getloadavg()], "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--replicate", action="store_true", help="target only, 201 rounds and a new seed")
    parser.add_argument("--tmpfs", type=Path, default=Path("/tmp"))
    parser.add_argument("--disk", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    if args.core not in os.sched_getaffinity(0):
        parser.error("choose an available CPU")
    cases = {"target": CASES["target"]} if args.replicate else CASES
    seed = run.SEED + int(args.replicate)
    runs = 201 if args.replicate else 101
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory(dir=args.tmpfs.resolve()) as tmp:
        tools, build_info = build(Path(tmp))
        report = {
            "build": build_info,
            "host": run.selfhost.host(args.core),
            "child_environment": run.ENV,
            "random_seed": seed,
            "runs": runs,
            "warmups": run.WARMUPS,
            "filesystems": {},
        }
        for root in (args.tmpfs, args.disk):
            fs = subprocess.check_output(["stat", "-fc", "%T", root], text=True).strip()
            if (fs == "tmpfs") != (root == args.tmpfs) or fs in report["filesystems"]:
                parser.error("choose one tmpfs and one disk directory")
            with tempfile.TemporaryDirectory(dir=root.resolve()) as folder:
                report["filesystems"][fs] = measure(Path(folder), tools, runs, cases, seed)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
