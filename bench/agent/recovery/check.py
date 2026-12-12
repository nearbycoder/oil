"""Validate a compiler recovery report and recompute paired changes and sign intervals."""

import argparse
import json
import math
import platform
import subprocess
import tempfile
from datetime import datetime
from importlib import import_module
from pathlib import Path
from statistics import median

from bench.agent.regression import compare
from . import run

integrated = import_module("bench.agent.integrated-cost.check")


def check_host(env):
    core = env["core"]
    if type(core) is not int or core < 0 or env["affinity"] != [core]:
        raise ValueError("expected single-CPU affinity")
    for field in ("cpu", "platform", "python", "siblings", "filesystem", "qemu"):
        if not isinstance(env[field], str) or not env[field]:
            raise ValueError(f"missing environment data for {field}")
    previous = datetime.fromisoformat(env["utc_start"])
    for label in ("build_start", "build_end", "probe_start", "probe_end"):
        stamp = datetime.fromisoformat(env[label])
        load = env[label + "_loadavg"]
        if (stamp < previous or len(load) != 3
                or any(type(n) not in (int, float) or not math.isfinite(n) or n < 0 for n in load)):
            raise ValueError(f"invalid host metadata at {label}")
        previous = stamp


def validate(report, candidate=None, replay=False):
    if report["failures"] != []:
        raise ValueError(f"failed study: {report['failures']}")
    if report["content_sha256"] != run.digest(report):
        raise ValueError("report checksum mismatch")
    if candidate is not None and candidate != report["candidate"]:
        raise ValueError("unexpected candidate")
    if replay and candidate is None:
        raise ValueError("replay requires an explicit trusted --candidate commit")
    runs = report["runs"]
    if (type(runs) is not int or runs not in (0, *run.RUNS) or report["smoke"] is not (runs == 0)
            or type(report["warmups"]) is not int or report["warmups"] != run.WARMUPS
            or type(report["random_seed"]) is not int or report["random_seed"] != run.SEED
            or report["clock"] != "perf_counter_ns"):
        raise ValueError("invalid timing parameters")
    check_host(report["environment"])
    with tempfile.TemporaryDirectory(prefix="oil-recovery-check-") as tmp:
        if replay:
            if platform.system() != "Linux" or run.language.HOST != run.original.HOST:
                raise ValueError("replay requires Linux x64")
            expected = {}
            run.preflight(Path(tmp).resolve(), candidate, expected)
        else:
            _, expected = run.prepare(Path(tmp), report["candidate"])
    for key, value in expected.items():
        if report[key] != value:
            raise ValueError(f"mismatched {key}")
    if report["probes"].keys() != expected["compilers"].keys():
        raise ValueError("missing compiler probes")
    for rev, info in report["probes"].items():
        compare.check_hash(info["sha256"], rev)
        if type(info["bytes"]) is not int or info["bytes"] <= 0:
            raise ValueError(f"{rev}: invalid probe size")
    jobs = run.matrix(expected)
    if report["results"].keys() != jobs.keys():
        raise ValueError("incomplete comparison matrix")
    if runs:
        compare.check_schedule(report, list(jobs))
    elif report["pair_order_first_side"] != run.integrated.schedule(jobs, 0, run.SEED):
        raise ValueError("invalid smoke schedule")
    for key, pair in report["results"].items():
        if set(pair) != set(compare.SIDES):
            raise ValueError(f"{key}: expected both sides")
        for side, metrics in pair.items():
            if set(metrics) != set(run.METRICS):
                raise ValueError(f"{key}/{side}: wrong timing metrics")
            for metric, series in metrics.items():
                label = f"{key}/{side}/{metric}"
                if set(series) != {"warmups_ns", "samples_ns"}:
                    raise ValueError(f"{label}: unexpected sample fields")
                compare.check_times(series["warmups_ns"], run.WARMUPS, label + " warmups")
                compare.check_times(series["samples_ns"], runs, label)
    return jobs


def paired(data, first):
    samples = {k: [data[side][k]["samples_ns"] for side in compare.SIDES] for k in run.METRICS}
    samples["probe_total"] = [
        list(map(sum, zip(*(samples[k][i] for k in run.integrated.PHASES), strict=True))) for i in (0, 1)
    ]
    rows = {}
    for metric, (before, after) in samples.items():
        row = compare.compare(before, after, integrated.MARGIN)
        groups = {s: [] for s in compare.SIDES}
        for side, b, a in zip(first, before, after, strict=True):
            groups[side].append(100 * (a - b) / b)
        row["median_pct_by_first_side"] = {s: median(vals) for s, vals in groups.items()}
        rows[metric] = row
    return rows


