"""Audit archived identities and raw pair order, then regenerate the result tables."""

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import median
import tempfile

from bench.agent.regression import compare
from . import run


def order_test(samples):
    """Two-sided exact randomization test of |losses - wins| with balanced assignment.

    Under the sharp null, first/second times stay fixed. Choose which half of
    pairs get A first among first-faster, second-faster and tied positions.
    """
    n = len(samples)
    first = sum(a < b if order == "AB" else b < a for order, a, b in samples)
    ties = sum(a == b for _, a, b in samples)
    second = n - first - ties
    observed = abs(sum((b > a) - (b < a) for _, a, b in samples))
    extreme = 0
    for i in range(first + 1):
        for t in range(ties + 1):
            j = n // 2 - i - t
            if not 0 <= j <= second:
                continue
            # A-first pairs contribute i - j, B-first contribute the reverse.
            difference = (i - j) + (second - j) - (first - i)
            if abs(difference) >= observed:
                extreme += math.comb(first, i) * math.comb(ties, t) * math.comb(second, j)
    return extreme / math.comb(n, n // 2)


def summarize(samples, tests):
    _, before, after = zip(*samples)
    row = compare.compare(before, after, 5)
    row["by_order"] = [
        median(100 * (b - a) / a for o, a, b in samples if o == order)
        for order in ("AB", "BA")
    ]
    row["p"] = order_test(samples)
    row["adjusted"] = min(1, tests * row["p"])
    return row


def timestamp(stamp):
    load = stamp["loadavg"]
    if (stamp["affinity"] != [run.CPU] or len(load) != 3
            or any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in load)):
        raise ValueError("invalid CPU affinity or load")
    return datetime.fromisoformat(stamp["utc"])


def analyze(record, study):
    pairs, trials = study
    if record["plan"] != run.plan(pairs) or record["host"]["core"] != run.CPU:
        raise ValueError("wrong builds, commands, inputs or settings")
    results = []
    end = None
    for batch, (sink, seed) in zip(record["batches"], trials, strict=True):
        if (batch["sink"], batch["seed"]) != (sink, seed):
            raise ValueError("unexpected batch")
        start = timestamp(batch["start"])
        if end and start < end:
            raise ValueError("overlapping batches")
        end = timestamp(batch["end"])
        if end <= start:
            raise ValueError("invalid collection window")
        times = {name: [] for name in run.TASKS}
        schedule = run.schedule(seed, pairs)
        for i, (row, jobs) in enumerate(zip(batch["rounds"], schedule, strict=True)):
            for item, (name, order) in zip(row, jobs, strict=True):
                if len(item) != 4 or item[:2] != [name, order]:
                    raise ValueError(f"wrong pair in round {i} for {name}")
                for values in item[2:]:
                    compare.check_times(values, 3, name)
                    if values[0] % 100 or values[1] % 1000:
                        raise ValueError(f"{name}: impossible meter precision")
                if i >= run.measure.WARMUPS:
                    a, b = item[2:] if order == "AB" else item[2:][::-1]
                    times[name].append((order, a[0], b[0]))
        results.append({name: summarize(samples, len(trials) * len(times))
                        for name, samples in times.items()})
    return results


def markdown(record, study):
    results = analyze(record, study)
    for batch, rows in zip(record["batches"], results, strict=True):
        title = "/dev/null" if batch["sink"] == "null" else "Checked file"
        yield f'## {title}, seed {batch["seed"]}, {study[0]} pairs per task'
        yield ""
        yield (f'One-minute load went from {batch["start"]["loadavg"][0]:.2f} '
               f'to {batch["end"]["loadavg"][0]:.2f}.')
        yield ""
        yield ("| Task | A ms | B ms | Paired % [95% interval] | A first / B first % | "
               "B wins / ties / losses | p | Adjusted p |")
        yield "|---|---:|---:|---:|---:|---:|---:|---:|"
        for name, r in rows.items():
            low, high = r["interval_95_pct"]
            ab, ba = r["by_order"]
            yield (f'| {name} | {r["before_ms"]:.3f} | {r["after_ms"]:.3f} | '
                   f'{r["paired_median_pct"]:+.2f} [{low:+.2f}, {high:+.2f}] | '
                   f'{ab:+.2f} / {ba:+.2f} | {r["wins"]} / {r["ties"]} / {r["losses"]} | '
                   f'{r["p"]:.3g} | {r["adjusted"]:.3g} |')
        yield ""


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=compare.unique_keys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true", help="rebuild and check all 14 commands")
    parser.add_argument("--directory", type=Path, default=run.HERE)
    args = parser.parse_args()
    screen = read(args.directory / "raw.json")
    repeat = read(args.directory / "repeat.json")
    if screen["host"] != repeat["host"]:
        raise ValueError("different host settings")
    lines = ["# Freestanding wall times", "",
             "A is e3054759. B is caa5c363. Positive changes mean slower. "
             "See the [method and limitations](README.md).", ""]
    lines.extend(markdown(screen, run.SCREEN))
    lines.extend(markdown(repeat, run.REPEAT))
    if args.replay:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            design = run.plan(run.SCREEN[0])
            run.replay(work, design, run.prepare(work, design))
    print("\n".join(lines).rstrip())


if __name__ == "__main__":
    main()
