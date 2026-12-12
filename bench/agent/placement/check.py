"""Check saved compiler-copy samples and regenerate all tables offline."""

import argparse
import json
import tempfile
from pathlib import Path
from statistics import correlation, median

from bench import selfhost
from bench.agent.regression import compare
from . import run

SAVED = {
    "raw": ("results.md", "c8550a96029a009b005d7ac7f9dc445060cb05c17d78fd5819ff78cd659fc337"),
    "repeat": ("repeat.md", "86deaa8ec4af7fb9b397abd96c3aa8ea7217db6b925d6e238fc823754dd0b23c"),
}


def load(directory, expected=None):
    data, sums = {}, []
    for name in sorted(run.FILES):
        path = directory / f"{name}.json"
        raw = path.read_bytes()
        sums.append(f"{selfhost.sha(raw)}  {path.name}\n")
        data[name] = json.loads(raw, object_pairs_hook=compare.unique_keys)
    manifest = (directory / "SHA256SUMS").read_bytes()
    if expected is not None and selfhost.sha(manifest) != expected:
        raise ValueError("unexpected checksum manifest")
    if "".join(sums).encode() != manifest:
        raise ValueError("raw data checksum mismatch")
    return data


def counters(rows, names, count):
    if not isinstance(rows, dict) or rows.keys() != set(names):
        raise ValueError("unexpected file identifiers")
    for name, series in rows.items():
        if not isinstance(series, list) or len(series) != count:
            raise ValueError(f"wrong counter sample count for {name}")
        for row in series:
            if (not isinstance(row, list) or len(row) != 5
                    or any(type(x) is not int or not 0 <= x < 2**64 for x in row)
                    or not row[0] or not row[1]):
                raise ValueError(f"invalid counter vector for {name}")


def pairs(rows, selected, jobs):
    order = {}
    for i, row in enumerate(run.schedule(selected, jobs)):
        if i >= run.WARMUPS:
            for key, _, _, _, first in row:
                order.setdefault(key, []).append(first)
    if not isinstance(rows, dict) or rows.keys() != order.keys():
        raise ValueError("unexpected compiler pair or job")
    for key, series in rows.items():
        if (not isinstance(series, list) or len(series) != run.ROUNDS
                or any(not isinstance(x, list) or len(x) != 3 for x in series)):
            raise ValueError(f"bad pair series for {key}")
        left, right, first = zip(*series)
        compare.check_times(list(left), run.ROUNDS, key)
        compare.check_times(list(right), run.ROUNDS, key)
        if list(first) != order[key]:
            raise ValueError(f"pair order differs from schedule for {key}")


def validate(data):
    counters(data["cs-measure"], run.copies("cs", run.CANDIDATES), 3)
    counters(data["bs-measure"], run.copies("bs", run.BASELINES), 3)
    for name, count in (("ca", 9), ("cb", 11)):
        counters(data[name], run.copies("inst", run.CONTROLS), count)

    baseline = run.selected(data["bs-measure"])[1]
    candidates = run.selected(data["cs-measure"])
    chosen = [(baseline, name) for name in dict.fromkeys(candidates)]
    counters(data["reload_counters"], [baseline, *candidates], 21)
    for name in ("crossover", "crossoverreload"):
        pairs(data[name], chosen, run.JOBS)
    rank = run.ordered(data["ca"])
    controls = [(rank[i], rank[-1-i]) for i in range(3)]
    for name in ("holdout2", "retested"):
        pairs(data[name], controls, run.JOBS[:2])
    return chosen, controls, rank


def change(a, b):
    stats = compare.compare(a, b, 5)
    low, high = stats["interval_95_pct"]
    return f"{stats['paired_median_pct']:+.2f} [{low:+.2f}, {high:+.2f}]"


def history_table():
    first, repeat = run.history()
    cutoff = first["runs"] + first["warmups"]
    if (first["runs"], repeat["runs"], first["warmups"]) != (61, 201, 2):
        raise ValueError("unexpected historical round counts")
    if first["pair_order_first_side"] != repeat["pair_order_first_side"][:cutoff]:
        raise ValueError("historical pair schedules differ")
    lines = ["## Original recovery runs against `1462112e`", "",
             "The first 63 schedule rows agree, including both warmups.", "",
             "| Job | First 61 | Repeat, first 61 | Repeat, all 201 |",
             "|---|---:|---:|---:|"]
    for job in run.JOBS:
        cells = []
        for report, count in ((first, 61), (repeat, 61), (repeat, 201)):
            pair = report["results"][f"{run.BASE[:8]}/{job}/{run.TARGET}"]
            cells.append(change(*(pair[side]["build"]["samples_ns"][:count] for side in compare.SIDES)))
        lines.append(f"| {job} | " + " | ".join(cells) + " |")
    return lines


