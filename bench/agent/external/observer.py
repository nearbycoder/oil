"""Audit a private collection and write only the independent observer's inputs to stdout."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from private import encode, inputs, oracle, require, verify
from run import checked, decode, read


def export(args):
    report = verify(args)
    if report["decision"] == "quarantine":
        return None
    require(report["decision"] == "reviewable", "expected a reviewed private collection")

    # Load the observation policy after verifying its pin. Recheck the bytes
    # read for export against the commitments returned by the audit.
    from observations import HEADER

    root = args.package / "oracle"
    outcomes = report["outcomes"]  # Inserted by the audit in frozen task order.
    files = inputs(root / "cases", outcomes, "json")
    require(oracle(read(root / "salt"), files) == report["suiteSha256"], "private cases changed")
    tasks = []
    for task, outcome in outcomes.items():
        if outcome != "answer":
            continue
        pin = report["replyHashes"][task]
        raw = checked(args.collection / "replies" / f"{task}.raw", pin)
        cases = [{key: case[key] for key in ("id", "args", "stdinHex")}
                 for case in decode(files[task])["cases"]]
        tasks.append(dict(task=task, replySha256=pin, replyHex=raw.hex(), cases=cases))
    return {"schema": "oil.private.observer.v1", **{k: report[k] for k in HEADER}, "tasks": tasks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.set_defaults(mode="audit")
    parser.add_argument("package", type=Path)
    parser.add_argument("collection", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("--trial-sha256", required=True)
    parser.add_argument("--review-sha256", required=True)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--scorer", type=Path, required=True)
    args = parser.parse_args()
    try:
        packet = export(args)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError):
        # Validation errors can contain private paths, JSON keys or values.
        print("Rejected evidence. Run private.py audit on the custodian host for details.", file=sys.stderr)
        return 2
    if packet is None:
        print("Quarantined collection. No observer inputs exported.", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(encode(packet))
    return 0


if __name__ == "__main__":
    sys.exit(main())
