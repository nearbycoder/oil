"""Compare the original and current Linux x64 oawk on checked regular files."""
import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import random
import signal
from statistics import median
import subprocess
import tempfile

from bench import selfhost
from bench.agent.regression import compare

apple = import_module("bench.agent.apple-tools.run")
measure = apple.measure
BASE = "f282dda10c26e41bd82b07840eccbdd7ca5fb93e"
COMPILER = "bootstrap/seeds/oil-linux-x64"
SOURCES = ["bootstrap/" + path for path in apple.SOURCES["oawk"]]
PEER = Path("/usr/bin/awk")
RUNS = 31
CONFIG = {"warmups": measure.WARMUPS, "runs": RUNS, "clock": "perf_counter_ns",
          "columns": ["case", "order", "nanoseconds_in_order"], "affinity": [10]}


def fixtures(work):
    inputs, cases = apple.fixtures()
    csv = inputs["csv"]
    (work / "csv").write_bytes(csv)
    jobs = {name: {"args": cases[name]["oil"][1:], "stdin": "csv",
                   "stdout": cases[name]["stdout"]} for name in ("filter", "sum")}
    # Adding zero forces arithmetic evaluation. All values here are numeric.
    jobs["arithmetic"] = dict(jobs["filter"], args=["-F,", "$3+0 >= 95 { print $2, $1 }"])
    rows = [row.split(b",") for row in csv.splitlines()]
    for name, test, low in (("project", "", 0), ("dense", "10 <= $3 ", 10)):
        output = b"".join(b + b" " + a + b"\n" for a, b, c, _ in rows if int(c) >= low)
        jobs[name] = {"args": ["-F,", test + "{ print $2, $1 }"], "stdin": "csv",
                      "stdout": measure.identity(output)}

    # A distinct whitespace input with signed decimals, scientific notation,
    # zero padding, text and short rows. All numeric values are exact quarters.
    data, expected = bytearray(), bytearray()
    for i in range(32768):
        name = f"row-{i}".encode()
        if i % 13 == 0:
            data.extend(name + b"\n")
            continue
        q = i * 43 % 201 - 100
        value = [f"{q/4:+.2f}", f"{q/4:.3e}", f"{q/4:08.2f}", "NA"][i % 4].encode()
        data.extend(name + b"  \t" + value + b" tag\n")
        if value == b"NA" or q >= 10:
            expected.extend(b"tag " + name + b" " + value + b"\n")
    (work / "mixed").write_bytes(data)
    jobs["mixed"] = {"args": ["$2 >= 2.5 { print $3, $1, $2 }"], "stdin": "mixed",
                     "stdout": measure.identity(expected)}
    return jobs


def prepare(work):
    base = work / "base"
    selfhost.archive(base, BASE, [COMPILER, "bootstrap/SHA256SUMS", *SOURCES])
    seed = base / COMPILER
    manifest = (base / "bootstrap/SHA256SUMS").read_text().splitlines()
    if f"{selfhost.sha(seed.read_bytes())}  seeds/oil-linux-x64" not in manifest:
        raise ValueError("base compiler checksum mismatch")
    seed.chmod(0o700)
    plan = {"base": BASE, "compiler": measure.identity(seed.read_bytes()),
            "sources": {}, "images": {}, "cases": fixtures(work),
            "inputs": {name: measure.identity((work / name).read_bytes()) for name in ("csv", "mixed")}}
    for side, root in (("before", base), ("after", selfhost.ROOT)):
        plan["sources"][side] = {p: selfhost.sha((root / p).read_bytes()) for p in SOURCES}
        subprocess.run([seed, "build", *SOURCES, "-o", work / side], cwd=root,
                       check=True, timeout=30, env={})
        plan["images"][side] = measure.identity((work / side).read_bytes())
    return plan


def invoke(work, spec, side):
    command = [str(PEER) if side == "awk" else side, *spec["args"]]
    key = "native" if side == "awk" else "oil"
    return measure.invoke(work, work, {**spec, key: command}, key)


def schedule(cases, seed):
    rng = random.Random(seed)
    for row in measure.schedule(cases, RUNS, seed):
        order = []
        for name, first in row:
            sides = ["after", "before"] if first == "oil" else ["before", "after"]
            sides.insert(rng.choice((0, 2)), "awk")
            order.append((name, sides))
        yield order


def summary(cases, seed, rounds):
    times = {name: {"before": [], "after": [], "awk": []} for name in cases}
    for i, (row, order) in enumerate(zip(rounds, schedule(cases, seed), strict=True)):
        for (key, labels, values), (name, sides) in zip(row, order, strict=True):
            if (key, labels) != (name, sides):
                raise ValueError(f"unexpected order in round {i}")
            compare.check_times(values, len(sides), name)
            if i >= measure.WARMUPS:
                for side, value in zip(sides, values):
                    times[name][side].append(value)
    return {name: {**compare.compare(t["before"], t["after"], 5),
                   "awk_ms": median(t["awk"]) / 1e6} for name, t in times.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    parser.add_argument("--seed", type=int, default=44577)
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("requires Linux x64")
    if not args.check:
        os.sched_setaffinity(0, CONFIG["affinity"])
    signal.signal(signal.SIGALRM, measure.timeout)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        plan = prepare(work)
        cases = plan["cases"]
        for spec in cases.values():
            for side in ("before", "after", "awk"):
                invoke(work, spec, side)
        if args.check and (runner := os.environ.get("QEMU_AARCH64")):
            arm = work / "arm64"
            subprocess.run([work / "base" / COMPILER, "build", *SOURCES, "-o", arm,
                            "--target", "linux-arm64"], cwd=selfhost.ROOT, check=True, env={})
            for name, spec in cases.items():
                result = subprocess.run([runner, arm, *spec["args"]], capture_output=True,
                                        input=(work / spec["stdin"]).read_bytes(), timeout=30)
                if result.returncode or result.stderr or measure.identity(result.stdout) != spec["stdout"]:
                    raise ValueError(f"ARM64 replay failed for {name}")
        if args.check:
            report = json.loads(args.check.read_bytes())
            if any(report[k] != v for k, v in CONFIG.items()):
                raise ValueError("unexpected study settings")
            compare.check_hash(report["awk"]["sha256"], str(PEER))
            if report["plan"] != plan or report["summary"] != summary(cases, report["seed"], report["rounds"]):
                raise ValueError("build, cases or statistics changed")
            print(json.dumps(report["summary"], indent=2))
            return
        rounds = [[[key, sides, [invoke(work, cases[key], side) for side in sides]]
                   for key, sides in row] for row in schedule(cases, args.seed)]
        cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                   if line.startswith("model name"))
        report = {**CONFIG, "plan": plan, "cpu": cpu, "affinity": sorted(os.sched_getaffinity(0)),
                  "kernel": platform.release(), "python": platform.python_version(),
                  "awk": measure.identity(PEER.read_bytes()), "seed": args.seed,
                  "summary": summary(cases, args.seed, rounds), "rounds": rounds}
        print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