def timing_table(data, selection, jobs, passes):
    lines = ["", "| Left | Right | Job | Pass | Left ms | Right ms | Paired change % [95%] | "
             "Left first % | Right first % | Right W/T/L |",
             "|---|---|---|---|---:|---:|---:|---:|---:|---:|"]
    for left, right in selection:
        for job in jobs:
            for label, source in zip(("Initial", "Reload"), passes, strict=True):
                rows = data[source][f"{left} {right} {job}/{run.TARGET}"]
                a, b, _ = zip(*rows)
                wins = sum(y < x for x, y, _ in rows)
                ties = sum(y == x for x, y, _ in rows)
                split = [median(100 * (y - x) / x for x, y, order in rows if order == side)
                         for side in compare.SIDES]
                lines.append(f"| {left} | {right} | {job} | {label} | {median(a)/1e6:.3f} | "
                             f"{median(b)/1e6:.3f} | {change(a, b)} | {split[0]:+.2f} | "
                             f"{split[1]:+.2f} | {wins}/{ties}/{len(rows)-wins-ties} |")
    return lines


def markdown(data):
    chosen, controls, rank = validate(data)
    lines = ["# Linux x64 compiler file measurements", "",
             "Paired changes are percentages of left-hand time. Negative values favor the right. "
             "Brackets show individual 95% sign intervals. Each placement pass has 61 pairs per job.",
             "", *history_table(), "", "## Selected compiler files", "",
             "The counters are medians of three ofd builds in the screen and 21 after the "
             "second timing pass. Only the candidate files received cache advice.", "",
             "| Selection | File | Cycles, initial → after | Instructions, initial → after | "
             "L1I read misses, initial → after |", "|---|---|---:|---:|---:|"]
    before = {**run.centers(data["bs-measure"]), **run.centers(data["cs-measure"])}
    after = run.centers(data["reload_counters"])
    labels = ("Baseline, upper middle cycles", "Candidate, minimum cycles",
              "Candidate, upper middle cycles", "Candidate, maximum cycles",
              "Candidate, maximum L1I read misses")
    for label, key in zip(labels, (chosen[0][0], *run.selected(data["cs-measure"])), strict=True):
        cells = [f"{a:,} → {b:,}" for a, b in zip(before[key][:3], after[key][:3], strict=True)]
        lines.append(f"| {label} | {key} | " + " | ".join(cells) + " |")
    lines.extend(timing_table(data, chosen, run.JOBS, ("crossover", "crossoverreload")))

    lines += ["", "## Identical candidate files", "",
              "Pearson correlations compare per-file medians from nine and eleven ofd builds.",
              "", "| Group | Files | User cycles | L1I read misses |", "|---|---:|---:|---:|"]
    old, new = run.centers(data["ca"]), run.centers(data["cb"])
    for label, group in (("Untouched", rank[1::2]), ("Advised and warmed", rank[::2])):
        cells = []
        for column in (0, 2):
            value = correlation([old[k][column] for k in group], [new[k][column] for k in group])
            cells.append(f"{value:.4f}")
        lines.append(f"| {label} | {len(group)} | " + " | ".join(cells) + " |")
    touched = ", ".join(f"`{k}`" for pair in controls for k in pair if k in rank[::2])
    lines += ["", "These pairs compare the three lowest and three highest cycle medians. "
              f"Among these six files, {touched} received cache advice."]
    lines.extend(timing_table(data, controls, run.JOBS[:2], ("holdout2", "retested")))
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, help="validate another collection and print tables")
    parser.add_argument("--replay", action="store_true", help="execute the two pinned x64 seeds")
    args = parser.parse_args()
    if args.data:
        text = markdown(load(args.data))
    else:
        for folder, (table, digest) in SAVED.items():
            generated = markdown(load(run.HERE / folder, digest))
            if generated != (run.HERE / table).read_text():
                raise ValueError(f"{table} differs from the saved data")
    if args.replay:
        with tempfile.TemporaryDirectory(prefix="oil-placement-") as tmp:
            builds = run.Builds(Path(tmp).resolve())
            for path in builds.seeds.values():
                for job in run.JOBS:
                    builds.invoke(path, job)
    if args.data:
        print(text, end="")
    else:
        print("Verified both collections, selections, pair schedules and tables.")
        if args.replay:
            print("Verified both pinned seeds, all three inputs and six output images.")


if __name__ == "__main__":
    main()
