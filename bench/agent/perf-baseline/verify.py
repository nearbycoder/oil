#!/usr/bin/env python3
"""Audit the v0.2.0 command comparison or replay its correctness checks offline."""

import argparse
from collections import Counter
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(HERE.parents[2]))

PASSES = "bench.agent.commands-passes"
replay = import_module(PASSES + ".replay")
controls = import_module(PASSES + ".controls")
orders = import_module(PASSES + ".orders")
normalize = import_module("bench.agent.commands-options.inside").normalize
study, lab = replay.study, replay.lab
expect, sha = lab.expect, lab.suite.sha

TAG = "v0.2.0"
TAGGED = "7f8c078f3cdfca4fc3184e1ba5fbecab2998840d"
MEASURED = "3e9796e37955422a35ff152e64a4d6b8193d4d08"
ARCHIVE = HERE.parent / "commands-passes" / TAG
# Pin the manifests independently of the files they cover.
CAMPAIGNS = {
    "nine": (360, replay.protocol, "d7cf1940feeb309560b6c5783e135bf5dce6f7a1c00de349694b4783f1b6d2c3"),
    "streams": (36, controls.stream_protocol, "32dc4500ff2a8f7438aa413120c3aecbedac2d342b65ce5b4d1acec64f2e1297"),
}


def read_json(path):
    return json.loads(path.read_bytes(), object_pairs_hook=study.compare.unique_keys)


def check_files(directory, digest):
    manifest = (directory / "SHA256SUMS").read_bytes()
    expect(sha(manifest), digest, f"{directory.name}/SHA256SUMS")
    files = {name: sha((directory / name).read_bytes())
             for name in ("pins.json", "run-1.json", "run-2.json")}
    if manifest != "".join(f"{value}  {name}\n" for name, value in files.items()).encode():
        raise ValueError(f"{directory.name} release checksum mismatch")
    return files


def summarize(record, tasks):
    # Include both warmups in the order fingerprint, exclude them from the pairs.
    schedule = [[trial[:2] for trial in row["trials"]] for row in record["rounds"]]
    totals, required, other = Counter(), Counter(), Counter()
    for task, trials in tasks.items():
        for side in "BN":
            row = study.paired(trials, side)  # Also checks all six orders in every block.
            totals.update({k: row[k] for k in ("wins", "ties", "losses")})
            outcomes = required if task in replay.FOCUS else other
            outcomes[replay.verdict(row["interval"])] += 1
    return dict(seed=record["seed"], order_sha256=sha(json.dumps(schedule, separators=(",", ":")).encode()),
                measured_launches=sum(len(trials) * 3 for trials in tasks.values()),
                parity_checks=sum(len(sides) for key in ("preflight", "postflight")
                                  for sides in record[key].values()),
                pairs=totals, required_intervals=required, control_intervals=other)


def audit(root=ARCHIVE):
    campaigns, cases, inputs, previous_end = {}, {}, {}, 0
    for group, (rounds, protocol, digest) in CAMPAIGNS.items():
        directory = root / group
        files = check_files(directory, digest)
        pins = read_json(directory / "pins.json")
        with protocol(pins, MEASURED, rounds) as plan:
            records = study.read(directory)
            samples = study.verify(records)  # Checks exact seeded order, plan, samples and parity.
        if records[0]["rounds"][0]["unix_ns"] <= previous_end:
            raise ValueError("overlapping campaigns")
        previous_end = records[-1]["end"]["unix_ns"]
        if group == "nine":
            primary, build_pins = plan, pins
        else:
            expect(pins, dict(build_pins, rounds=rounds), "shared pins")
            for key in ("build", "strict", "sources", "images", "versions"):
                expect(plan[key], primary[key], key)
        for name, item in plan["inputs"].items():
            expect(item, inputs.setdefault(name, item), name)
        if cases.keys() & plan["cases"].keys():
            raise ValueError("repeated workload")
        cases.update(plan["cases"])
        runs = [summarize(record, tasks) for record, tasks in zip(records, samples, strict=True)]
        files["results.md"] = sha((directory / "results.md").read_bytes())
        campaigns[group] = dict(sha256=files, warmups=plan["warmups"], rounds=rounds, runs=runs)
        if group == "nine":
            files["orders.md"] = sha((directory / "orders.md").read_bytes())
            splits = {"earlier": Counter(), "later": Counter()}
            for _run, task, _side, earlier, *_stats, interval in orders.order_rows(samples):
                if task in ("usage", "apparent"):
                    splits["earlier" if earlier else "later"][replay.verdict(interval)] += 1
            campaigns[group]["disk_intervals"] = splits
    return campaigns, build_pins, dict(primary, cases=cases, inputs=inputs)


