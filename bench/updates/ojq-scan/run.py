"""Verify or rerun the freestanding ojq scanner comparison on Linux."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import random
import shutil
from statistics import median
import tempfile

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
prior = import_module("bench.updates.ojq-compare.run")
radix = prior.radix
sha = run.selfhost.sha
EXTRA = ("decimalpairs", "textpairs", "escpairs", "boolpairs", "longpairs", "numbers", "csv", "whitespace")


def fixtures():
    yield from prior.fixtures()
    rng = random.Random(30242)

    def dump(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()

    def pairs(value):
        return (b"[" + value() + b"," + value() + b"]" for _ in range(12_000))

    def decimal():
        return b"%d.%05de%+d" % (rng.randrange(-20, 20), rng.randrange(100_000), rng.randrange(-7, 10))

    def jobs():
        for i in range(5_000):
            job = {"id": i, "user": f"user{i % 83}"}
            yield dump({"job": job, "latency": rng.randrange(600), "state": "done"})

    escaped = ("🍎\0\"a", "🫚", "水\\", "a\r\nb", "\t\t\t")
    prefix = "a" * 1024
    # Consume each generator in turn so that all draws use one reproducible stream.
    for name, query, rows in (
        ("decimalpairs", ".[0] >= .[1]", pairs(decimal)),
        ("textpairs", ".[0] < .[1]", pairs(lambda: dump(f"service-{rng.randrange(90_000)}"))),
        ("escpairs", ".[0] != .[1]", pairs(lambda: dump(rng.choice(escaped)))),
        ("boolpairs", ".[0] == .[1]", pairs(lambda: rng.choice((b"true", b"false", b"null")))),
        ("longpairs", ".[0] >= .[1]", (dump([prefix + "xx", prefix + "yy"]) for _ in range(500))),
        ("numbers", "map(. > 40) | length",
         (dump([rng.randrange(-2000, 2000) for _ in range(128)]) for _ in range(100))),
        ("csv", "[.job.id,.job.user,.latency,.state] | @csv", jobs()),
        ("whitespace", ".[0] == .[1]", (b"[ \t123.00 ,\r\n   123 ]" for _ in range(12_000))),
    ):
        yield name, ["-c", query, name + ".jsonl"], b"".join(row + b"\n" for row in rows)


def tables(rows):
    groups = {
        "Scanner inputs": EXTRA, "Direct comparisons": prior.DIRECT,
        "Earlier controls": prior.CONTROLS, "Ordering": prior.ORDERING,
    }
    order = tuple(name for group in groups.values() for name in group)
    yield "| Cases | Pairs | After vs before | Before vs jq | After vs jq | Before vs bjq | After vs bjq |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for label, names in (*groups.items(), ("All", order)):
        totals = [label, str(len(names) * prior.RUNS)]
        for key in ("after_minus_before", "before_minus_jq", "after_minus_jq",
                    "before_minus_bjq", "after_minus_bjq"):
            totals.append(str(sum(rows[name][key]["wins"] for name in names)))
        yield "| " + " | ".join(totals) + " |"
    yield ""
    yield "| Case | Before | After | Saved | After − before [95% interval] | Wins |"
    yield "|---|---:|---:|---:|---:|---:|"
    for name in order:
        m, gap = rows[name]["median_ms"], rows[name]["after_minus_before"]
        saving = (1 - m["after"] / m["before"]) * 100
        yield (f"| `{name}` | {m['before']:.3f} | {m['after']:.3f} | {saving:+.2f}% | "
               f"{prior.difference(gap)} | {gap['wins']} |")
    yield ""
    yield "| Case | jq | After − jq [95% interval] | Wins | bjq | After − bjq [95% interval] | Wins |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for name in order:
        row = rows[name]
        cells = [f"`{name}`"]
        for peer in ("jq", "bjq"):
            gap = row["after_minus_" + peer]
            cells.extend([f"{row['median_ms'][peer]:.3f}", prior.difference(gap), str(gap["wins"])])
        yield "| " + " | ".join(cells) + " |"


def check_build(pins, build, earlier):
    if (build["baseline"] != pins["before"] or build["candidate"] != pins["after"] or
            build["compiler_sha256"] != pins["compiler_files"]["seeds/oil-linux-x64"] or
            build["compiler_sha256"] != earlier["compiler_sha256"]):
        raise ValueError("source or compiler revision mismatch")
    baseline = earlier["sources"]["after"]
    updated = dict(baseline)
    for name in ("scan", "output", "main"):
        source = f"tools/ojq/{name}.oil"
        updated[source] = pins["candidate_files"][source]
    if build["sources"] != {"before": baseline, "after": updated}:
        raise ValueError("unexpected scanner source change")
    for old, new in (("after", "before"), ("after-arm64", "before-arm64"),
                     ("jq", "jq"), ("bjq", "bjq"), ("qemu", "qemu")):
        if earlier["executables"][old] != build["executables"][new]:
            raise ValueError(f"{new}: binary changed since the comparison study")
    if build["executables"]["bjq"]["sha256"] != run.blood_hashes()["bjq"]:
        raise ValueError("bjq differs from the pinned Blood binary")


def csv_pilots(pins, saved):
    """Check two earlier CPU 11 CSV trials independently of the four-way run."""
    raw = (HERE / "csv-pilots.json").read_bytes()
    if sha(raw) != pins["csv_pilots_sha256"]:
        raise ValueError("CSV pilot digest mismatch")
    pilots = json.loads(raw)
    images = saved["build"]["executables"]
    digests = {old + suffix: images[new + suffix]["sha256"]
               for old, new in (("old", "before"), ("final", "after"))
               for suffix in ("", "-arm64")}
    if pilots["meta"] != {"cpu": 11, "rounds": 21, "warmups": 3, "sha256": digests}:
        raise ValueError("unexpected CSV pilot protocol or builds")
    yield "| CPU 11 pilot | Before | After | Increase | After − before [95% interval] | Wins |"
    yield "|---|---:|---:|---:|---:|---:|"
    main = saved["cases"]["csv"]
    for key, label in (("suite", "Among 35 cases"), ("isolated", "CSV alone")):
        order, row = pilots[key]["order"], pilots[key]["csv"]
        expected = list(saved["cases"]) if key == "suite" else ["csv"]
        if (sorted(order) != sorted(expected) or row["args"] != main["args"] or
                row["input_sha256"] != main["input_sha256"] or
                row["stdout_sha256"] != main["output_sha256"]):
            raise ValueError(f"{key}: CSV case mismatch")
        rng = random.Random(pilots["seed"])
        schedule = []
        for _ in range(24):
            for name in rng.sample(order, len(order)):
                pair = rng.sample(["old", "final"], 2)
                if name == "csv":
                    schedule.append(pair)
        samples = row["samples_ns"]
        raw_trials = row["warmups_ns"] + samples
        if (len(samples) != 21 or [list(t) for t in raw_trials] != schedule or
                any(type(t) is not int or t <= 0 for trial in raw_trials for t in trial.values())):
            raise ValueError(f"{key}: invalid CSV pilot samples")
        ms = {k: [[t[k] / 1e6] for t in samples] for k in ("old", "final")}
        before, after = (median(t[0] for t in times) for times in ms.values())
        gap = run.gaps.paired_wall(ms["final"], ms["old"])
        yield (f"| {label} | {before:.3f} | {after:.3f} | {(after / before - 1) * 100:+.2f}% | "
               f"{prior.difference(gap)} | {gap['wins']} |")


def check(pins):
    raw = (HERE / "samples.json").read_bytes()
    if sha(raw) != pins["samples_sha256"]:
        raise ValueError("samples digest mismatch")
    for path, digest in pins["prior_studies"].items():
        if sha((HERE.parent / path).read_bytes()) != digest:
            raise ValueError(f"earlier study changed at {path}")
    saved = json.loads(raw)
    previous = json.loads((prior.HERE / "samples.json").read_bytes())
    check_build(pins, saved["build"], previous["build"])
    for key in ("runs", "warmups", "random_seed", "clock", "filesystem", "child_environment"):
        if saved[key] != previous[key]:
            raise ValueError(f"{key} differs from comparison study")
    if (saved["runs"] != prior.RUNS or saved["warmups"] != run.WARMUPS or
            saved["host"]["core"] != 15 or saved["random_seed"] != radix.SEED or
            saved["child_environment"] != run.ENV):
        raise ValueError("unexpected protocol")

    rows, inputs = saved["cases"], {}
    if list(rows) != [*previous["cases"], *EXTRA]:
        raise ValueError("unexpected fixtures or order")
    for name, args, data in fixtures():
        inputs[name] = data
        row = rows[name]
        if (row["args"] != args or row["input_bytes"] != len(data) or
                row["input_sha256"] != sha(data) or row["bjq_skip"] is not None):
            raise ValueError(f"{name}: incorrect input, arguments or exclusions")
        if name in previous["cases"]:
            old = previous["cases"][name]
            for key in ("args", "input_bytes", "input_sha256", "output_bytes", "output_sha256"):
                if row[key] != old[key]:
                    raise ValueError(f"{name}: {key} differs from prior study")
        if len(row["samples_ns"]) != saved["runs"] or len(row["warmups_ns"]) != run.WARMUPS:
            raise ValueError(f"{name}: incorrect trial count")
        if any(row[k] != v for k, v in radix.summaries(row["samples_ns"]).items()):
            raise ValueError(f"{name}: incorrect summary")
    if list(inputs) != list(rows):
        raise ValueError("fixture generator changed")
    trials = {(name, phase): iter(row[phase]) for name, row in rows.items()
              for phase in ("warmups_ns", "samples_ns")}
    for name, phase, labels in radix.schedule(rows, saved["runs"]):
        sample = next(trials[name, phase])
        if list(sample) != labels or any(type(t) is not int or t <= 0 for t in sample.values()):
            raise ValueError(f"{name}: invalid sample or execution order")
    readme = (HERE / "README.md").read_text()
    if "\n".join(tables(rows)) not in readme or "\n".join(csv_pilots(pins, saved)) not in readme:
        raise ValueError("README tables differ from raw samples")
    return saved, inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="verify archived measurements offline")
    mode.add_argument("--replay", action="store_true", help="rebuild and replay without timing")
    mode.add_argument("--measure", action="store_true", help="also time native builds and print fresh JSON")
    parser.add_argument("--core", type=int, default=15)
    parser.add_argument("--blood-dir", type=Path)
    parser.add_argument("--qemu", type=Path, default=os.getenv("QEMU_AARCH64"))
    args = parser.parse_args()
    pins = json.loads((HERE / "manifest.json").read_bytes())
    saved, inputs = check(pins)
    if args.check:
        print("Verified 35 cases, two CSV pilots, execution order, paired statistics and tables.")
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
            print("All 35 cases matched jq on both Linux targets and bjq on x64.")


if __name__ == "__main__":
    main()
