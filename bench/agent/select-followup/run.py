"""Linux x64 parent/change comparison using the Apple suite's JSON fixtures."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
apple = import_module("bench.agent.apple-tools.run")
measure = apple.measure
BASE = "f282dda10c26e41bd82b07840eccbdd7ca5fb93e"
SEED, RUNS = 44577, 31
SIDES = {"oil": "change", "native": "parent"}


def fixtures():
    inputs, cases = apple.fixtures()
    data = {"events": inputs["events"]}
    jobs = {k: {"args": cases[k]["oil"][1:], "input": "events", "stdout": cases[k]["stdout"]}
            for k in ("accepted", "names", "paths")}
    # Predicate first, another boolean and a numeric result. The second
    # version changes an unrelated key every row to force the fallback.
    for name in ("numbers", "changing"):
        rows, expected = bytearray(), bytearray()
        for i in range(16384):
            keep = i % 4 == 1
            record = {"active": keep, "meta": {"score": i}, "extra": i % 3 == 0}
            if name == "changing":
                record[f"field{i}"] = i
            rows.extend((json.dumps(record, separators=(",", ":")) + "\n").encode())
            if keep:
                expected.extend(f"{i}\n".encode())
        data[name] = bytes(rows)
        jobs[name] = {"args": ["-c", "select(.active) | .meta.score"], "input": name,
                      "stdout": measure.identity(expected)}
    return data, jobs


def prepare(work):
    compiler = apple.checked_seed("linux-x64")
    files = apple.SOURCES["ojq"]
    images = {}
    for side in SIDES.values():
        sources = []
        for path in files:
            src = work / side / path
            src.parent.mkdir(parents=True, exist_ok=True)
            contents = ((ROOT / "bootstrap" / path).read_bytes() if side == "change" else
                        subprocess.check_output(["git", "show", f"{BASE}:bootstrap/{path}"], cwd=ROOT))
            src.write_bytes(contents)
            sources.append(src)
        exe = work / side / "ojq"
        subprocess.run([compiler, "build", *sources, "-o", exe, "--target", "linux-x64"],
                       cwd=ROOT, env={}, check=True, timeout=60)
        images[side] = {"image": measure.identity(exe.read_bytes()),
                        "sources": [measure.identity(p.read_bytes())["sha256"] for p in sources]}
    data, jobs = fixtures()
    for name, contents in data.items():
        (work / name).write_bytes(contents)
    for job in jobs.values():
        measure.invoke(work, work, {**job, "native": ["/usr/bin/jq", *job["args"]],
                                    "stdin": job["input"]}, "native")
    return {"base": BASE, "compiler": measure.identity(compiler.read_bytes()),
            "files": files, "builds": images, "jobs": jobs,
            "inputs": {k: measure.identity(v) for k, v in data.items()}}


def run(work, cpu, check):
    plan = prepare(work)
    jobs = plan["jobs"]
    order = list(measure.schedule(jobs, RUNS, SEED))
    specs = {name: {**job, "stdin": job["input"],
                    **{side: [str(work / label / "ojq"), *job["args"]] for side, label in SIDES.items()}}
             for name, job in jobs.items()}
    for spec in specs.values():
        for side in SIDES:
            measure.invoke(work, work, spec, side)
    if check:
        saved = json.loads(check.read_text())
        rounds = saved["rounds"]
        for pairs, row in zip(order, rounds, strict=True):
            for (name, first), (case, label, a, b) in zip(pairs, row, strict=True):
                if (name, SIDES[first]) != (case, label) or any(type(t) != int or t <= 0 for t in (a, b)):
                    raise ValueError("invalid pair")
        host = saved["host"]
    else:
        host = {"cpu": cpu, "kernel": platform.release(), "python": platform.python_version(),
                "model": next(s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text()
                              .splitlines() if s.startswith("model name"))}
        rounds = []
        for pairs in order:
            row = []
            for name, first in pairs:
                sides = sorted(SIDES, key=lambda side: side != first)
                ns = {side: measure.invoke(work, work, specs[name], side) for side in sides}
                row.append([name, SIDES[first], ns["oil"], ns["native"]])
            rounds.append(row)
    summary = measure.summarize(jobs, rounds)
    for stats in summary.values():
        stats["parent_ms"] = stats.pop("native_ms")
        stats["change_ms"] = stats.pop("oil_ms")
    result = {"host": host, "plan": plan, "warmups": measure.WARMUPS, "pairs": RUNS, "seed": SEED,
              "columns": ["case", "first", "change_ns", "parent_ns"], "rounds": rounds, "summary": summary}
    if check and result != saved:
        raise ValueError("plan or summary mismatch")
    return summary if check else result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, default=12)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x64")
    if not args.check:
        os.sched_setaffinity(0, {args.cpu})
    signal.signal(signal.SIGALRM, measure.timeout)
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp), args.cpu, args.check), indent=2, allow_nan=False))
