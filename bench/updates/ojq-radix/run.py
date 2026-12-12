"""Check or reproduce the compact scalar ordering study from pinned local inputs."""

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
prior = import_module("bench.updates.ojq-order2.run")
sha = run.selfhost.sha
SEED = 97031
LABELS = {
    "ids": "Eight-digit IDs", "scores": "Scores 0–49, `unique`",
    "wide": "Signed integers up to 21 digits", "prices": "Prices in hundredths",
    "paths": "API paths", "hashes": "32-digit hex strings", "large": "One array of 20,000 IDs",
    "exponents": "Scientific notation", "precision": "Close decimals, `unique`",
    "entries": "Events, `sort_by(.time)`", "stable": "Reversed events with ties",
    "projection": "Packed projection", "equality": "Structural equality",
}


def schedule(rows, rounds):
    rng = random.Random(SEED)
    for i in range(rounds + run.WARMUPS):
        for name in rng.sample(list(rows), len(rows)):
            groups = [rng.sample(run.SIDES, 2), ["jq"], ["bjq"]]
            rng.shuffle(groups)
            phase = "warmups_ns" if i < run.WARMUPS else "samples_ns"
            yield name, phase, [label for group in groups for label in group]


def summaries(samples):
    ms = {label: [[t[label] / 1e6] for t in samples] for label in samples[0]}
    result = {"median_ms": {k: median(t[0] for t in v) for k, v in ms.items()}}
    for side in run.SIDES:
        for peer in ("before", "jq", "bjq"):
            if side != peer:
                result[side + "_minus_" + peer] = run.gaps.paired_wall(ms[side], ms[peer])
    return result


def gap(pairs):
    lo, hi = pairs["interval_95_ms"]
    return f"{pairs['median_ms']:+.3f} [{lo:+.3f}, {hi:+.3f}]"


def tables(rows):
    yield "| Input | Before | After | Saved | After − before [95% interval] | Wins |"
    yield "|---|---:|---:|---:|---:|---:|"
    for name, label in LABELS.items():
        m, p = rows[name]["median_ms"], rows[name]["after_minus_before"]
        saving = (1 - m["after"] / m["before"]) * 100
        percent = f"{saving:+.3f}" if abs(saving) < 0.01 else f"{saving:+.2f}"
        yield (f"| {label} | {m['before']:.3f} | {m['after']:.3f} | {percent}% | "
               f"{gap(p)} | {p['wins']} |")
    yield ""
    yield "| Input | jq | After − jq [95% interval] | Wins | bjq | After − bjq [95% interval] | Wins |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for name, label in LABELS.items():
        row = rows[name]
        cells = [label]
        for peer in ("jq", "bjq"):
            p = row["after_minus_" + peer]
            cells.extend([f"{row['median_ms'][peer]:.3f}", gap(p), str(p["wins"])])
        yield "| " + " | ".join(cells) + " |"


def check(pins):
    raw = (HERE / "samples.json").read_bytes()
    if sha(raw) != pins["samples_sha256"] or sha((HERE / "verify.log").read_bytes()) != pins["verify_sha256"]:
        raise ValueError("saved evidence digest mismatch")
    saved = json.loads(raw)
    build, rows = saved["build"], saved["cases"]
    if (build["baseline"] != pins["before"] or saved["host"]["core"] != 15 or
            build["compiler_sha256"] != pins["compiler_files"]["seeds/oil-linux-x64"] or
            saved["runs"] != 51 or saved["warmups"] != run.WARMUPS or
            saved["random_seed"] != SEED or saved["child_environment"] != run.ENV):
        raise ValueError("unexpected compiler or measurement protocol")
    before, after = (build["sources"][k] for k in run.SIDES)
    if after != {**before, "tools/ojq/main.oil": pins["candidate_files"]["tools/ojq/main.oil"]}:
        raise ValueError("unexpected candidate source change")
    for path, digest in pins["prior_studies"].items():
        if sha((HERE.parent / path).read_bytes()) != digest:
            raise ValueError(f"prior fixture changed at {path}")
    original = json.loads((HERE.parent / "ojq-order2/samples.json").read_bytes())
    for old, new in [("after", "before"), ("after-arm64", "before-arm64"), ("jq", "jq"), ("bjq", "bjq")]:
        if original["build"]["executables"][old] != build["executables"][new]:
            raise ValueError(f"{new}: binary changed since prior study")
    inputs = {}
    for name, args, data in prior.fixtures():
        inputs[name] = data
        row, previous = rows[name], original["cases"][name]
        expected = dict(args=[*args, name + ".jsonl"], input_bytes=len(data), input_sha256=sha(data),
                        output_bytes=previous["output_bytes"], output_sha256=previous["output_sha256"])
        if any(row[k] != v or previous[k] != v for k, v in expected.items()) or row["bjq_skip"] is not None:
            raise ValueError(f"{name}: fixture or oracle changed")
        if len(row["samples_ns"]) != saved["runs"] or len(row["warmups_ns"]) != run.WARMUPS:
            raise ValueError(f"{name}: incorrect trial count")
        if any(row[k] != v for k, v in summaries(row["samples_ns"]).items()):
            raise ValueError(f"{name}: incorrect summary")
    if list(rows) != list(inputs) or set(rows) != set(LABELS):
        raise ValueError("unexpected fixtures or order")
    trials = {(name, phase): iter(row[phase]) for name, row in rows.items()
              for phase in ("warmups_ns", "samples_ns")}
    for name, phase, labels in schedule(rows, saved["runs"]):
        sample = next(trials[name, phase])
        if list(sample) != labels or any(type(n) is not int or n <= 0 for n in sample.values()):
            raise ValueError(f"{name}: invalid sample or execution order")
    if "\n".join(tables(rows)) not in (HERE / "README.md").read_text():
        raise ValueError("README tables differ from samples")
    return saved, inputs


