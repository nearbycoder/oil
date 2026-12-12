"""Compare complete general CLI runs and report wall-time gaps and regressions."""

import argparse
import json
import math
import statistics
from pathlib import Path

if __package__:
    from .run import CASES
else:
    from run import CASES

BASE = Path(__file__).parent / "results" / "commands.json"
COLUMNS = ["wall_ms", "cpu_ms", "peak_rss_KiB"]
REFERENCES = sorted({name for case in CASES.values() for name in case[:2]})


def finite_number(value):
    # JSON booleans compare equal to 0 and 1 in Python.
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def check_measurements(values, label):
    if not isinstance(values, list) or len(values) != len(COLUMNS):
        raise ValueError(f"{label}: expected {len(COLUMNS)} measurements")
    for column, value in zip(COLUMNS, values):
        if not finite_number(value) or value < 0 or (column == "wall_ms" and value == 0):
            raise ValueError(f"{label}: invalid {column} measurement {value!r}")


def check_tool(tool, runs, label):
    if not isinstance(tool, dict):
        raise ValueError(f"{label}: expected tool results")
    command = tool.get("command")
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(s, str) for s in command)
    ):
        raise ValueError(f"{label}: invalid command")
    samples = tool.get("samples")
    if not isinstance(samples, list) or len(samples) != runs:
        raise ValueError(f"{label}: expected {runs} samples")
    for index, sample in enumerate(samples, 1):
        check_measurements(sample, f"{label} sample {index}")
    median = tool.get("median")
    check_measurements(median, f"{label} median")
    for column, recorded, values in zip(COLUMNS, median, zip(*samples)):
        expected = statistics.median(values)
        if recorded != expected:
            raise ValueError(
                f"{label}: invalid {column} median {recorded}, expected {expected}"
            )


def check_environment(study, label, *, suite="commands"):
    if not isinstance(study, dict) or not isinstance(study.get("environment"), dict):
        raise ValueError(f"{label}: missing environment")
    meta = study["environment"]
    if meta.get("suite") != suite:
        raise ValueError(f"{label}: expected the {suite} suite")
    if meta.get("columns") != COLUMNS:
        raise ValueError(
            f"{label}: expected measurement columns {COLUMNS}, got {meta.get('columns')!r}"
        )
    for key in ("cpu", "platform"):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            raise ValueError(f"{label}: invalid {key}")
    for key, minimum in (("core", 0), ("runs", 1), ("warmups", 0)):
        if type(meta.get(key)) is not int or meta[key] < minimum:
            raise ValueError(f"{label}: invalid {key}")
    versions = meta.get("versions")
    if not isinstance(versions, dict):
        raise ValueError(f"{label}: missing tool versions")
    for name in REFERENCES:
        if not isinstance(versions.get(name), str) or not versions[name].strip():
            raise ValueError(f"{label}: missing version for {name}")
    return meta


def check_results(study, label):
    results = study.get("results")
    if not isinstance(results, dict):
        raise ValueError(f"{label}: missing results")
    missing = CASES.keys() - results.keys()
    if missing:
        raise ValueError(f"{label}: missing tasks: {', '.join(sorted(missing))}")
    extra = results.keys() - CASES.keys()
    if extra:
        raise ValueError(f"{label}: unexpected tasks: {', '.join(sorted(extra))}")

    for task, (native, blood, *_) in CASES.items():
        row = results[task]
        digest = row.get("sha256") if isinstance(row, dict) else None
        if not isinstance(digest, str) or not digest:
            raise ValueError(f"{label} {task}: missing output sha256")
        tools = row.get("tools")
        if not isinstance(tools, dict) or tools.keys() != {"oil", native, blood}:
            raise ValueError(f"{label} {task}: expected participants oil, {native}, {blood}")
        for name, tool in tools.items():
            check_tool(tool, study["environment"]["runs"], f"{label} {task}/{name}")


def analyze(current, previous, margin):
    if not finite_number(margin) or margin < 0:
        raise ValueError("margin must be finite and nonnegative")
    meta = check_environment(current, "candidate")
    before = check_environment(previous, "baseline")
    for key in ("cpu", "core", "platform", "runs", "warmups", "inputs", "files"):
        if key not in meta or key not in before:
            raise ValueError(f"Missing {key} metadata")
        if meta[key] != before[key]:
            raise ValueError(f"Incompatible {key}: {meta[key]!r} vs baseline {before[key]!r}")
    for name in REFERENCES:
        version, prior_version = meta["versions"][name], before["versions"][name]
        if version != prior_version:
            raise ValueError(
                f"Incompatible {name} version: {version!r} vs baseline {prior_version!r}"
            )

    check_results(current, "candidate")
    check_results(previous, "baseline")
    for task, row in current["results"].items():
        old = previous["results"][task]
        tools, prior_tools = row["tools"], old["tools"]
        if row["sha256"] != old["sha256"]:
            raise ValueError(f"Different output for {task}")
        for name, tool in tools.items():
            if tool["command"] != prior_tools[name]["command"]:
                raise ValueError(f"Different command for {task}/{name}")
        peer = CASES[task][1]
        oil, blood = tools["oil"]["median"][0], tools[peer]["median"][0]
        prior = prior_tools["oil"]["median"][0]
        was_ahead = prior < prior_tools[peer]["median"][0]
        change = 100 * (oil / prior - 1)
        if not math.isfinite(change):
            raise ValueError(f"{task}: nonfinite Oil wall time change")
        yield dict(
            task=task,
            oil_ms=oil,
            blood_ms=blood,
            gap_ms=round(oil - blood, 6),
            ahead=oil < blood,
            change_pct=round(change, 2),
            regression=oil > prior * (1 + margin / 100) or (was_ahead and oil >= blood),
        )


