"""Require two winning runs for the strict Linux x64 images of a candidate commit."""

import argparse
import json
from pathlib import Path

from . import replay


def blockers(samples):
    # study.verify has already verified both schedules and every measurement.
    for i, tasks in enumerate(samples, 1):
        for task in replay.FOCUS:
            for side, peer in (("B", "Blood"), ("N", "native")):
                interval = replay.study.paired(tasks[task], side)["interval"]
                result = replay.verdict(interval)
                if result != "Oil faster":
                    yield f"Run {i} {task} vs {peer} {replay.study.bounds(interval)} ms ({result})"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, help="local commit hash to build")
    parser.add_argument("--directory", type=Path, default=Path(__file__).parent / "v0.2.0" / "nine")
    args = parser.parse_args()
    pins = json.loads((args.directory / "pins.json").read_bytes(),
                      object_pairs_hook=replay.study.compare.unique_keys)
    rounds = pins["rounds"]
    if type(rounds) is not int or rounds < 36 or rounds % len(replay.lab.ORDERS):
        parser.error("expected at least six complete order blocks per run")
    measured = pins["build"]["revision"]
    replay.study.compare.check_hash(measured, "revision", 40)
    with replay.protocol(pins, measured, rounds):
        samples = replay.study.verify(replay.study.read(args.directory))
        failures = list(blockers(samples))
    candidate = replay.resolve(args.candidate)
    images = replay.pin(candidate, rounds)["images"]
    for name, image in images.items():
        if image != pins["images"][name]:
            failures.append(f"{name} changed since {measured}. Repeat the comparison.")
    if failures:
        parser.exit(1, "\n".join(failures) + "\n")
    print(f"{candidate} matches all five strict images at {measured}. "
          f"Both peers beaten on all five required workloads in both runs ({rounds} rounds each).")


if __name__ == "__main__":
    main()
