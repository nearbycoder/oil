"""Replay field-array correctness checks or repeat the native paired timings."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import random
import shutil
from statistics import median
import subprocess
import tempfile
import time

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
scan = import_module("bench.updates.ojq-scan.run")
sha = run.selfhost.sha
BEFORE = "967db0a8d8e8c98d6b6dd7c945b9565d7905783c"
AFTER = "71ed456d3b964775551678beda97016e0dac706a"
# The original trial names its isolated commit. Replay from the identical
# expression.oil on main so a clone needs no local worktree refs.
PUBLISHED = "838f76b80553c4f06debe72b8daeedc8c8677af2"
COMPILER = "56823cd69ab0aec7beca90f268cf231594fea8caf2fa254130c84281283b99d3"
TIMED = ("jobs", "csv", "columns", "indices", "mapped", "caught", "dynamic", "fields", "control", "projection")
RUNS, WARMUPS, SEED = 15, 2, 97031
COMPARISONS, SECOND_SEED = ("fields", "threshold", "nested"), 15247


def fixtures():
    existing = {}
    for name, args, data in scan.fixtures():
        existing[name] = data
        yield name, args, data
    for name, query, source in (
        ("jobs", "[.job.id,.job.user,.latency,.state]", "csv"),
        ("columns", "[.actual,.goal,.region]", "fields"),
        ("indices", "[.[1],.[0],.[2]]", "joined"),
        ("mapped", "map([.region,.goal,.actual])", "diff"),
        ("dynamic", '[.job.id,(.job.user // "anon"),.latency,.state]', "csv"),
    ):
        yield name, ["-c", query, source + ".jsonl"], existing[source]

    rng = random.Random(45721)
    rows = []
    for i in range(5000):
        times = rng.choice(([i], [False], [], None, "bad"))
        rows.append(json.dumps({"id": i, "times": times}, separators=(",", ":")) + "\n")
    yield "caught", ["-c", "try [.id,.times[0]] catch null", "caught.jsonl"], "".join(rows).encode()


def build(work, tools):
    root = work / "bootstrap"
    seed = "seeds/oil-linux-x64"
    paths = run.freestanding.SOURCES["ojq"]
    run.selfhost.archive(work, BEFORE, {"bootstrap/" + p for p in (*paths, seed, "SHA256SUMS")})
    compiler = root / seed
    if sha(compiler.read_bytes()) != COMPILER or f"{COMPILER}  {seed}" not in (root / "SHA256SUMS").read_text().splitlines():
        raise ValueError("unexpected compiler")
    compiler.chmod(0o700)
    sources = {}
    for side in run.SIDES:
        if side == "after":
            run.selfhost.archive(work, PUBLISHED, {"bootstrap/tools/ojq/expression.oil"})
        sources[side] = {p: sha((root / p).read_bytes()) for p in paths}
        for suffix, target in (("", "linux-x64"), ("-arm64", "linux-arm64")):
            image = tools[side + suffix] = work / (side + suffix)
            subprocess.run([compiler, "build", *paths, "-o", image, "--target", target],
                           cwd=root, env={}, check=True)
            run.check_elf(image.read_bytes(), target)
    return dict(before=BEFORE, after=AFTER, compiler_sha256=COMPILER, sources=sources,
                executables={k: dict(bytes=p.stat().st_size, sha256=sha(p.read_bytes())) for k, p in tools.items()},
                versions={k: subprocess.check_output([tools[k], "--version"], text=True).splitlines()[0]
                          for k in ("jq", "qemu")})


def preflight(work, tools):
    guest = dict(run.ENV)
    if "LD_LIBRARY_PATH" in os.environ:
        guest["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
    commands = {"jq": [tools["jq"]]}
    for side in run.SIDES:
        commands[side] = [tools[side]]
        commands[side + "-arm64"] = [tools["qemu"], tools[side + "-arm64"]]

    def invoke(label, args):
        env = guest if label.endswith("-arm64") else run.ENV
        return scan.radix.invoke(work, [*commands[label], *args], env)

    rows, expected = {}, {}
    for name, args, data in fixtures():
        (work / args[-1]).write_bytes(data)
        for label in commands:
            result = invoke(label, args)
            if label == "jq":
                expected[name] = result.stdout
            run.validate(f"{name}/{label}", result, expected[name])
        rows[name] = dict(args=args, input_bytes=len(data), input_sha256=sha(data),
                          output_bytes=len(expected[name]), output_sha256=sha(expected[name]))
    # Record this pre-existing optional-access discrepancy separately.
    args = ["-c", 'map(try [.a.b?] catch "error")', "optional.json"]
    data = "[[],{}]\n"
    (work / args[-1]).write_text(data)
    outputs = {}
    for label in commands:
        result = invoke(label, args)
        run.validate(label, result, b'["error",[null]]\n' if label == "jq" else b'[[],[null]]\n')
        outputs[label] = result.stdout.decode()
    return dict(cases=rows, optional=dict(args=args, input=data, stdout=outputs)), expected


def schedule(cases, seed):
    rng = random.Random(seed)
    for _ in range(WARMUPS + RUNS):
        order = {}
        for name in rng.sample(cases, len(cases)):
            pair = rng.sample(run.SIDES, 2)
            pair.insert(rng.choice((0, 2)), "jq")
            order[name] = pair
        yield order


def load():
    return dict(utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                loadavg=Path("/proc/loadavg").read_text().split()[:4])


def measure(work, tools, core, report, expected, cases, seed):
    host = run.selfhost.host(core)
    host["logical_cpus"] = os.cpu_count()
    host["thread_siblings"] = Path(f"/sys/devices/system/cpu/cpu{core}/topology/thread_siblings_list").read_text().strip()
    report.update(host=host, filesystem=subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
                  clock="perf_counter_ns", child_environment=run.ENV, random_seed=seed,
                  warmups_ns=[], samples_ns=[], shared_host_load=[load()])
    for i, order in enumerate(schedule(cases, seed)):
        trial = {}
        for name, labels in order.items():
            trial[name] = {}
            for label in labels:
                command = [tools[label], *report["cases"][name]["args"]]
                start = time.perf_counter_ns()
                result = scan.radix.invoke(work, command)
                trial[name][label] = time.perf_counter_ns() - start
                run.validate(f"{name}/{label}", result, expected[name])
        report["warmups_ns" if i < WARMUPS else "samples_ns"].append(trial)
        report["shared_host_load"].append(load())


def table(report, cases):
    yield "| Case | Before | After | jq | After − before [95% interval] | Faster pairs |"
    yield "|---|---:|---:|---:|---:|---:|"
    for name in cases:
        times = {k: [[r[name][k] / 1e6] for r in report["samples_ns"]] for k in (*run.SIDES, "jq")}
        values = " | ".join(f"{median(x[0] for x in v):.3f}" for v in times.values())
        gap = run.gaps.paired_wall(times["after"], times["before"])
        yield f"| `{name}` | {values} | {scan.prior.difference(gap)} | {gap['wins']}/{RUNS} |"


def check_inputs(rows):
    old = json.loads((scan.HERE / "samples.json").read_bytes())["cases"]
    names = []
    for name, args, data in fixtures():
        names.append(name)
        row = rows[name]
        if (row["args"] != args or row["input_sha256"] != sha(data) or row["input_bytes"] != len(data)
                or (name in old and any(old[name][k] != v for k, v in row.items()))):
            raise ValueError(f"{name}: changed input or reference")
    if names != list(rows) or not old.keys() <= rows.keys():
        raise ValueError("unexpected fixture set")


def check_trials(report, cases, seed):
    if (len(report["warmups_ns"]) != WARMUPS or len(report["samples_ns"]) != RUNS
            or report["random_seed"] != seed or report["child_environment"] != run.ENV
            or report["host"]["core"] != 10 or len(report["shared_host_load"]) != 1 + WARMUPS + RUNS):
        raise ValueError("unexpected protocol")
    for trial, order in zip(report["warmups_ns"] + report["samples_ns"], schedule(cases, seed), strict=True):
        if list(trial) != list(order) or any(list(trial[k]) != v for k, v in order.items()):
            raise ValueError("unexpected order")
        if any(type(t) is not int or t <= 0 for task in trial.values() for t in task.values()):
            raise ValueError("invalid time")
    if "\n".join(table(report, cases)) not in (HERE / "README.md").read_text():
        raise ValueError("table differs from raw samples")


def check():
    for name, digest in json.loads((HERE / "manifest.json").read_bytes()).items():
        if sha((HERE / name).read_bytes()) != digest:
            raise ValueError(f"{name}: digest mismatch")
    report = json.loads((HERE / "samples.json").read_bytes())
    check_inputs(report["cases"])
    info = report["build"]
    if (info["before"], info["after"], info["compiler_sha256"]) != (BEFORE, AFTER, COMPILER):
        raise ValueError("unexpected build")
    check_trials(report, TIMED, SEED)
    second = json.loads((HERE / "comparisons.json").read_bytes())
    if second["samples_sha256"] != sha((HERE / "samples.json").read_bytes()):
        raise ValueError("different reference build for comparison repeat")
    check_trials(second, COMPARISONS, SECOND_SEED)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--comparisons", action="store_true")
    mode.add_argument("--replay", action="store_true")
    parser.add_argument("--core", type=int, default=10)
    parser.add_argument("--qemu", type=Path, default=os.getenv("QEMU_AARCH64"))
    args = parser.parse_args()
    if args.check:
        check()
        print("Verified fixtures, archived digests, both schedules and both paired tables.")
        return
    if not args.qemu or not shutil.which("jq"):
        parser.error("supply jq on PATH and QEMU_AARCH64 or --qemu")
    if args.measure or args.comparisons:
        os.sched_setaffinity(0, {args.core})
    tools = {"jq": Path(shutil.which("jq")).resolve(), "qemu": args.qemu.resolve()}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        info = build(work, tools)
        report, expected = preflight(work, tools)
        report["build"] = info
        check_inputs(report["cases"])
        if args.replay or args.comparisons:
            raw = (HERE / "samples.json").read_bytes()
            saved = json.loads(raw)
            if any(saved[k] != v for k, v in report.items()):
                raise ValueError("build or outputs differ from archive")
        if args.replay:
            check()
            print(f"Replayed {len(expected)} matching cases and one known discrepancy on all four images.")
        else:
            if args.comparisons:
                measure(work, tools, args.core, report, expected, COMPARISONS, SECOND_SEED)
                report["samples_sha256"] = sha(raw)
                for key in ("build", "cases", "optional"):
                    del report[key]
            else:
                measure(work, tools, args.core, report, expected, TIMED, SEED)
            print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
