"""Audit repeated CLI comparisons without merging runs or dropping losses."""

import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import gaps
else:
    import gaps

RESULTS = Path(__file__).parent / "results"


def identity(task, row):
    """The input metadata is global. Check each output, command and binary too."""
    native, blood, flags, _ = gaps.CASES[task]
    identities = []
    for name in ("oil", blood, native):
        tool = row["tools"][name]
        program = "o" + blood[1:] if name == "oil" else name
        extra = ["-j", "1"] if name == "bdu" else []
        if tool["command"] != [f"/lab/{program}", *extra, *flags]:
            raise ValueError(f"{task}/{name}: unexpected arguments")
        size = tool["executable_bytes"]
        digest = tool["executable_sha256"]
        if type(size) is not int or size < 1 or not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError(f"{task}/{name}: invalid executable identity")
        identities.append((size, digest))
    if not re.fullmatch("[a-f0-9]{64}", row["sha256"]):
        raise ValueError(f"{task}: invalid output digest")
    return row["output_bytes"], row["sha256"], tuple(identities)


def summarize(studies):
    if len(studies) < 2:
        raise ValueError("at least two runs are needed")
    suite = studies[0]["environment"]["suite"]
    if suite not in ("commands", "freestanding"):
        raise ValueError("expected commands or freestanding")
    seen = set()
    for i, study in enumerate(studies, 1):
        label = f"run {i}"
        meta = gaps.check_environment(study, label, suite=suite)
        gaps.check_results(study, label)
        if meta != studies[0]["environment"]:
            raise ValueError(f"{label}: changed environment, inputs or sources")
        fingerprint = json.dumps(study["results"], sort_keys=True)
        if fingerprint in seen:
            raise ValueError(f"{label}: duplicate run")
        seen.add(fingerprint)

    comparisons = []
    for task, (native, blood, *_rest) in gaps.CASES.items():
        rows = [s["results"][task] for s in studies]
        if len({identity(task, row) for row in rows}) != 1:
            raise ValueError(f"{task}: changed output or executable")
        for rival in (blood, native):
            batches = []
            for row in rows:
                oil, peer = (row["tools"][key] for key in ("oil", rival))
                a, b = oil["median"][0], peer["median"][0]
                batches.append({
                    "oil_ms": a, "rival_ms": b,
                    "saving_pct": 100 * (b - a) / b,
                    "paired": gaps.paired_wall(oil["samples"], peer["samples"]),
                })
            comparisons.append({
                "task": task, "oil": "o" + blood[1:], "rival": rival,
                "leads_every_run": all(b["oil_ms"] < b["rival_ms"] for b in batches),
                "batches": batches,
            })
    tasks = {r["task"] for r in comparisons if not r["leads_every_run"]}
    return {
        "suite": suite, "batches": len(studies), "rounds_per_batch": meta["runs"],
        "leads_both_every_run": len(gaps.CASES) - len(tasks),
        "gaps": sorted(tasks), "comparisons": comparisons,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", type=Path, help="two or more full run reports")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--require-wins", action="store_true",
                        help="fail on a tie or slower wall median against either peer in any run")
    args = parser.parse_args()
    files = args.files or [
        RESULTS / "history/freestanding-batched1.json",
        RESULTS / "history/freestanding-batched2.json",
        RESULTS / "freestanding.json",
    ]
    try:
        report = summarize([json.loads(p.read_bytes()) for p in files])
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print("Wall-time savings by batch, negative means slower. Last column counts faster rounds.")
        rounds = report["batches"] * report["rounds_per_batch"]
        for row in report["comparisons"]:
            batches = row["batches"]
            margins = " ".join(f"{b['saving_pct']:+7.2f}%" for b in batches)
            wins = sum(b["paired"]["wins"] for b in batches)
            print(f"{row['task']:<10} {row['oil']:<5} vs {row['rival']:<6} {margins}   {wins}/{rounds}")
        print(f"Lower median than both in every batch: {report['leads_both_every_run']}/{len(gaps.CASES)}")
    return int(args.require_wins and bool(report["gaps"]))


if __name__ == "__main__":
    raise SystemExit(main())
