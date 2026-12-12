"""Measure first-path and total latency on a bounded million-walk fixture."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import signal
from statistics import median
import subprocess
import sys
import tempfile
import time

from bench import selfhost
from bench.agent.regression import compare

walk = import_module("bench.agent.million-walk.run")
BASE = "873b4686b5e653a84745ad24f550c627a4fca23f"
TOOLS = ("parent", "default", "stream", "fd")
PACKAGES, WARMUPS, ROUNDS = 64, 2, 16
CASES = {case: {tool: (["--stream"] if tool == "stream" else []) + args for tool in TOOLS}
         for case, args in walk.CASES.items()}


def prepare(work):
    base = work / "parent-src"
    selfhost.archive(base, BASE, [*walk.SOURCES, "bootstrap/SHA256SUMS"])
    exes, info = walk.build(work)  # Checks the seed and builds current ofd and the fixed-pipe meter.
    manifest = (base / "bootstrap/SHA256SUMS").read_text().splitlines()
    if f"{info['seed_sha256']}  seeds/{walk.SEED.name}" not in manifest:
        raise ValueError("different parent seed")
    seed = walk.SEED.resolve()
    info["parent"] = BASE
    info["parent_sources_sha256"] = walk.digest(b"\n".join((base / s).read_bytes() for s in walk.SOURCES))
    info["parent_check"] = json.loads(subprocess.check_output(
        [seed, "check", "--json", "--all", "--strict-borrows", *walk.SOURCES], cwd=base, timeout=30))
    if not info["parent_check"]["ok"]:
        raise ValueError(info["parent_check"])
    info["harness_sha256"]["ofd-latency/run.py"] = walk.digest(Path(__file__).read_bytes())

    def build(root, name, target):
        exe = work / name
        subprocess.run([seed, "build", *walk.SOURCES, "-o", exe, "--target", target],
                       cwd=root, check=True, timeout=30)
        info["binaries"][name] = dict(bytes=exe.stat().st_size, sha256=walk.digest(exe.read_bytes()))
        return exe

    parent = build(base, "parent", "linux-x64")
    native = dict(parent=parent, default=exes["ofd"], stream=exes["ofd"], fd=exes["fd"])
    arm = {}
    if emulator := os.getenv("QEMU_AARCH64"):
        info["emulator"] = walk.query(emulator, "--version").splitlines()[0]
        before = build(base, "parent-arm64", "linux-arm64")
        after = build(selfhost.ROOT, "ofd-arm64", "linux-arm64")
        arm = dict(parent=before, default=after, stream=after)
    return native, arm, info


def schedule():
    # Each group of four balances positions and immediate predecessors.
    for i in range(-WARMUPS, ROUNDS):
        for case in (reversed(CASES) if i % 8 >= 4 else CASES):
            for offset in (0, 1, 3, 2):
                yield i, case, TOOLS[(i + offset) % 4]


def discovery(tree):
    # Only the order depends on readdir. Always check membership against the recipe.
    paths = {case: [] for case in CASES}
    for folder in os.listdir(tree):
        prefix = f"./{folder}/".encode()
        paths["all"].append(prefix)
        for name in os.listdir(tree / folder):
            path = prefix + name.encode()
            paths["all"].append(path)
            if name.startswith("part000."):
                paths["sparse"].append(path)
    return {case: walk.digest(b"\0".join(items) + b"\0") for case, items in paths.items()}


def check_output(result, data, expected):
    if result.returncode or result.stderr:
        raise ValueError(result.args, result.returncode, result.stderr[:500])
    paths = data.split(b"\0")
    if paths.pop() or sorted(paths) != expected:
        raise ValueError(result.args, "incomplete or incorrect records")
    return dict(first_path=paths[0].decode(), stdout_sha256=walk.digest(data), **walk.listing(expected))


def measure(work, command, expected):
    p = subprocess.run([work / "meter", *command], cwd=work / "tree", env=walk.ENV,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    header, _, data = p.stdout.partition(b"\n")
    output = check_output(p, data, expected)
    first, total, rss, pipe, status = map(int, header.split())
    if status or not 0 < first <= total or rss <= 0 or pipe != 8192:
        raise ValueError(command, header)
    return dict(first_ns=first, total_ns=total, maxrss_kib=rss, pipe_bytes=pipe,
                status=status, stderr_bytes=len(p.stderr), **output)


def summarize(samples):
    times = {case: {tool: [] for tool in TOOLS} for case in CASES}
    for row, (i, case, tool) in zip(samples, schedule(), strict=True):
        if (row["round"], row["case"], row["tool"]) != (i, case, tool):
            raise ValueError("unexpected schedule")
        if i >= 0:
            times[case][tool].append(row)
    summary = {}
    for case, trials in times.items():
        summary[case] = {}
        for tool, rows in trials.items():
            stats = {"median_maxrss_kib": median(row["maxrss_kib"] for row in rows)}
            for key in ("first_ns", "total_ns"):
                values = [row[key] for row in rows]
                stats[key] = dict(min=min(values), median=median(values), max=max(values))
                if tool != "parent":
                    stats[key]["vs_parent"] = compare.compare([row[key] for row in trials["parent"]], values, 0)
            summary[case][tool] = stats
    return summary


def run(work, cpus):
    deadline = time.monotonic() + 120
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    storage = walk.preflight(work, PACKAGES * 1000)
    native, arm, build = prepare(work)
    host = dict(kernel=platform.release(), arch=platform.machine(), python=platform.python_version(),
                cpus=sorted(cpus), model=next(line.split(":", 1)[1].strip() for line in
                    Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), **storage)
    tree = work / "tree"
    expected = walk.generate(tree, PACKAGES, deadline)
    oracle = {case: walk.listing(paths) for case, paths in expected.items()}
    order = discovery(tree)
    samples = []
    for i, case, tool in schedule():
        if time.monotonic() >= deadline:
            raise TimeoutError("walk budget exhausted")
        result = measure(work, [native[tool], *CASES[case][tool]], expected[case])
        samples.append(dict(round=i, case=case, tool=tool, **result))

    # Untimed ARM64 replays share the very same directory entries and check ordering too.
    replays = []
    for case in CASES:
        for tool, exe in arm.items():
            if time.monotonic() >= deadline:
                raise TimeoutError("replay budget exhausted")
            cmd = [os.environ["QEMU_AARCH64"], "-U", "LD_LIBRARY_PATH", exe, *CASES[case][tool]]
            env = {**walk.ENV, "LD_LIBRARY_PATH": os.getenv("LD_LIBRARY_PATH", "")}
            p = subprocess.run(cmd, cwd=tree, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
            replays.append(dict(case=case, tool=tool, **check_output(p, p.stdout, expected[case])))
    for row in samples + replays:
        case, tool = row["case"], row["tool"]
        ordered = oracle[case]["sorted_sha256"] if case == "sparse" and tool != "stream" else order[case]
        if tool != "fd" and row["stdout_sha256"] != ordered:
            raise ValueError("unexpected ofd order", row)
    return dict(started=started, host=host, build=build, arguments=CASES, environment=walk.ENV,
                directories=PACKAGES, files_per_directory=999, warmups=WARMUPS, rounds=ROUNDS,
                oracle=oracle, discovery_sha256=order, summary=summarize(samples), arm64=replays, samples=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpus", type=int, nargs="+", required=True)
    parser.add_argument("--scratch", type=Path, required=True, help="existing disk-backed directory")
    args = parser.parse_args()
    cpus = set(args.cpus)
    if platform.system() != "Linux" or platform.machine() != "x86_64" or not cpus <= os.sched_getaffinity(0):
        parser.error("requires available CPUs on Linux x64")
    os.sched_setaffinity(0, cpus)
    signal.signal(signal.SIGTERM, walk.terminate)
    with tempfile.TemporaryDirectory(prefix="ofd-latency-", dir=args.scratch.resolve()) as tmp:
        report = run(Path(tmp), cpus)
    json.dump(report, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
