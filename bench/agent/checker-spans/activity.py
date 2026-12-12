"""Sample Linux CPU accounting separately and summarize the timed window."""

import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIELDS = "utc,cpu,user,nice,system,idle,iowait,irq,softirq,steal"
CPUS = ("cpu4", "cpu20")


def record(report, output):
    # Independent observer on another physical core. The report stays empty
    # until measurement and any separate counter pass have finished.
    with output.open("x") as out:
        print(FIELDS, file=out, flush=True)
        while True:
            now = datetime.now(timezone.utc).isoformat()
            for line in Path("/proc/stat").read_text().splitlines():
                fields = line.split()
                if fields and fields[0] in CPUS:
                    print(",".join([now, *fields[:9]]), file=out, flush=True)
            if report.exists() and report.stat().st_size:
                break
            time.sleep(1)


def busy(rows):
    (_, a), (_, b) = rows[0], rows[-1]
    delta = [y - x for x, y in zip(a, b, strict=True)]
    return 100 * (1 - (delta[3] + delta[4]) / sum(delta))


def summarize(report, activity):
    blocks = report["blocks"]
    start, mid, end = (datetime.fromisoformat(s["utc"]) for s in (blocks[0], blocks[32], report["end"]))
    samples = {cpu: [] for cpu in CPUS}
    with activity.open() as fp:
        reader = csv.reader(fp)
        if next(reader) != FIELDS.split(","):
            raise ValueError("unexpected CPU data columns")
        for stamp, cpu, *values in reader:
            now = datetime.fromisoformat(stamp)
            if start <= now <= end:
                samples[cpu].append((now, list(map(int, values))))
    result = {}
    for cpu, rows in samples.items():
        if len(rows) < 2 or any(len(v) != 8 for _, v in rows):
            raise ValueError(f"incomplete CPU data for {cpu}")
        result[cpu] = {"samples": len(rows), "seconds": (rows[-1][0] - rows[0][0]).total_seconds(),
                       "window_seconds": (end - start).total_seconds(),
                       "busy_pct": busy(rows),
                       "first_half_pct": busy([row for row in rows if row[0] < mid]),
                       "second_half_pct": busy([row for row in rows if row[0] >= mid])}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="sample CPUs 4 and 20 until the report is written")
    parser.add_argument("report", type=Path, nargs="?", default=HERE / "raw.json")
    parser.add_argument("activity", type=Path, nargs="?", default=HERE / "cpu.csv")
    args = parser.parse_args()
    if args.record:
        record(args.report, args.activity)
    else:
        print(json.dumps(summarize(json.loads(args.report.read_bytes()), args.activity), indent=2))


if __name__ == "__main__":
    main()