def paired_wall(oil, peer):
    """Compare trials within each shuffled round. Negative values favor Oil."""
    gaps = sorted(a[0] - b[0] for a, b in zip(oil, peer, strict=True))
    n = len(gaps)
    # Invert the two-sided sign test. Find the narrowest equal-tailed
    # order-statistic interval with at least 95% coverage for the median.
    # With under six rounds, even [min, max] falls short.
    tail, mass, total = 0, 1, 1 << n
    interval = None
    for i in range(n // 2):
        tail += mass
        if 40 * tail > total:
            break
        interval = [gaps[i], gaps[-i - 1]]
        mass = mass * (n - i) // (i + 1)
    return {
        "wins": sum(x < 0 for x in gaps),
        "ties": gaps.count(0),
        "losses": sum(x > 0 for x in gaps),
        "median_ms": statistics.median(gaps),
        "interval_95_ms": interval,
    }


def add_details(rows, current, previous):
    for row in rows:
        task = row["task"]
        native, blood = CASES[task][:2]
        tools = current["results"][task]["tools"]
        before = previous["results"][task]["tools"]["oil"]
        row["paired_wall"] = paired_wall(tools["oil"]["samples"], tools[blood]["samples"])
        row["paired_native"] = paired_wall(tools["oil"]["samples"], tools[native]["samples"])
        row["native_ms"] = tools[native]["median"][0]
        old_hash = before.get("executable_sha256")
        new_hash = tools["oil"].get("executable_sha256")
        row["same_oil_binary"] = old_hash == new_hash if old_hash and new_hash else None
        for index, key in enumerate(COLUMNS[1:], 1):
            row[key] = {
                "oil": tools["oil"]["median"][index],
                "oil_baseline": before["median"][index],
                "blood": tools[blood]["median"][index],
                "native": tools[native]["median"][index],
            }


def markdown(rows):
    lines = [
        "Median wall times. Positive gaps mean Oil was slower than Blood.",
        "",
        "| Task | Oil (ms) | Blood (ms) | Gap (ms) | Oil vs baseline | Winner | Regression |",
        "|---|---:|---:|---:|---:|---|---|",
    ]
    for row in rows:
        winner = "Oil" if row["ahead"] else "Blood"
        if row["oil_ms"] == row["blood_ms"]:
            winner = "Tie"
        lines.append(
            f"| {row['task']} | {row['oil_ms']:.4f} | {row['blood_ms']:.4f} "
            f"| {row['gap_ms']:+.4f} | {row['change_pct']:+.2f}% | {winner} "
            f"| {'yes' if row['regression'] else 'no'} |"
        )
    if rows and "paired_wall" in rows[0]:
        for key, peer in [("paired_wall", "Blood"), ("paired_native", "native")]:
            lines.extend([
                "",
                f"Oil minus {peer} within each shuffled round. Negative differences favor Oil.",
                "",
                "| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |",
                "|---|---:|---:|---:|",
            ])
            for row in rows:
                p = row[key]
                bounds = p["interval_95_ms"]
                interval = " to ".join(f"{x:+.4f}" for x in bounds) if bounds else "Too few rounds"
                lines.append(
                    f"| {row['task']} | {p['wins']} / {p['ties']} / {p['losses']} "
                    f"| {p['median_ms']:+.4f} | {interval} |"
                )
        flagged = [r["task"] for r in rows if r["regression"] and r["same_oil_binary"]]
        if flagged:
            lines.extend([
                "",
                "These tasks flagged a regression with an unchanged Oil executable (SHA-256) "
                + "— " + ", ".join(flagged) + ". Check the inputs and host load before attributing a cause.",
            ])
        for key, title in zip(COLUMNS[1:], ("Median CPU time (ms)", "Median peak RSS (KiB)")):
            lines.extend([
                "", title, "",
                "| Task | Oil | Oil baseline | Blood | Native |",
                "|---|---:|---:|---:|---:|",
            ])
            for row in rows:
                values = " | ".join(f"{x:g}" for x in row[key].values())
                lines.append(f"| {row['task']} | {values} |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", nargs="?", type=Path, default=BASE)
    parser.add_argument("--baseline", type=Path, default=BASE)
    parser.add_argument(
        "--details", action="store_true",
        help="include CPU, peak memory and paired wall-time differences by round",
    )
    parser.add_argument(
        "--margin", type=float, default=5, help="Oil wall time noise allowance in percent"
    )
    parser.add_argument(
        "--require-wins", action="store_true", help="fail unless Oil beats Blood on every task"
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--format", choices=("json", "markdown"), default="json")
    output.add_argument(
        "--markdown",
        action="store_const",
        dest="format",
        const="markdown",
        help="shorthand for --format markdown",
    )
    args = parser.parse_args()
    try:
        candidate = json.loads(args.run.read_text())
        baseline = json.loads(args.baseline.read_text())
        rows = sorted(analyze(candidate, baseline, args.margin), key=lambda r: -r["gap_ms"])
        if args.details:
            add_details(rows, candidate, baseline)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(markdown(rows) if args.format == "markdown" else json.dumps(rows, indent=2))
    raise SystemExit(
        int(any(r["regression"] or (args.require_wins and not r["ahead"]) for r in rows))
    )
