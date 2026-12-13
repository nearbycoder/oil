"""Check each native report and show the launch-order groups separately."""
from importlib import import_module
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3]))
suite = import_module("bench.agent.apple-tools.run")


def split(report, first):
    # Each workload has 30 observations per order. Keep each case's own
    # observation sequence when handing those pairs to the original estimator.
    raw = report["rounds"][suite.measure.WARMUPS:]
    groups = {name: [] for name in report["summary"]}
    for row in raw:
        for pair in row:
            if pair[1] == first:
                groups[pair[0]].append(pair)
    if any(len(group) != 30 for group in groups.values()):
        raise ValueError("expected exactly 30 pairs per workload and order")
    return suite.measure.summarize(groups, [[]] * suite.measure.WARMUPS +
                                   list(zip(*groups.values(), strict=True)))


def main():
    with tempfile.TemporaryDirectory() as work:
        plan = suite.prepare(Path(work) / "suite")
        for name, seed in (("one", 30301), ("two", 30302)):
            report = json.loads((HERE / (name + ".json")).read_bytes(),
                                object_pairs_hook=suite.compare.unique_keys)
            if report["seed"] != seed or report["runs"] != 60:
                raise ValueError("wrong schedule")
            checked = suite.analyze(plan, report)
            print(f"## Run {name}\n")
            suite.table(report, checked)
            print("\nPaired median percentage change [95% interval] in each 30-pair group.\n")
            print("| Workload | Oil first | Oil second |")
            print("|---|---:|---:|")
            a, b = split(report, "oil"), split(report, "native")
            for task in checked:
                cells = [task]
                for group in (a, b):
                    result = group[task]
                    lo, hi = result["interval_95_pct"]
                    cells.append(f"{result['paired_median_pct']:+.2f} [{lo:+.2f}, {hi:+.2f}] {result['status']}")
                print("| " + " | ".join(cells) + " |")
            if name == "one":
                print()


if __name__ == "__main__":
    main()
