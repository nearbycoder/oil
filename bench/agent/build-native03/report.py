"""Render each pair class and edit directly from the collected samples."""
import json
from pathlib import Path
from statistics import median
import sys

from .run import EDITS, GROUPS, MODES, WARMUP, fixtures, schedule, verify_samples


def bounds(values):
    middle, low, high = values
    return f"{middle:+.3f} [{low:+.3f}, {high:+.3f}]"


def main():
    result = json.loads(Path(sys.argv[1]).read_bytes())
    verify_samples(result)
    print("# First edits by input form and project")
    print()
    print("Times are milliseconds. Parent, preparation, clean, first, repeat and cold are")
    print("separate medians. The two differences are medians of within-round differences")
    print("from clean, with 95% sign intervals. Negative favors the session. Wins count")
    print("strictly faster pairs including preparation. P95 covers the first request alone.")
    print("A dash in the reuse column denotes a group or a compiler rejection.")
    print()
    print(f"Session startup median across measured rounds was {median(result['startupNs'][WARMUP:])/1e6:.3f} ms.")
    order = list(schedule())[WARMUP:]
    for mode in MODES:
        for project in fixtures.PROJECTS:
            key = f"{mode}/{project}"
            print()
            print(f"## {mode.capitalize()} inputs on {project}")
            print()
            print("| Edit | Reused | Parent | Prep | Clean | First | P95 | Repeat | Cold | "
                  "First − clean | First + prep − clean | Wins |")
            print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
            for edit in ("valid", "transitive", "rejected", *EDITS):
                stats = result["summary"][key][edit]
                parent, prepare, clean, first, repeat, cold = stats["medianMs"]
                hits = result["reuse"][key + "/" + edit]["first"] if edit in EDITS else None
                print(f"| {edit} | {hits if hits is not None else '—'} | {parent:.3f} | {prepare:.3f} | "
                      f"{clean:.3f} | {first:.3f} | {stats['firstP95Ms']:.3f} | {repeat:.3f} | "
                      f"{cold:.3f} | {bounds(stats['deltaMs'])} | {bounds(stats['withPreparationDeltaMs'])} | "
                      f"{stats['withPreparationWins']}/{stats['n']} |")
            print()
            for side in (False, True):
                delta = []
                for i, jobs in enumerate(order, WARMUP):
                    for m, p, edit, first_side in jobs:
                        if m == mode and p == project and first_side == side and edit in GROUPS["valid"]:
                            row = result["samplesNs"][key + "/" + edit][i]
                            delta.append((row[1] + row[3] - row[2]) / 1e6)
                assert len(delta) == len(order) * len(GROUPS["valid"]) // 2
                print(f"With {'the session' if side else 'clean'} first, valid edits including preparation "
                      f"differed from clean by {median(delta):+.3f} ms across {len(delta)} pairs.")


if __name__ == "__main__":
    main()
