"""Audit both nine-task runs and show how launch order affected the directory walks."""

import argparse
import json
from pathlib import Path
from statistics import median

from . import replay


def order_rows(samples):
    for run, cases in enumerate(samples, 1):
        for task in ("usage", "apparent", "allfiles", "find"):
            trials = cases[task]
            for peer in ("B", "N"):
                for earlier in (True, False):
                    gaps = [trial["O"][0] - trial[peer][0] for trial in trials
                            if (list(trial).index("O") < list(trial).index(peer)) == earlier]
                    if len(gaps) * 2 != len(trials):
                        raise ValueError("unbalanced peer order")
                    wins = sum(x < 0 for x in gaps)
                    ties = gaps.count(0)
                    yield (run, task, peer, earlier, wins, ties, len(gaps) - wins - ties,
                           median(gaps), replay.study.compare.interval(gaps))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    pins = json.loads((args.directory / "pins.json").read_bytes(),
                      object_pairs_hook=replay.study.compare.unique_keys)
    revision = pins["build"]["revision"]
    with replay.protocol(pins, revision, pins["rounds"]) as plan:
        samples = replay.study.verify(replay.study.read(args.directory))
    print(f"# Relative launch order at `{revision}`\n")
    print("Wall times are Oil minus peer in ms. Earlier and later refer to the order of"
          " these two programs within a round. These descriptive splits include different"
          " positions for the third program. The individual 95% sign intervals do not"
          " account for multiple comparisons or correlation between rounds.\n")
    print("| Run | Task | Peer | Oil ran | Wins / ties / losses | Paired median [95% interval] | Outcome |")
    print("|---:|---|---|---|---:|---:|---|")
    for run, task, side, early, wins, ties, losses, gap, interval in order_rows(samples):
        peer = Path(plan["cases"][task]["commands"][side][0]).name
        print(f"| {run} | {task} | {peer} | {'earlier' if early else 'later'} |"
              f" {wins} / {ties} / {losses} | {gap / 1e6:+.4f} {replay.study.bounds(interval)} |"
              f" {replay.verdict(interval)} |")


if __name__ == "__main__":
    main()
