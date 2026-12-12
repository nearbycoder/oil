"""Recompute the Oil compiler cost study, optionally rebuilding each distinct image."""

import argparse
import json
import tempfile
from pathlib import Path
from statistics import median

from bench.agent.regression import compare
from . import run

SAVED = Path(__file__).with_name("raw.json")
MARGIN = 5


def analyze(report, replay=False):
    if report["failures"] != []:
        raise ValueError(f"failed study: {report['failures']}")
    if (report["runs"], report["warmups"], report["random_seed"]) != (
        run.RUNS, run.WARMUPS, run.RANDOM_SEED
    ):
        raise ValueError("wrong run count, warmups or random seed")
    env = report["environment"]
    if type(env["core"]) is not int or env["core"] < 0 or env["affinity"] != [env["core"]]:
        raise ValueError("expected single-CPU affinity")

    with tempfile.TemporaryDirectory(prefix="oil-cost-check-") as tmp:
        work = Path(tmp)
        if replay:
            expected = {"failures": []}
            run.collect(work, expected, replay=True)
        else:
            _, expected = run.prepare(work)
        for key, value in expected.items():
            if report[key] != value:
                raise ValueError(f"mismatched {key}")
        for target in compare.TARGETS:
            seed = work / run.BASE / "bootstrap/seeds" / f"oil-{target}"
            if report["outputs"][f"oil/{target}"] != run.identity(seed.read_bytes()):
                raise ValueError(f"wrong {target} compiler output")

    jobs = run.jobs(expected["inputs"])
    if set(report["results"]) != set(jobs):
        raise ValueError("incomplete comparison matrix")
    compare.check_schedule(report, list(jobs))
    order = [
        dict(pair.rsplit("/", 1) for pair in round_order)
        for round_order in report["pair_order_first_side"][run.WARMUPS:]
    ]
    for field, names in (
        ("outputs", {f"{name}/{target}" for _, _, name, target in jobs.values()}),
        ("maps", {f"{name}/{run.HOST}" for name in run.PROBES}),
    ):
        if set(report[field]) != names:
            raise ValueError(f"wrong {field} matrix")
        for name, metadata in report[field].items():
            compare.check_hash(metadata["sha256"], name)
            for key in (["bytes", "functions", "points"] if field == "maps" else ["bytes"]):
                if type(metadata[key]) is not int or metadata[key] <= 0:
                    raise ValueError(f"invalid {name} {key}")

    rows = {}
    for key in jobs:
        samples = report["results"][key]
        if set(samples) != set(compare.SIDES):
            raise ValueError(f"{key}: expected paired samples")
        for side, series in samples.items():
            compare.check_times(series["warmups_ns"], run.WARMUPS, f"{key}/{side} warmup")
            compare.check_times(series["samples_ns"], run.RUNS, f"{key}/{side}")
        before, after = (samples[side]["samples_ns"] for side in compare.SIDES)
        rows[key] = compare.compare(before, after, MARGIN)
        changes = {side: [] for side in compare.SIDES}
        for first, b, a in zip(order, before, after, strict=True):
            changes[first[key]].append(100 * (a - b) / b)
        rows[key]["median_pct_by_first_side"] = {
            side: median(values) if values else None for side, values in changes.items()
        }
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=SAVED)
    parser.add_argument("--replay", action="store_true", help="requires Linux x64 and qemu-aarch64")
    args = parser.parse_args()
    try:
        data = json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys)
        rows = analyze(data, args.replay)
    except (ValueError, OSError, TypeError, KeyError) as error:
        parser.error(str(error))
    regressions = [
        k for k, row in rows.items() if k.startswith("total/") and row["status"] == "regression"
    ]
    print(json.dumps({"margin_pct": MARGIN, "endpoint_regressions": regressions, "results": rows},
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
