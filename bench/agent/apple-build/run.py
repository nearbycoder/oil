"""Stage pinned files locally, collect on one trusted Apple silicon host and summarize."""
import argparse
import hashlib
import json
import random
import subprocess
import tempfile
from importlib import import_module
from pathlib import Path

from bench.agent.regression import compare
from bench import selfhost

cost = import_module("bench.agent.compiler-cost.run")
HERE = Path(__file__).resolve().parent
REVISIONS = {"old": "1462112ec78cf6fb10185046fe16157f439fb0ae",
             "pre": "1e15b7d97d62c6eced45703ae68a90f9b86b57bf",
             "new": "90b6e9ec7edc34bef886fd11d4800dc83a3d68ea"}
CASES = ("records", "oil", "many_functions-forward", "fanout", "ojq")
WARMUPS, RUNS = 2, 61


def prepare(root):
    reference = json.loads((HERE.parent / "recovery/record-options.json").read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        cases, _ = cost.prepare(Path(tmp))
    plan = {"arguments": {}, "images": {}, "files": {}, "revisions": REVISIONS,
            "rebuilds": {}, "warmups": WARMUPS, "runs": RUNS, "rounds": []}

    def add(name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        plan["files"][name] = hashlib.sha256(data).hexdigest()

    add("measure.py", (HERE / "measure.py").read_bytes())
    for name, sha in REVISIONS.items():
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            selfhost.archive(d, sha, {"bootstrap/seeds/oil-macos-arm64", "bootstrap/oil.oil", "bootstrap/SHA256SUMS"})
            hashes = {f: h for h, f in (line.split() for line in (d / "bootstrap/SHA256SUMS").read_text().splitlines())}
            add(name + "/seed", (d / "bootstrap/seeds/oil-macos-arm64").read_bytes())
            if plan["files"][name + "/seed"] != hashes["seeds/oil-macos-arm64"]:
                raise ValueError("manifest mismatch")
            (root / name / "seed").chmod(0o700)
            add(name + "/oil.oil", (d / "bootstrap/oil.oil").read_bytes())
            plan["rebuilds"][name] = {target: hashes["seeds/oil-" + target] for target in compare.TARGETS}
    for name in CASES:
        files = cases[name].files
        expected = reference["inputs"][name]
        if list(files) != expected["files"] or cost.identity(b"\n".join(files.values()))["sha256"] != expected["sha256"]:
            raise ValueError("input drift on " + name)
        plan["arguments"][name] = list(files)
        for path, data in files.items():
            add(f"inputs/{name}/{path}", data)
        for target in compare.TARGETS:
            job = f"{name}/{target}"
            plan["images"][job] = reference["outputs"][job]["sha256"]
    rng = random.Random(73547)
    for _ in range(RUNS + WARMUPS):
        jobs = list(plan["images"])
        rng.shuffle(jobs)
        plan["rounds"].append([[job, rng.sample(list(REVISIONS), 3)] for job in jobs])
    (root / "plan.json").write_text(json.dumps(plan, sort_keys=True) + "\n")
    return plan


def collect(root, host):
    if not host or host.startswith("-"):
        raise ValueError("expected SSH host")
    package = subprocess.check_output(["tar", "-C", root, "-czf", "-", "."])
    remote = """set -eu
test "$(uname -sm)" = "Darwin arm64"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -C "$work" -xzf -
cd "$work"
python3 -IB measure.py"""
    return subprocess.run(["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, remote],
                          input=package, stdout=subprocess.PIPE, check=True).stdout


def check(root, plan, report):
    if (report.get("schema") != "oil.apple-build.v1" or report.get("machine") != "arm64"
            or report["plan_sha256"] != selfhost.sha((root / "plan.json").read_bytes())
            or set(report["drivers"]) != set(REVISIONS)):
        raise ValueError("report does not describe this experiment")
    for name, digest in report["drivers"].items():
        compare.check_hash(digest, name)
    rounds = report["rounds_ns"]
    for order, row in zip(plan["rounds"], rounds, strict=True):
        if list(row) != [key for key, _ in order]:
            raise ValueError("job order mismatch")
        for job, names in order:
            if list(row[job]) != names:
                raise ValueError("compiler order mismatch")
            compare.check_times(list(row[job].values()), len(names), job)
    print("| Target build | 1462112e ms | 1e15b7d9 ms | 90b6e9ec ms | New vs 1462112e % | New vs 1e15b7d9 % |")
    print("|---|---:|---:|---:|---:|---:|")
    for key in plan["images"]:
        samples = {n: [row[key][n] for row in rounds[WARMUPS:]] for n in REVISIONS}
        a, b = [compare.compare(samples[n], samples["new"], 5) for n in ("old", "pre")]
        def delta(data):
            low, high = data["interval_95_pct"]
            return f"{data['paired_median_pct']:+.2f} [{low:+.3f}, {high:+.3f}]"
        print(f"| `{key}` | {a['before_ms']:.3f} | {b['before_ms']:.3f} | {b['after_ms']:.3f} | {delta(a)} | {delta(b)} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", help="collect a fresh study on this SSH host")
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        plan = prepare(root)
        if args.host:
            if args.report.exists():
                parser.error("choose a new report path")
            raw = collect(root, args.host)
        else:
            raw = args.report.read_bytes()
        check(root, plan, json.loads(raw, object_pairs_hook=compare.unique_keys))
        if args.host:
            with args.report.open("xb") as output:
                output.write(raw)


if __name__ == "__main__":
    main()
