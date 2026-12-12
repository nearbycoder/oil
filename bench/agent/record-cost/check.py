"""Verify the inputs and schedule and regenerate all paired build results."""
import argparse
import json
import tempfile
from datetime import datetime
from importlib import import_module
from pathlib import Path
from statistics import median

from bench.agent.regression import compare
from . import edges, run

integrated = import_module("bench.agent.integrated-cost.check")
SAVED = Path(__file__).with_name("raw.json")
STAGES = {
    "linux-x64": {"bytes": 246997, "sha256": "6aad05087e7f4f5a438ffa1ee5b521b28905f329d474ed00982285e7c2ac3d0d"},
    "linux-arm64": {"bytes": 270412, "sha256": "99295008f1440d8ef2e921110f87642b662f879f2884820238ee4a7b883785cd"},
}
FIRST_STAGES = {
    "linux-x64": {"bytes": 246885, "sha256": "3ce41b1eb0fa1db7f009a097b864bbccded96caf5d8760bd4318172d2c6ed554"},
    "linux-arm64": {"bytes": 270284, "sha256": "0e23589b8b20c278a1c6748f44e51afdedb0c99d254a539788681face3824afc"},
}
EXTRA_IMAGES = {
    "checked/linux-x64": {"bytes": 91687, "sha256": "9d726c5807bc29ffa5a10fc99e71bddc0b96fa2d5e559db85b95d6885d3ffedd"},
    "checked/linux-arm64": {"bytes": 135704, "sha256": "cf4a3b88f298414a7ba90b2b745bcb9f5161750c8660aeed8f8fd24b85320b55"},
    "updates/linux-x64": {"bytes": 81795, "sha256": "bb640797f997da4b4a9d698f82b11996171f82bc4c534915f4f866264c19e9ad"},
    "updates/linux-arm64": {"bytes": 132808, "sha256": "9d2fa85f01735bccaff363d046bd335e9a53c73af393b7fe29a2b36a8e11621f"},
    "guards/linux-x64": {"bytes": 179278, "sha256": "689620ade2d2d5cfa7484e71bd205a1e18cbb3f58cbf9572bf311961696d7f36"},
    "guards/linux-arm64": {"bytes": 258668, "sha256": "2f49297fd9c0b9695d4d92e99e1156156a7806b8e2e2a00e0aa1fca6e1df0806"},
}


def validate(report, replay):
    if report["content_sha256"] != run.recovery.digest(report):
        raise ValueError("report checksum mismatch")
    env = report["environment"]
    if env["core"] != run.CORE or env["affinity"] != [run.CORE]:
        raise ValueError("wrong CPU affinity")
    if datetime.fromisoformat(env["build_start"]) >= datetime.fromisoformat(env["build_end"]):
        raise ValueError("invalid measurement window")
    fixed = report["candidate_blob"] == run.FIRST
    repeat = report["schema"] == "oil.record-cost.repeat.v1"
    seed, runs = (run.FIXED_SEED if fixed else run.SEED), run.RUNS
    if repeat:
        seed, runs = run.REPEAT_SEED, run.REPEAT_RUNS
    if (report["runs"], report["warmups"], report["random_seed"]) != (runs, run.WARMUPS, seed):
        raise ValueError("unexpected timing parameters")
    with tempfile.TemporaryDirectory(prefix="oil-record-check-") as tmp:
        work = Path(tmp).resolve()
        cases, expected = run.prepare(work, fixed, repeat)
        expected["outputs"].update(EXTRA_IMAGES)
        expected["stages"] = FIRST_STAGES if fixed else STAGES
        if replay:
            run.pin()
            replayed = dict(expected)
            run.preflight(work, cases, replayed)
            if replayed["stages"] != expected["stages"]:
                raise ValueError("stage changed during replay")
            edges.verify(work)
    for key, value in expected.items():
        if report[key] != value:
            raise ValueError(f"mismatched {key}")
    jobs = list(run.recovery.matrix(expected))
    if len(jobs) != (80 if fixed else 120) or report["results"].keys() != set(jobs):
        raise ValueError("missing comparisons")
    compare.check_schedule(report, jobs)
    return jobs


def analyze(report, replay=False):
    jobs = validate(report, replay)
    order = [dict(item.rsplit("/", 1) for item in row)
             for row in report["pair_order_first_side"][run.WARMUPS:]]
    rows = {key: {} for key in report["pairs"]}
    for key in jobs:
        pair = report["results"][key]
        if set(pair) != set(compare.SIDES):
            raise ValueError(f"{key}: missing pair")
        for side, series in pair.items():
            compare.check_times(series["warmups_ns"], run.WARMUPS, f"{key}/{side} warmup")
            compare.check_times(series["samples_ns"], report["runs"], f"{key}/{side}")
        before, after = (pair[side]["samples_ns"] for side in compare.SIDES)
        row = compare.compare(before, after, integrated.MARGIN)
        split = {side: [] for side in compare.SIDES}
        for first, b, a in zip(order, before, after, strict=True):
            split[first[key]].append(100 * (a - b) / b)
        row["first"] = {s: median(values) for s, values in split.items()}
        label, job = key.split("/", 1)
        rows[label][job] = row
    return rows


def markdown(rows):
    fixed = "control" not in rows
    source = "fixed.json" if fixed else "raw.json"
    title = "Initial trial with fixed copies" if fixed else "Final trial with fresh copies each round"
    runs = rows[run.CURRENT[:8]]["records/linux-x64"]["pairs"]
    if runs == run.REPEAT_RUNS:
        source, title = "repeat.json", "Final compiler with one set of fixed copies"
    lines = [
        f"# {title}", "",
        f"Generated from [{source}]({source}) with [check.py](check.py). See the [study](README.md) "
        f"for coverage and limitations. Each job has {runs} adjacent pairs. Build times are separate "
        "medians. Changes are paired medians with individual 95% sign intervals. Negative changes "
        "favor the candidate. The last columns group pairs by which compiler ran first.",
    ]
    for revision, jobs in rows.items():
        control = revision == "control"
        heading = "Two identical copies of `1e15b7d9`" if control else f"Compared with `{revision}`"
        first, second = ("Copy A", "Copy B") if control else ("Seed", "Candidate")
        lines.extend([
            "", f"## {heading}", "",
            f"| Job | Build ms | Change % | Change µs | Wins/ties/losses | {first} first % | {second} first % |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ])
        for name, row in jobs.items():
            lines.append(f"| `{name}` | {row['before_ms']:.3f} → {row['after_ms']:.3f} "
                         f"| {integrated.change(row, pct=True)} | {integrated.change(row)} "
                         f"| {row['wins']}/{row['ties']}/{row['losses']} "
                         f"| {row['first']['before']:+.2f} | {row['first']['after']:+.2f} |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=SAVED)
    parser.add_argument("--replay", action="store_true", help="rebuild both hosts and compare images and diagnostics")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    rows = analyze(json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys), args.replay)
    print(markdown(rows) if args.markdown else json.dumps(
        {"summary": {rev: integrated.summarize(jobs) for rev, jobs in rows.items()}, "jobs": rows}, indent=2))
