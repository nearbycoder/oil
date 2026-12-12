"""Paired, warm-cache odu walks built with the same starting seed."""

import argparse
import json
import os
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from .. import delivery, gaps, run, selfhost

BASE = "56cc08da4080c8060c1c74a2e1f88eb534828881"
SIDES = ("before", "after")
SEED = 73547
WARMUPS = 2
ENV = {"LC_ALL": "C", "TZ": "UTC"}


def build(work, trace):
    sources = ["bootstrap/" + p for p in delivery.SOURCES["odu"]]
    seed = "bootstrap/seeds/oil-linux-x64"
    selfhost.archive(work, BASE, [seed, "bootstrap/SHA256SUMS", *sources])
    compiler = work / seed
    digest = run.sha(compiler.read_bytes())
    if f"{digest}  seeds/oil-linux-x64" not in (work / "bootstrap/SHA256SUMS").read_text().splitlines():
        raise ValueError("starting seed checksum mismatch")
    compiler.chmod(0o700)
    info = {"base": BASE, "compiler_sha256": digest}
    for side, root in zip(SIDES, [work, run.ROOT], strict=True):
        info[side] = {"sources": {p: run.sha((root / p).read_bytes()) for p in sources}}
        for arch in (["x64", "arm64"] if trace else ["x64"]):
            image = work / f"{side}-{arch}"
            subprocess.run([compiler, "build", *sources, "-o", image, "--target", f"linux-{arch}"],
                           cwd=root, env={}, check=True)
            info[side][arch] = {"bytes": image.stat().st_size, "sha256": run.sha(image.read_bytes())}
    return info


def mixed(tree, stride, depth=0):
    for _ in range(depth):
        tree /= "sub"
        tree.mkdir()
    for i in range(64):
        folder = tree / f"pkg{i:03}"
        folder.mkdir()
        for j in range(128):
            if j % stride == 0:
                child = folder / f"dir{j:03}"
                child.mkdir()
                (child / "leaf").write_bytes(b"small file")
            else:
                (folder / f"f{j:03}.txt").write_bytes(b"x" * (i + j))
    subprocess.run(["sync", "-f", tree], check=True)


def invoke(tree, command, expected=None):
    start = time.perf_counter_ns()
    result = subprocess.run(command, cwd=tree, env=ENV, stdin=subprocess.DEVNULL,
                            capture_output=True, check=True)
    elapsed = time.perf_counter_ns() - start
    if result.stderr or (expected is not None and result.stdout != expected):
        raise ValueError(f"output mismatch for {command}: {result}")
    return result.stdout, elapsed


def measure(work, tree, args, runs, rng):
    expected, _ = invoke(tree, ["du", *args])
    samples = {side: [] for side in SIDES}
    order = []
    for _ in range(runs + WARMUPS):
        sides = rng.sample(SIDES, 2)
        order.append(sides[0][0])
        for side in sides:
            _, elapsed = invoke(tree, [work / f"{side}-x64", *args], expected)
            samples[side].append(elapsed)
    invoke(tree, ["du", *args], expected)
    times = {s: [[n / 1e6] for n in values[WARMUPS:]] for s, values in samples.items()}
    return {
        "args": args, "stdout": expected.decode(), "first": "".join(order),
        "samples_ns": samples,
        "median_ms": {s: statistics.median(x[0] for x in times[s]) for s in SIDES},
        "paired_ms": gaps.paired_wall(times["after"], times["before"]),
    }


def trace_calls(work, tree, qemu, args):
    expected, _ = invoke(tree, ["du", *args])
    entries = 1 + sum(1 for _ in tree.rglob("*"))
    calls = {}
    for side in SIDES:
        result = subprocess.run([qemu, "-strace", work / f"{side}-arm64", *args],
                                cwd=tree, env=ENV | {"LD_LIBRARY_PATH": os.getenv("LD_LIBRARY_PATH", "")},
                                stdin=subprocess.DEVNULL, capture_output=True, check=True)
        if result.stdout != expected:
            raise ValueError(f"QEMU output mismatch for {side}")
        calls[side] = {name: result.stderr.count(f" {name}(".encode())
                       for name in ("openat", "close", "newfstatat", "statx")}
        counts = calls[side]
        if (counts["newfstatat"] + counts["statx"] != entries
                or counts["openat"] != counts["close"] or not counts["openat"]):
            raise ValueError(f"unexpected QEMU trace for {side}: {counts}, {entries} entries")
    return calls


def study(work, options):
    env = selfhost.host(options.core)
    env["filesystem"] = subprocess.check_output(["stat", "-f", "-c", "%T", work], text=True).strip()
    env["oracle"] = subprocess.check_output(["du", "--version"], text=True).splitlines()[0]
    if options.qemu:
        env["qemu"] = subprocess.check_output([options.qemu, "--version"], text=True).splitlines()[0]
    build_info = build(work, options.qemu)
    rng = random.Random(SEED)
    results = {}
    traces = {}
    apparent = run.CASES["apparent"][2]
    allocated = run.CASES["usage"][2]
    for name, stride, depth in (("lab", 0, 0), ("one", 2, 0), ("three", 4, 0),
                                ("four", 5, 0), ("five", 6, 0), ("deep", 2, 36)):
        tree = work / name
        tree.mkdir()
        cases = [("apparent", apparent)]
        if name == "lab":
            expected = delivery.tree(tree)
            for key, answer in expected.items():
                invoke(tree, ["du", *run.CASES[key][2]], answer)
        else:
            mixed(tree, stride, depth)
        if name in ("lab", "one", "three"):
            cases.append(("allocated", allocated))
        if name == "one":
            cases.extend([("default", ["-s", "."]), ("apparent_size", ["--apparent-size", "-s", "."])])
        for mode, args in cases:
            results[f"{name}/{mode}"] = measure(work, tree, args, options.runs, rng)
        if options.qemu:
            traces[name] = trace_calls(work, tree, options.qemu, apparent)
    return {"environment": env, "build": build_info, "seed": SEED, "warmups": WARMUPS,
            "runs": options.runs, "results": results, "qemu_sbl": traces}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--runs", type=int, default=101)
    parser.add_argument("--qemu", type=Path, help="absolute path to qemu-aarch64 for untimed traces")
    options = parser.parse_args()
    if options.runs < 1 or options.core not in os.sched_getaffinity(0):
        parser.error("choose a positive run count and a permitted logical CPU")
    os.sched_setaffinity(0, {options.core})
    with tempfile.TemporaryDirectory(prefix="oil-du-next-") as tmp:
        print(json.dumps(study(Path(tmp), options), indent=2, allow_nan=False))
