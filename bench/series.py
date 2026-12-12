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
METRICS = [*gaps.COLUMNS, "executable_bytes"]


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


def metric_summary(studies):
    """Count each workload once and each distinct executable once for size."""
    results = {}
    for index, metric in enumerate(METRICS):
        sizes = metric == "executable_bytes"
        measured = set()
        misses = []
        for task, (native, blood, *_rest) in gaps.CASES.items():
            oil_name = "o" + blood[1:]
            subject = oil_name if sizes else task
            if subject in measured:
                continue
            measured.add(subject)
            for batch, study in enumerate(studies, 1):
                tools = study["results"][task]["tools"]
                values = {
                    key: tool[metric] if sizes else tool["median"][index]
                    for key, tool in tools.items()
                }
                for rival in (blood, native):
                    if values["oil"] >= values[rival]:
                        misses.append({
                            "subject": subject, "rival": rival, "oil": values["oil"],
                            "peer": values[rival], **({} if sizes else {"batch": batch}),
                        })
                if sizes:
                    # Identity checks already established the same files in every batch.
                    break
        results[metric] = {
            "lower_than_both": len(measured - {row["subject"] for row in misses}),
            "total": len(measured),
            "ties_or_losses": misses,
        }
    return results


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
    programs = {}
    for task, (native, blood, *_rest) in gaps.CASES.items():
        rows = [s["results"][task] for s in studies]
        if len({identity(task, row) for row in rows}) != 1:
            raise ValueError(f"{task}: changed output or executable")
        # Multiple workloads use the same program. Verify the whole triple,
        # including both rivals, before counting the binary sizes only once.
        files = identity(task, rows[0])[2]
        if programs.setdefault(blood, files) != files:
            raise ValueError(f"{task}: executable changed across workloads")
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
        "metrics": metric_summary(studies),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", type=Path, help="two or more full run reports")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--require-wins", action="store_true",
                        help="fail on a tie or slower wall median against either peer in any run")
    parser.add_argument("--require", action="append", choices=METRICS, default=[],
                        help="fail on a tie or larger value against either peer (repeatable)")
    args = parser.parse_args()
    files = args.files or [
        RESULTS / "history/freestanding-parity200-1.json",
        RESULTS / "history/freestanding-parity200-2.json",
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
        for key, metric in report["metrics"].items():
            unit = "programs" if key == "executable_bytes" else "workloads"
            print(f"{key}: lower than both for {metric['lower_than_both']}/{metric['total']} {unit}")
            for row in metric["ties_or_losses"]:
                run = f" (run {row['batch']})" if "batch" in row else ""
                print(f"  {row['subject']}{run}: Oil {row['oil']} >= {row['rival']} {row['peer']}")
    required = set(args.require)
    if args.require_wins:
        required.add("wall_ms")
    return int(any(report["metrics"][key]["ties_or_losses"] for key in required))


if __name__ == "__main__":
    raise SystemExit(main())
