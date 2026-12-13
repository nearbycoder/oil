"""Check measurements and print medians of per-trial throughput and latency."""
import argparse
import json
import math
import sys
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run import BASE, BUILD, CASES, CHECK, NOTES, QUERY, REPEATS, ROOT, SEED, TARGET, WARMUP
from run import digest, reference, requests


def verify(data, sources=False):
    assert data["schema"] == "oil.sql.http.v1" and data["baseline"] == BASE
    assert data["seed"] == "3c45b8a170fbe73586cb9d4ca3149a0aac1709f2f6a37ccdfc812a511fc0ec58"
    assert data["check"] == CHECK and data["build"] == [*BUILD, "SOURCES", "-o", "NEW", *TARGET]
    assert data["machine"] == "x86_64" and set(data["servers"]) == {"pg", "mysql"}
    assert data["repeats"] == REPEATS and data["warmup"] == WARMUP
    assert data["cases"] == {k: list(v) for k, v in CASES.items()}
    if sources:
        assert data["seed"] == digest(reference("bootstrap/" + SEED))
    for name in ("query", "before", "after"):
        image = data["images"][name]
        assert image["check"]["ok"] and image["check"]["diagnostics"] == []
        paths = QUERY if name == "query" else NOTES
        assert list(image["sources"]) == [p.relative_to(ROOT).as_posix() for p in paths]
        if sources:
            for path, sha in image["sources"].items():
                current = reference(path) if name == "before" else (ROOT / path).read_bytes()
                assert digest(current) == sha, path
    expected = []
    for engine in ("pg", "mysql"):
        for case, (_, _, _, size) in CASES.items():
            jobs = requests(case, size)
            assert data["workloads"][case] == {
                "requests": digest(b"".join(x[0] for x in jobs)),
                "responses": digest(b"".join(x[1] for x in jobs))}
            for trial in range(REPEATS):
                order = ("before", "after") if trial % 2 == 0 else ("after", "before")
                for image in (("after",) if case == "queued" else order):
                    expected.append((engine, case, trial, image))
    runs = data["runs"]
    assert expected == [(r["db"], r["case"], r["trial"], r["image"]) for r in runs]
    for run in runs:
        work = run["latencyNs"]
        clients, _, _, count = CASES[run["case"]]
        assert len(work) == count and all(type(x) is int and 0 < x <= run["elapsedNs"] for x in work)
        assert sum(work) <= run["elapsedNs"] * clients
    return runs


def summary(runs, engine, case, image):
    def percentile(values, p):
        return sorted(values)[math.ceil(len(values) * p / 100) - 1] / 1000

    rows = [r for r in runs if (r["db"], r["case"], r["image"]) == (engine, case, image)]
    if not rows:
        return "—"
    rates = [len(r["latencyNs"]) * 1e9 / r["elapsedNs"] for r in rows]
    latencies = [median(percentile(r["latencyNs"], p) for r in rows) for p in (50, 95, 99)]
    health = median(percentile(r["latencyNs"][1::8], 95) for r in rows) if case == "mixed" else None
    values = [median(rates), *latencies]
    if health is not None:
        values.append(health)
    return " / ".join(f"{x:,.0f}" for x in values)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, default=[HERE / f"run-{i}.json" for i in (1, 2)])
    parser.add_argument("--sources", action="store_true", help="also compare the measured checkout to local sources")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions")
    for path in args.paths:
        data = json.loads(path.read_text())
        runs = verify(data, args.sources)
        print(path.name, len(runs), "trials,", sum(len(r["latencyNs"]) for r in runs), "measured requests")
        print("| Engine | Workload | Before | After |")
        print("|---|---|---:|---:|")
        for engine in ("pg", "mysql"):
            for case in CASES:
                fields = [summary(runs, engine, case, image) for image in ("before", "after")]
                print("|", engine, "|", case, "|", " | ".join(fields), "|")
