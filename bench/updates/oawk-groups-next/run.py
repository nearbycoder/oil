"""Check, replay or time the grouped regex change with both awk peers."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
prior = import_module("bench.updates.oawk-numeric-next.run")
starts = prior.starts
lookup = starts.lookup
sha = run.selfhost.sha
CORE, ROUNDS = 13, 51


def study(manifest, inputs):
    """Regenerate the workload descriptions and pin outputs separately from timings."""
    raw = (prior.HERE / "samples.json").read_bytes()
    if sha(raw) != prior.SAMPLES_SHA256:
        raise ValueError("earlier study digest mismatch")
    original = json.loads(raw)
    archives = manifest["archives"]
    for side in run.SIDES:
        sources = {"bootstrap/" + name: original["sources"][side][name] for name in prior.SOURCES}
        if archives[side]["sha256"] != sources:
            raise ValueError(f"{side}: source pins differ from the profiled implementation")
    for label in (*run.SIDES, "before-arm64", "after-arm64", "gawk"):
        if manifest["build"][label] != original["build"][label]:
            raise ValueError(f"{label}: executable differs from the profiled study")
    if manifest["build"]["bawk"]["sha256"] != run.blood_hashes()["bawk"]:
        raise ValueError("unexpected Blood executable")
    if list(inputs) != list(original["cases"]) or len(inputs) != 12:
        raise ValueError("unexpected workloads or case order")
    rows = {}
    for name, (flags, data) in inputs.items():
        row = rows[name] = prior.fixture_info(flags, data)
        old = original["cases"][name]
        if any(old[k] != v for k, v in row.items()):
            raise ValueError(f"{name}: input or arguments changed")
        row["expected"] = old["expected"]
    # Replay requires this exact result. A new mismatch in any other case fails the run.
    rows["case"]["bawk_skip"] = dict(status=0, stdout="0\n", stderr="")
    return dict(revisions={k: v["revision"] for k, v in archives.items()},
                compiler_sha256=archives["compiler"]["sha256"]["bootstrap/" + prior.SEED],
                build=manifest["build"], seed=run.SEED, env=run.ENV, warmups=run.WARMUPS,
                runs=ROUNDS, cases=rows)


def check(manifest, expected):
    raw = (HERE / "samples.json").read_bytes()
    if sha(raw) != manifest["samples_sha256"]:
        raise ValueError("saved sample digest mismatch")
    saved = json.loads(raw)
    rows = saved["cases"]
    if list(rows) != list(expected["cases"]):
        raise ValueError("unexpected case order")
    for key, value in dict(expected, core=CORE, filesystem="btrfs").items():
        if key != "cases" and saved[key] != value:
            raise ValueError(f"unexpected {key}")
    trials = {}
    for name, row in rows.items():
        for phase, count in (("warmups_ns", run.WARMUPS), ("samples_ns", ROUNDS)):
            if len(row[phase]) != count:
                raise ValueError(f"{name}: incorrect {phase} count")
            trials[name, phase] = iter(row[phase])
        if row != dict(expected["cases"][name], warmups_ns=row["warmups_ns"],
                       samples_ns=row["samples_ns"], **lookup.statistics(row["samples_ns"])):
            raise ValueError(f"{name}: input, reference, exclusion or summary mismatch")
    for name, phase, order in lookup.schedule(rows, ROUNDS):
        trial = next(trials[name, phase])
        if list(trial) != order or any(type(t) is not int or t <= 0 for t in trial.values()):
            raise ValueError(f"{name}: invalid execution order or timing")
    readme = (HERE / "README.md").read_text()
    for table in (lookup.table(rows), starts.binary_table(saved["build"])):
        if "\n".join(table) not in readme:
            raise ValueError("README table differs from saved results")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="check saved results offline")
    mode.add_argument("--replay", action="store_true", help="rebuild and check all six executables")
    mode.add_argument("--measure", action="store_true", help="replay and emit a fresh sample")
    parser.add_argument("--core", type=int, default=CORE, help="logical CPU for measurement")
    parser.add_argument("--bawk", type=Path, default=shutil.which("bawk"))
    args = parser.parse_args()
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    inputs = {name: (flags, data) for name, flags, data in prior.fixtures()}
    result = study(manifest, inputs)
    if args.check:
        check(manifest, result)
        print("Verified all 12 fixtures, references, exclusion, schedules, statistics and tables.")
        return
    emulator = os.environ.get("QEMU_AARCH64")
    if not emulator or not args.bawk or not shutil.which("gawk"):
        parser.error("set QEMU_AARCH64 and provide the pinned bawk and gawk executables")
    if run.resolve(result["revisions"]["after"] + "^") != result["revisions"]["before"]:
        raise ValueError("baseline is not the immediate parent")
    if args.measure:
        os.sched_setaffinity(0, {args.core})
    out = run.selfhost.ROOT / "out"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        tools = starts.build(work, manifest, result, args.bawk)
        starts.replay(work, tools, result["cases"], inputs, emulator)
        if args.replay:
            print("Verified all six binaries and replayed 12 cases, including the bawk mismatch.")
            return
        result.update(run.selfhost.host(args.core))
        result["filesystem"] = subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip()
        result["versions"] = {
            label: subprocess.check_output([tools[label], "--version"], env=run.ENV,
                                           text=True).splitlines()[0]
            for label in ("gawk", "bawk")
        }
        result["versions"]["qemu"] = subprocess.check_output(
            [emulator, "--version"], text=True).splitlines()[0]
        lookup.measure(work, tools, result)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
