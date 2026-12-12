"""Validate both literal-alternative studies, replay them, or collect a fresh run."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
import tempfile

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
starts = import_module("bench.updates.oawk-starts.run")
lookup = starts.lookup
REPEAT = (
    "records", "long", "grouped", "field", "unfiltered", "packed", "many_keys", "nested",
    "delimited", "wide", "value_decimal", "length_64_use_1", "mixed_totals", "branches_totals",
    "shared_totals", "branches",
)


def check_run(folder, manifest, prior, names, readme):
    raw = (folder / "samples.json").read_bytes()
    if starts.sha(raw) != manifest["samples_sha256"]:
        raise ValueError(f"{folder.name}: sample digest mismatch")
    saved = json.loads(raw)
    if saved["revision"] != manifest["measured_checkout"]:
        raise ValueError("unexpected measured checkout")
    for key in ("seed", "env", "core", "warmups", "runs"):
        if saved[key] != prior[key]:
            raise ValueError(f"study protocol changed at {key}")
    if saved["build"].keys() != prior["build"].keys():
        raise ValueError("unexpected executable list")
    for label in ("before", "before-arm64", "gawk", "bawk"):
        if saved["build"][label] != prior["build"][label.replace("before", "after")]:
            raise ValueError(f"{label}: binary changed since the regex start study")

    rows = saved["cases"]
    if tuple(rows) != names:
        raise ValueError(f"{folder.name}: unexpected fixtures or order")
    trials = {}
    for name, row in rows.items():
        for phase, count in (("warmups_ns", saved["warmups"]), ("samples_ns", saved["runs"])):
            if len(row[phase]) != count:
                raise ValueError(f"{name}: incorrect {phase} count")
            trials[name, phase] = iter(row[phase])
        # Inherit only the verified fixture, expected stdout and any bawk exclusion.
        old = prior["cases"][name]
        fields = ("args", "records", "input_bytes", "input_sha256", "expected", "bawk_skip")
        expected = {key: old[key] for key in fields if key in old}
        expected.update(warmups_ns=row["warmups_ns"], samples_ns=row["samples_ns"])
        expected.update(lookup.statistics(row["samples_ns"]))
        if row != expected:
            raise ValueError(f"{name}: fixture, output, exclusion or summary mismatch")
    for name, phase, order in lookup.schedule(rows, saved["runs"]):
        sample = next(trials[name, phase])
        if list(sample) != order or any(type(t) is not int or t <= 0 for t in sample.values()):
            raise ValueError(f"{name}: invalid time or execution order")
    if "\n".join(lookup.table(rows)) not in readme:
        raise ValueError(f"{folder.name}: result table mismatch")
    return saved


def check(inputs):
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    repeat = json.loads((HERE / "repeat/manifest.json").read_bytes())
    if repeat != dict(manifest, samples_sha256=repeat["samples_sha256"]):
        raise ValueError("repeat manifest has different source pins or environment")
    for path, digest in manifest["archives"]["before"]["sha256"].items():
        if path.startswith("bench/") and starts.sha((run.selfhost.ROOT / path).read_bytes()) != digest:
            raise ValueError(f"prior fixture changed at {path}")
    prior = starts.check(json.loads((starts.HERE / "manifest.json").read_bytes()), inputs)
    readme = (HERE / "README.md").read_text()
    full = check_run(HERE, manifest, prior, tuple(inputs), readme)
    subset = check_run(HERE / "repeat", repeat, prior, REPEAT, readme)
    if full["build"] != subset["build"] or "\n".join(starts.binary_table(full["build"])) not in readme:
        raise ValueError("executable mismatch between runs or README")
    return manifest, {"full": full, "repeat": subset}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="verify both reports offline")
    mode.add_argument("--replay", action="store_true", help="also rebuild and replay both reports")
    mode.add_argument("--measure", choices=("full", "repeat"), help="replay and time one study")
    parser.add_argument("--bawk", type=Path, default=shutil.which("bawk"))
    parser.add_argument("--core", type=int, default=13, help="logical CPU for --measure")
    args = parser.parse_args()
    inputs = {name: (flags, data) for name, flags, data in starts.fixtures()}
    manifest, studies = check(inputs)
    if args.check:
        print("Verified 50 cases and the separate 16-case repeat, schedules, statistics and tables.")
        return
    emulator = os.environ.get("QEMU_AARCH64")
    if not emulator or not args.bawk or not shutil.which("gawk"):
        parser.error("set QEMU_AARCH64 and supply the matching gawk and bawk executables")
    if args.measure:
        os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        tools = starts.build(work, manifest, studies["full"], args.bawk)
        for key, saved in studies.items():
            if args.measure and key != args.measure:
                continue
            cases = saved["cases"]
            starts.replay(work, tools, cases, {k: inputs[k] for k in cases}, emulator)
            if args.measure:
                saved["core"] = args.core
                del saved["revision"]
                saved["revisions"] = {k: v["revision"] for k, v in manifest["archives"].items()}
                lookup.measure(work, tools, saved)
                print(json.dumps(saved, indent=2))
            else:
                print(f"Replayed {len(cases)} cases with all six pinned binaries.")


if __name__ == "__main__":
    main()