def check_output(task, side, proc, expected):
    if proc.returncode or proc.stderr:
        raise ValueError(f"{task}/{side} exit {proc.returncode}, stderr {proc.stderr[:120]!r}")
    result = normalize(task, proc.stdout)
    if result != expected:
        raise ValueError(f"{task}/{side} stdout mismatch, got {lab.identity(result)}")
    return proc.returncode


def parity(directory, cases):
    results = {}
    for task, case in cases.items():
        expected = (directory / f"{task}.expected").read_bytes()
        source = directory / case["stdin"] if case["stdin"] else Path(os.devnull)
        exits = {}
        for side, command in case["commands"].items():
            prefix = lab.walk.jail(directory, directory / Path(command[0]).name)
            with source.open("rb") as stdin:
                proc = subprocess.run([*prefix, *command], stdin=stdin, capture_output=True, timeout=60)
            exits[side] = check_output(task, side, proc, expected)
        results[task] = dict(stdin=case["stdin"], stdout=lab.identity(expected), exits=exits)
    return results


def check_tag():
    revision = subprocess.check_output(
        ["git", "--no-replace-objects", "rev-parse", "--verify", "refs/tags/" + TAG + "^{commit}"],
        cwd=lab.suite.ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, text=True).strip()
    expect(revision, TAGGED, TAG)


def stage_peers(directory, blood, plan):
    # The release stager hashes all 15 images and checks native --version lines.
    lab.stage_peers(directory, blood, plan)
    for name in lab.suite.PINS:
        proc = subprocess.run([directory / name, "--version"], capture_output=True,
                              stdin=subprocess.DEVNULL, check=True, timeout=10)
        expect(proc.stdout.decode().splitlines(), [f"{name} {plan['versions'][name]}"], f"{name} version")


def reproduce(pins, plan, blood):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("replay requires Linux x64")
    check_tag()
    # Only the commit changes. Keep the measured seed, compiler, sources and images.
    tagged = dict(pins, build=dict(pins["build"], revision=TAGGED))
    with TemporaryDirectory(prefix="oil-perf-baseline-") as tmp:
        work = Path(tmp)
        directory, default = work / "lab", work / "default"
        directory.mkdir()
        default.mkdir()
        with replay.protocol(tagged, TAGGED, pins["rounds"]) as build_plan:
            lab.build(work, default, build_plan)
        for name in pins["images"]:
            (directory / name).hardlink_to(work / (name + "-strict"))
        stage_peers(directory, blood, plan)
        lab.fixtures(directory, plan)
        results = parity(directory, plan["cases"])
        expect(lab.walk.tree_identity(directory / "tree"), plan["inputs"]["tree"], "tree after replay")
        return results


def report(blood=None):
    campaigns, pins, plan = audit()
    results = {task: dict(stdin=case["stdin"], stdout=case["stdout"], exits=dict.fromkeys("OBN", 0))
               for task, case in plan["cases"].items()}
    if blood is not None:
        fresh = reproduce(pins, plan, blood)
        expect(fresh, results, "untimed results")
        results = fresh
    return dict(schema="oil.perf-baseline.v1", tag=TAG, tagged_commit=TAGGED, measured=plan["build"],
                strict=plan["strict"], campaigns=campaigns, images=plan["images"],
                peer_versions={name: plan["versions"][name] for name in plan["images"]
                               if name not in plan["sources"]},
                inputs=plan["inputs"], untimed=dict(stderr_bytes=0, cases=results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", metavar="BLOOD_DIR", type=Path,
                        help="also rebuild the tag, run all peers and print the verified JSON report")
    args = parser.parse_args()
    try:
        result = report(args.replay)
        expect(result, read_json(HERE / "evidence.json"), "PERF-1 evidence")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"PERF-1 failed: {exc}\n")
    if args.replay is None:
        print("PERF-1 archives and saved evidence verified. No benchmark programs executed.")
    else:
        print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