def build(work, pins, info, tools):
    # Keep the compiler and all dependencies fixed. Only main.oil changes in the build.
    root = work / "bootstrap"
    files = {**pins["compiler_files"], **info["sources"]["before"]}
    run.selfhost.archive(work, pins["before"], {"bootstrap/" + p for p in files})
    checks = [line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]
    for name in ("seeds/oil-linux-x64", "seeds/oil-linux-arm64"):
        if [h for h, p in checks if p == name] != [files[name]]:
            raise ValueError(f"compiler checksum mismatch for {name}")
    compiler = root / "seeds/oil-linux-x64"
    compiler.chmod(0o700)
    for side in run.SIDES:
        if side == "after":
            run.selfhost.archive(work, pins["after"], {"bootstrap/" + p for p in pins["candidate_files"]})
            files.update(pins["candidate_files"])
        for path, digest in files.items():
            if sha((root / path).read_bytes()) != digest:
                raise ValueError(f"{side}: archive digest mismatch for {path}")
        for suffix, arch in (("", "linux-x64"), ("-arm64", "linux-arm64")):
            name = side + suffix
            tools[name] = work / name
            subprocess.run([compiler, "build", *info["sources"][side], "-o", tools[name],
                            "--target", arch], cwd=root, env={}, check=True)
            run.check_elf(tools[name].read_bytes(), arch)
    for name, path in tools.items():
        if dict(bytes=path.stat().st_size, sha256=sha(path.read_bytes())) != info["executables"][name]:
            raise ValueError(f"executable mismatch for {name}")


def invoke(work, command, env=run.ENV):
    return subprocess.run(command, cwd=work, stdin=subprocess.DEVNULL, env=env, capture_output=True)


def replay(work, tools, rows, inputs):
    guest = dict(run.ENV)
    if "LD_LIBRARY_PATH" in os.environ:
        guest["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
    expected = {}
    for name, row in rows.items():
        (work / (name + ".jsonl")).write_bytes(inputs[name])
        args = row["args"]
        oracle = invoke(work, [tools["jq"], *args])
        run.validate("ojq", oracle, oracle.stdout)
        if len(oracle.stdout) != row["output_bytes"] or sha(oracle.stdout) != row["output_sha256"]:
            raise ValueError(f"{name}: jq output differs from the recorded oracle")
        expected[name] = oracle.stdout
        for side in run.SIDES:
            native = invoke(work, [tools[side], *args])
            arm = invoke(work, [tools["qemu"], tools[side + "-arm64"], *args], guest)
            run.validate("ojq", native, oracle.stdout)
            run.validate("ojq", arm, oracle.stdout)
        run.validate("ojq", invoke(work, [tools["bjq"], *args]), oracle.stdout)
    return expected


def measure(work, tools, saved, expected, core):
    rows = saved["cases"]
    saved["host"] = run.selfhost.host(core)
    saved["filesystem"] = subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip()
    for row in rows.values():
        row["warmups_ns"], row["samples_ns"] = [], []
    for name, phase, labels in schedule(rows, saved["runs"]):
        row, trial = rows[name], {}
        for label in labels:
            command = [tools[label], *row["args"]]
            start = time.perf_counter_ns()
            result = invoke(work, command)
            trial[label] = time.perf_counter_ns() - start
            run.validate("ojq", result, expected[name])
        row[phase].append(trial)
    for row in rows.values():
        row.update(summaries(row["samples_ns"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="verify saved evidence offline")
    mode.add_argument("--replay", action="store_true", help="also rebuild and check outputs without timing")
    mode.add_argument("--measure", action="store_true", help="also repeat the study and print fresh JSON")
    parser.add_argument("--core", type=int, default=15)
    parser.add_argument("--blood-dir", type=Path)
    parser.add_argument("--qemu", type=Path, default=os.getenv("QEMU_AARCH64"))
    args = parser.parse_args()
    pins = json.loads((HERE / "manifest.json").read_bytes())
    saved, inputs = check(pins)
    if args.check:
        print("Verified 13 fixtures, execution order, paired statistics and both tables.")
        return
    if not args.qemu or not args.blood_dir or not shutil.which("jq"):
        parser.error("supply jq on PATH, --blood-dir and QEMU_AARCH64 or --qemu")
    tools = {"jq": Path(shutil.which("jq")).resolve(), "bjq": (args.blood_dir / "bjq").resolve(),
             "qemu": args.qemu.resolve()}
    if args.measure:
        os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        build(work, pins, saved["build"], tools)
        expected = replay(work, tools, saved["cases"], inputs)
        if args.measure:
            saved["build"]["candidate"] = pins["after"]
            measure(work, tools, saved, expected, args.core)
            print(json.dumps(saved, indent=2, allow_nan=False))
        else:
            print("Verified all pinned executables and replayed all 13 files on x64 and ARM64.")


if __name__ == "__main__":
    main()
