"""Render the retained clean/first pairs, including losses and diagnostic runs."""
import json
from pathlib import Path
from statistics import median
import sys

from .run import MODES, WARMUP, fixtures, prior, schedule, verify


def main():
    result = json.loads(Path(sys.argv[1]).read_bytes())
    verify(result)
    print("# BUILD-1 pairs by input form and project size")
    print()
    print("Times are medians in milliseconds. Total adds preparation and first within each pair.")
    print("P95 covers the first request alone. Speedup divides clean by total within each pair")
    print("and gives the median with its 95% sign interval. Wins count total below clean.")
    print("A dash denotes an aggregate or a rejection. Cold ignores the parent.")
    order = list(schedule())[WARMUP:]
    for mode in MODES:
        for project in fixtures.PROJECTS:
            key = f"{mode}/{project}"
            print()
            print(f"## {mode.capitalize()} on {project}")
            print()
            print("| Edit | Reused | Parent | Prep | Clean | First | P95 | Total | Repeat | Cold | Speedup | Wins |")
            print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
            for edit in ("valid", "transitive", "rejected", *prior.EDITS):
                data = result["summary"][key][edit]
                parent, prep, clean, first, repeat, cold = data["medianMs"]
                total = data["withPreparationMs"]
                ratio, lo, hi = data["withPreparationRatio"]
                count = result["reuse"][key + "/" + edit]["first"] if edit in prior.EDITS else None
                print(f"| {edit} | {count if count is not None else '—'} | {parent:.3f} | {prep:.3f} | "
                      f"{clean:.3f} | {first:.3f} | {data['firstP95Ms']:.3f} | {total:.3f} | "
                      f"{repeat:.3f} | {cold:.3f} | {ratio:.3f} [{lo:.3f}, {hi:.3f}] | "
                      f"{data['withPreparationWins']}/{data['n']} |")
            print()
            for side in (False, True):
                ratios = []
                for i, jobs in enumerate(order, WARMUP):
                    for m, p, edit, first_side in jobs:
                        if m == mode and p == project and first_side == side and edit in prior.GROUPS["valid"]:
                            row = result["samplesNs"][key + "/" + edit][i]
                            ratios.append(row[2] / (row[1] + row[3]))
                assert len(ratios) == len(order) * len(prior.GROUPS["valid"]) // 2
                print(f"With {'the session' if side else 'clean'} first, the median paired speedup"
                      f" was {median(ratios):.3f}× across {len(ratios)} valid edits.")


if __name__ == "__main__":
    main()