def analyze(report, candidate=None, replay=False):
    jobs = validate(report, candidate, replay)
    stats = {"candidate": report["candidate"], "pairs": report["pairs"], "runs": report["runs"],
             "smoke": report["smoke"]}
    if report["smoke"]:
        return stats
    orders = [dict(item.rsplit("/", 1) for item in row)
              for row in report["pair_order_first_side"][run.WARMUPS:]]
    results = {base[:8]: {} for base in run.BASELINES}
    for key in jobs:
        label, job = key.split("/", 1)
        results[label][job] = paired(report["results"][key], [order[key] for order in orders])
    builds = {label: integrated.summarize({k: v["build"] for k, v in rows.items()})
              for label, rows in results.items()}
    return {**stats, "margin_pct": integrated.MARGIN, "builds": builds, "results": results}


def markdown(report, stats):
    if stats["smoke"]:
        raise ValueError("smoke runs contain only warmups and cannot produce timing tables")
    lines = [
        "# Paired compiler builds", "",
        f"Each comparison uses {stats['runs']} adjacent pairs per job. Changes are paired medians "
        "with individual 95% sign intervals. Negative values favor the candidate.", "",
        "| Revision | Source bytes | x64 seed bytes | ARM64 seed bytes |",
        "|---|---:|---:|---:|",
    ]
    for rev in (*run.BASELINES, report["candidate"]):
        info = report["compilers"][rev]
        lines.append(f"| `{rev}` | {info['source']['bytes']:,} | {info['linux-x64']['bytes']:,} "
                     f"| {info['linux-arm64']['bytes']:,} |")
    lines.extend([
        "", "## Unmodified seeds", "",
        "Wins, ties and losses count pairs from the candidate's perspective. Other columns count jobs. "
        "The last two columns can overlap earlier categories.", "",
        "| Baseline | Wins | Ties | Losses | Faster | Inconclusive | 0 < lower ≤ 5% | Lower > 5% "
        "| Includes 5% | Median > 5% |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for label, s in stats["builds"].items():
        lines.append(f"| `{label}` | {s['wins']:,} | {s['ties']} | {s['losses']:,} "
                     f"| {len(s['faster'])} | {len(s['inconclusive'])} | {len(s['slower'])} "
                     f"| {len(s['regression'])} | {len(s['includes_margin'])} | {len(s['median_above_margin'])} |")
    lines.extend([
        "", "Build times are separate medians. Bold marks an unrounded lower bound above +5%. "
        "The final two columns split percentage changes by which compiler ran first.",
    ])
    for label, rows in stats["results"].items():
        lines.extend([
            "", f"### `{label}` → `{report['candidate'][:8]}`", "",
            "| Job | ELF bytes | Build ms | Change % | Change µs | W/T/L | Baseline first % | Candidate first % |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for key, metrics in rows.items():
            row = metrics["build"]
            first = row["median_pct_by_first_side"]
            pct = integrated.change(row, pct=True)
            if row["status"] == "regression":
                pct = f"**{pct}**"
            lines.append(f"| `{key}` | {report['outputs'][key]['bytes']:,} | "
                         f"{row['before_ms']:.3f} → {row['after_ms']:.3f} | {pct} | {integrated.change(row)} "
                         f"| {row['wins']}/{row['ties']}/{row['losses']} "
                         f"| {first['before']:+.2f} | {first['after']:+.2f} |")
    lines.extend([
        "", "## Separate instrumented builds", "",
        "Phase changes are in µs. Totals sum the five phases per invocation. "
        "The default build verdict uses the unmodified seeds above.",
    ])
    for label, rows in stats["results"].items():
        lines.extend([
            "", f"### Probes against `{label}`", "",
            "| Job | Startup | Driver and input | Setup and lexing | Declarations | Finish "
            "| Declarations % | Probe total % |", "|---|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for key, metrics in rows.items():
            cells = " | ".join(integrated.change(metrics[k]) for k in run.integrated.PHASES)
            lines.append(f"| `{key}` | {cells} | {integrated.change(metrics['declarations'], pct=True)} "
                         f"| {integrated.change(metrics['probe_total'], pct=True)} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--candidate", help="expected trusted full commit ID, required for replay")
    parser.add_argument("--replay", action="store_true", help="rebuild all images and execute smoke checks")
    parser.add_argument("--markdown", action="store_true", help="print paired result tables")
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys)
        stats = analyze(report, args.candidate, args.replay)
        print(markdown(report, stats) if args.markdown else json.dumps(stats, indent=2, allow_nan=False) + "\n", end="")
    except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
