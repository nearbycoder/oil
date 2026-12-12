"""Check both span collections offline and regenerate the paired estimates."""

import argparse
import json
import math
import tempfile
from datetime import datetime
from importlib import import_module
from pathlib import Path
from statistics import median, quantiles

from bench.agent.regression import compare
from bench.selfhost import sha
from . import run, verify
from .verify import guard

previous = import_module("bench.agent.checker-spans.check")
FILES = {"main": "raw.json", "repeat": "repeat.json"}
# Digest of the pinned compiler source and seed manifests. This lets a
# shallow checkout inspect both runs without fetching historical objects.
COMPILERS = "e5cfaea58f6df471ab3b19606a5ddce229287862b571d888421dd91b76966223"
CURRENT = {
    "linux-x64": dict(bytes=277721, sha256="af5a1ca0e90de3b3f0b253bbe87d1604d5844b877d36e063e297e41990310479"),
    "linux-arm64": dict(bytes=305680, sha256="50868deb6db0db0ba8159e339143e9f7ee1dbe7c40b39d1f611f3919c8579f3e"),
}


def archived_design(report):
    old = verify.reference()
    manifests = {key: report[key] for key in ("sources", "seeds")}
    if sha(json.dumps(manifests, sort_keys=True).encode()) != COMPILERS:
        raise ValueError("wrong sources or seed manifests")
    inputs = dict(manifests, revisions=verify.REVISIONS, original_sha256=verify.ARCHIVE,
                  inputs=old["inputs"], check=old["check"], build=old["build"])
    # Use the original input order and only the jobs timed in that study.
    names = {row[1] for row in old["rows"]}
    jobs = [f"{mode}/{case}" for mode in ("build", "check") for case in old["inputs"]
            if f"{mode}/{case}" in names]
    expected = old["evidence"]
    expected["compilers"] = {s: inputs["seeds"][s] for s in run.BASELINES} | {"current": CURRENT}
    return jobs, inputs, expected


def timestamp(stamp):
    value = datetime.fromisoformat(stamp["utc"])
    load = stamp["load1"]
    if not value.tzinfo or type(load) not in (float, int) or not math.isfinite(load) or load < 0:
        raise ValueError("invalid timestamp or load")
    return value


def validate(report, name, jobs, inputs, expected):
    design = run.design(name) | inputs
    if "failure" in report or any(report.get(k) != v for k, v in design.items()):
        raise ValueError("failed collection or different design")
    if report["evidence"] != expected:
        raise ValueError("wrong compiler, checks, rejections or images")
    env = report["environment"]
    if (type(env["core"]) is not int or env["affinity"] != [env["core"]]
            or not env["platform"].startswith("Linux-") or "x86_64" not in env["platform"]
            or not env["qemu"].startswith("qemu-aarch64")):
        raise ValueError("expected one pinned Linux x64 CPU and QEMU AArch64 preflight")
    counter = report["counter_sha256"]
    if counter is not None and counter != sha(guard.COUNTER.read_bytes()):
        raise ValueError("unexpected counter helper")
    if len(report["blocks"]) != design["copies"] or ("counter_end" in report) != bool(counter):
        raise ValueError("incomplete block or counter pass")
    stamps = [*report["blocks"], report["end"]] + ([report["counter_end"]] if counter else [])
    times = list(map(timestamp, stamps))
    if any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError("non-increasing block times")
    cpus = {f"cpu{i}" for i in env["siblings"].split(",") if i.isdigit()} | {f"cpu{env['core']}"}
    for stamp in stamps:
        if set(stamp["cpu"]) != cpus:
            raise ValueError("incomplete CPU accounting")
        for sample in stamp["cpu"].values():
            if len(sample) != 8 or any(type(v) is not int or v < 0 for v in sample):
                raise ValueError("invalid CPU accounting")

    elapsed = [0] * design["copies"]
    grouped = {f"{base}/{job}": [] for base in run.BASELINES for job in jobs}
    for row, plan in zip(report["rows"], run.schedule(jobs, name), strict=True):
        if (not isinstance(row, list) or len(row) != (9 if counter else 7)
                or type(row[0]) is not int or row[:5] != plan):
            raise ValueError(f"expected block, job and orders {plan}")
        for values in row[5:7]:
            compare.check_times(values, 1 + guard.WARMUPS + guard.STEADY, row[1])
            elapsed[row[0]] += sum(values)
        for values in row[7:]:
            if (not isinstance(values, list) or len(values) != 5
                    or any(type(n) is not int or n < 0 for n in values) or min(values[:2]) <= 0):
                raise ValueError("invalid event counts")
        grouped[row[1]].append(row)
    for i, ns in enumerate(elapsed):
        if ns > (times[i+1] - times[i]).total_seconds() * 1e9 + 1000:
            raise ValueError(f"measurements exceed block {i} window")
    return grouped


def simultaneous(values, comparisons):
    """Sign interval with a Bonferroni allowance for both tails of every test."""
    ordered = sorted(values)
    n = len(ordered)
    tail = 0
    for rank in range(n):
        tail += math.comb(n, rank)
        if 40 * comparisons * tail > 2**n:
            if not rank:
                raise ValueError("too few pairs for a finite simultaneous interval")
            return [ordered[rank - 1], ordered[-rank]]
    raise ValueError("empty sample")


