"""Check, replay or remeasure the static comparison study for freestanding ojq."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import random
import shutil
import tempfile

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
radix = import_module("bench.updates.ojq-radix.run")
sha = run.selfhost.sha
RUNS = 31


def fixtures():
    # Reuse the previous ordering study and its mixed structural comparisons.
    prior = {name: (flags, data) for name, flags, data in radix.prior.fixtures()}
    for name, (flags, data) in prior.items():
        yield name, [*flags, name + ".jsonl"], data

    rng = random.Random(721105)
    records = []
    for i in range(16_000):
        actual = rng.randrange(400)
        goal = rng.choice((actual, rng.randrange(400)))
        records.append({"actual": actual, "goal": goal, "region": f"r{i % 20}"})

    def render(rows):
        return b"".join(json.dumps(r, separators=(",", ":")).encode() + b"\n" for r in rows)

    lines = render(records)
    batches = render(records[i:i + 160] for i in range(0, len(records), 160))
    nested = render({"metrics": {"actual": r["actual"]}, "target": r["goal"]} for r in records)
    joined = render([r["actual"], r["goal"]] for r in records)
    for name, query, data in (
        ("fields", ".actual >= .goal", lines),
        ("threshold", ".actual < 100", lines),
        ("diff", "map(.goal != .actual)", batches),
        ("match", "map(select(.goal == .actual)) | length", batches),
        ("nested", ".metrics.actual <= .target", nested),
        ("joined", ".[1] == .[0]", joined),
        ("control", ".actual + .goal", lines),
        ("multikey", ".actual == (.goal, 0)", lines),
        ("iterator", ".[] | select(.actual > .goal) | .region", batches),
    ):
        yield name, ["-c", query, name + ".jsonl"], data
    for name, query in (
        ("identity", "."), ("literal", "true"), ("self", ". == ."),
        ("length", "length"), ("first", ".[0]"),
    ):
        yield name, ["-c", query, "equality.jsonl"], prior["equality"][1]


DIRECT = ("equality", "fields", "threshold", "diff", "match", "nested", "joined", "iterator", "self")
CONTROLS = ("control", "multikey", "identity", "literal", "length", "first", "projection")
ORDERING = tuple(k for k in radix.LABELS if k not in DIRECT + CONTROLS)


def difference(gap):
    lo, hi = gap["interval_95_ms"]
    value = gap["median_ms"]
    digits = 6 if abs(value) < .0005 else 3
    return f"{value:+.{digits}f} [{lo:+.3f}, {hi:+.3f}]"


def tables(rows):
    order = DIRECT + CONTROLS + ORDERING
    yield "| Case | Before | After | Saved | After − before [95% interval] | Wins |"
    yield "|---|---:|---:|---:|---:|---:|"
    for name in order:
        row = rows[name]
        m, gap = row["median_ms"], row["after_minus_before"]
        saving = (1 - m["after"] / m["before"]) * 100
        yield (f"| `{name}` | {m['before']:.3f} | {m['after']:.3f} | {saving:+.2f}% | "
               f"{difference(gap)} | {gap['wins']} |")
    yield ""
    yield "| Case | jq | After − jq [95% interval] | Wins | bjq | After − bjq [95% interval] | Wins |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for name in order:
        row = rows[name]
        cells = [f"`{name}`"]
        for peer in ("jq", "bjq"):
            gap = row["after_minus_" + peer]
            cells.extend([f"{row['median_ms'][peer]:.3f}", difference(gap), str(gap["wins"])])
        yield "| " + " | ".join(cells) + " |"


def check(pins):
    raw = (HERE / "samples.json").read_bytes()
    if sha(raw) != pins["samples_sha256"]:
        raise ValueError("samples digest mismatch")
    for path, digest in pins["prior_studies"].items():
        if sha((HERE.parent / path).read_bytes()) != digest:
            raise ValueError(f"earlier study changed at {path}")

    saved = json.loads(raw)
    build, rows = saved["build"], saved["cases"]
    prior = json.loads((HERE.parent / "ojq-radix/samples.json").read_bytes())
    if (build["baseline"] != pins["before"] or build["candidate"] != pins["after"] or
            build["compiler_sha256"] != pins["compiler_files"]["seeds/oil-linux-x64"]):
        raise ValueError("source or compiler revision mismatch")
    baseline = prior["build"]["sources"]["after"]
    key = "tools/ojq/expression.oil"
    if build["sources"] != {"before": baseline, "after": {**baseline, key: pins["candidate_files"][key]}}:
        raise ValueError("unexpected source change")
    for previous, current in (("after", "before"), ("after-arm64", "before-arm64"),
                              ("jq", "jq"), ("bjq", "bjq"), ("qemu", "qemu")):
        if prior["build"]["executables"][previous] != build["executables"][current]:
            raise ValueError(f"{current}: binary changed since the ordering study")
    if build["executables"]["bjq"]["sha256"] != run.blood_hashes()["bjq"]:
        raise ValueError("bjq differs from the pinned Blood binary")
    if (saved["runs"] != RUNS or saved["warmups"] != run.WARMUPS or saved["host"]["core"] != 15 or
            saved["clock"] != "perf_counter_ns" or saved["random_seed"] != radix.SEED or
            saved["filesystem"] != "btrfs" or saved["child_environment"] != run.ENV):
        raise ValueError("unexpected measurement protocol")

    inputs = {}
    for name, args, data in fixtures():
        row = rows[name]
        inputs[name] = data
        if (row["args"] != args or row["input_bytes"] != len(data) or
                row["input_sha256"] != sha(data) or row["bjq_skip"] is not None):
            raise ValueError(f"{name}: incorrect input, arguments or exclusions")
        if name in prior["cases"]:
            old = prior["cases"][name]
            for key in ("args", "input_sha256", "input_bytes", "output_sha256", "output_bytes"):
                if old[key] != row[key]:
                    raise ValueError(f"{name}: {key} changed since the ordering study")
        if len(row["samples_ns"]) != RUNS or len(row["warmups_ns"]) != run.WARMUPS:
            raise ValueError(f"{name}: unexpected trial count")
        if any(row[k] != v for k, v in radix.summaries(row["samples_ns"]).items()):
            raise ValueError(f"{name}: incorrect summary")
    if list(rows) != list(inputs) or set(rows) != set(DIRECT + CONTROLS + ORDERING):
        raise ValueError("unexpected fixtures or order")

    trials = {(name, phase): iter(row[phase]) for name, row in rows.items()
              for phase in ("warmups_ns", "samples_ns")}
    for name, phase, labels in radix.schedule(rows, RUNS):
        sample = next(trials[name, phase])
        if list(sample) != labels or any(type(t) is not int or t <= 0 for t in sample.values()):
            raise ValueError(f"{name}: invalid sample or execution order")
    if "\n".join(tables(rows)) not in (HERE / "README.md").read_text():
        raise ValueError("README tables differ from the raw samples")
    return saved, inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="verify archived measurements offline")
    mode.add_argument("--replay", action="store_true", help="rebuild and replay all filters without timing")
    mode.add_argument("--measure", action="store_true", help="also time native builds and print fresh JSON")
    parser.add_argument("--core", type=int, default=15)
    parser.add_argument("--blood-dir", type=Path)
    parser.add_argument("--qemu", type=Path, default=os.getenv("QEMU_AARCH64"))
    args = parser.parse_args()
    pins = json.loads((HERE / "manifest.json").read_bytes())
    saved, inputs = check(pins)
    if args.check:
        print("Verified 27 cases, execution order, paired statistics and both tables.")
        return
    if not args.qemu or not args.blood_dir or not shutil.which("jq"):
        parser.error("supply jq on PATH, --blood-dir and QEMU_AARCH64 or --qemu")
    tools = {"jq": Path(shutil.which("jq")).resolve(), "bjq": (args.blood_dir / "bjq").resolve(),
             "qemu": args.qemu.resolve()}
    if args.measure:
        os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        radix.build(work, pins, saved["build"], tools)
        expected = radix.replay(work, tools, saved["cases"], inputs)
        if args.measure:
            radix.measure(work, tools, saved, expected, args.core)
            print(json.dumps(saved, indent=2, allow_nan=False))
        else:
            print("All 27 cases matched jq on both Linux targets and bjq on x64.")


if __name__ == "__main__":
    main()
