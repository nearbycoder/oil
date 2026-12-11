"""Compare complete general CLI runs. Emit current misses and submit new regressions to CI."""

import argparse
import json
import statistics
from pathlib import Path

BASE = Path(__file__).parent / "results" / "commands.json"


def wall(tool):
    samples = [sample[0] for sample in tool["samples"]]
    if not samples or min(samples) <= 0 or statistics.median(samples) != tool["median"][0]:
        raise ValueError("Invalid wall measurements")
    return tool["median"][0]


def analyze(current, previous, margin):
    meta = current["environment"]
    for key in ("cpu", "core", "suite", "runs", "warmups"):
        if meta[key] != previous["environment"][key]:
            raise ValueError(f"Incompatible {key}")
    if meta["suite"] != "commands" or current["results"].keys() != previous["results"].keys():
        raise ValueError("Use complete general-command studies")
    for task, row in current["results"].items():
        old = previous["results"][task]
        tools = row["tools"]
        (peer,) = [k for k in tools if k.startswith("b")]
        if row["sha256"] != old["sha256"] or tools.keys() != old["tools"].keys():
            raise ValueError(f"Different output or participants for {task}")
        for k, tool in tools.items():
            if (
                tool["command"] != old["tools"][k]["command"]
                or len(tool["samples"]) != meta["runs"]
            ):
                raise ValueError(f"Different command or sample count for {task}")
        oil, blood = wall(tools["oil"]), wall(tools[peer])
        prior = wall(old["tools"]["oil"])
        was_ahead = prior < wall(old["tools"][peer])
        yield dict(
            task=task,
            oil_ms=oil,
            blood_ms=blood,
            gap_ms=round(oil - blood, 6),
            ahead=oil < blood,
            change_pct=round(100 * (oil / prior - 1), 2),
            regression=oil > prior * (1 + margin / 100) or (was_ahead and oil >= blood),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", nargs="?", type=Path, default=BASE)
    parser.add_argument("--baseline", type=Path, default=BASE)
    parser.add_argument(
        "--margin", type=float, default=5, help="Oil wall time noise allowance in percent"
    )
    parser.add_argument("--require-wins", action="store_true")
    args = parser.parse_args()
    rows = list(
        analyze(
            json.loads(args.run.read_text()), json.loads(args.baseline.read_text()), args.margin
        )
    )
    print(json.dumps(sorted(rows, key=lambda r: -r["gap_ms"]), indent=2))
    raise SystemExit(
        int(any(r["regression"] or (args.require_wins and not r["ahead"]) for r in rows))
    )