def timing(rows, first, comparisons):
    result = previous.distribution(rows, first)
    sample = slice(0, 1) if first else slice(1 + guard.WARMUPS, None)
    changes = [median(100 * (b - a) / a for a, b in zip(r[5][sample], r[6][sample], strict=True))
               for r in rows]
    result["simultaneous"] = simultaneous(changes, comparisons)
    # Separate process-level tails from the spread of paired file medians.
    result["process_ms"] = []
    for index in (5, 6):
        ms = [t / 1e6 for row in rows for t in row[index][sample]]
        q = quantiles(ms, n=100, method="inclusive")
        result["process_ms"].append(dict(p10=q[9], p50=q[49], p90=q[89], p95=q[94], maximum=max(ms)))
    return result


def analyze(report, groups):
    comparisons = 2 * len(FILES) * len(groups)
    return {key: dict(first=timing(rows, True, comparisons), steady=timing(rows, False, comparisons),
                      halves=previous.halves(rows),
                      counts=previous.events(rows) if report["counter_sha256"] else None)
            for key, rows in groups.items()}


def load(directory, replay=False):
    reports = {name: previous.cost.read(directory / file) for name, file in FILES.items()}
    main, repeat = reports.values()
    keys, inputs, expected = archived_design(main)
    groups = {name: validate(report, name, keys, inputs, expected) for name, report in reports.items()}
    if timestamp(main.get("counter_end", main["end"])) >= timestamp(repeat["blocks"][0]):
        raise ValueError("overlapping or reversed runs")
    if replay:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            jobs, hits, design = verify.prepare(work)
            if list(jobs) != keys or design != inputs:
                raise ValueError("source inputs differ from the archived design")
            _, actual = verify.preflight(work, jobs, hits, design)
            if actual != expected:
                raise ValueError("replay differs from the archived evidence")
    return reports, {name: analyze(report, groups[name]) for name, report in reports.items()}


def busy(start, end, cpu):
    a, b = start["cpu"][cpu], end["cpu"][cpu]
    delta = [y - x for x, y in zip(a, b, strict=True)]
    return 100 * (1 - (delta[3] + delta[4]) / sum(delta))


def conditions(report):
    blocks = report["blocks"]
    start, mid, end = blocks[0], blocks[len(blocks) // 2], report["end"]
    loads = [s["load1"] for s in [*blocks, end]]
    cpu = ", ".join(f"{name} {busy(start, end, name):.1f}% "
                    f"({busy(start, mid, name):.1f}% / {busy(mid, end, name):.1f}%)"
                    for name in start["cpu"])
    seconds = (timestamp(end) - timestamp(start)).total_seconds()
    env = report["environment"]
    return (f"{report['copies']} pairs per job, shuffle {report['shuffle']}, {seconds:.1f} s on "
            f"CPU {env['core']} of {env['cpu']}. One-minute load ranged from {min(loads):.2f} "
            f"to {max(loads):.2f}. CPU busy time (first / second half) was {cpu}.")


def markdown(reports, studies):
    lines = [
        "# Cost of the workspace store changes on Linux x64", "",
        "B is `cf78e59a`. A is the baseline in each heading. Positive changes mean B took longer. "
        "The [method](README.md) covers the two independent collections and all 31 jobs.", "",
        "The first interval in each row gives an individual 95% sign interval. Bold flags a lower "
        "percentage bound above +5%. The simultaneous bounds cover all 248 timing comparisons. "
        "P10 and P90 summarize paired percentage changes. Order columns give A first / B first. "
        "Slower counts file pairs in which B took longer.", "",
    ]
    for name, report in reports.items():
        lines.extend([f"## {name.capitalize()} run", "", conditions(report), ""])
        for base in run.BASELINES:
            rev = verify.REVISIONS[base][:8]
            rows = {k.split("/", 1)[1]: v for k, v in studies[name].items() if k.startswith(base + "/")}
            for phase, title in (("steady", "Steady launches"), ("first", "First launch")):
                lines.extend([f"### {title} against `{rev}`", "",
                              "| Job | A → B ms | Change % [95%] | Simultaneous % | P10 / P90 % | "
                              "Change µs [95%] | Launched first | Written first | Slower |",
                              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
                for job, row in rows.items():
                    r = row[phase]
                    ms = " → ".join(f"{v:.3f}" for v in r["ms"])
                    pct = previous.interval(r["pct"])
                    if r["regression"]:
                        pct = f"**{pct}**"
                    lines.append(f"| {job} | {ms} | {pct} | {previous.split(r['simultaneous'])} | "
                                 f"{previous.split(r['p10_p90'])} | {previous.interval(r['us'], 1)} | "
                                 f"{previous.split(r['launch'])} | {previous.split(r['write'])} | {r['slower']} |")
                lines.append("")
            if report["counter_sha256"]:
                lines.extend([f"### Separate user-mode counts against `{rev}`", "",
                              "| Job | Extra instructions | Instructions % [95%] | Cycles % [95%] |",
                              "|---|---:|---:|---:|"])
                for job, row in rows.items():
                    ins, cycles = (row["counts"][k] for k in ("instructions", "cycles"))
                    lines.append(f"| {job} | {ins['delta']:+,.1f} | {previous.interval(ins['pct'], 3)} | "
                                 f"{previous.interval(cycles['pct'])} |")
                lines.append("")
    return "\n".join(lines).rstrip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=run.HERE)
    parser.add_argument("--replay", action="store_true", help="rebuild and execute on both Linux targets")
    parser.add_argument("--json", action="store_true", help="print unrounded estimates including tails and halves")
    args = parser.parse_args()
    reports, studies = load(args.directory, args.replay)
    print(json.dumps(studies, indent=2, allow_nan=False) if args.json else markdown(reports, studies))


if __name__ == "__main__":
    main()
