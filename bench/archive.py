"""Convert the captured chart ledger to the Pages data file without estimating Oil results."""

import csv
import json
from pathlib import Path


def reference(row):
    rival, case = row["rival"], row["workload"].lower()
    if rival not in ("best rival", "rival"):
        return rival
    if row["tab"] == "rivals":
        if case.startswith(("git grep", "bsd grep")):
            return case.split(" · ")[0]
        return case.split()[0]
    if row["tool"] == "bdu" and case.startswith("gnu du"):
        return "gnu du"
    if row["tool"] == "bdu" and not case.startswith("peak rss"):
        return case.split()[0]
    return case.split(" · ")[-1]


def rows():
    with Path(__file__).with_name("targets.csv").open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            yield dict(
                row, peer=reference(row), blood=float(row["blood"]), baseline=float(row["baseline"])
            )


if __name__ == "__main__":
    print(json.dumps(list(rows()), ensure_ascii=False))
