"""Compare real CLI executables to native references on trusted, isolated input fixtures."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from fixtures import normalize, prepare

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "tests/cases"
BIN = ROOT / "out/bin"
PEERS = {"ogrep": "rg", "ofd": "fd", "odu": "du", "ojq": "jq", "oawk": "gawk"}
ENV = {"LC_ALL": "C", "PATH": os.environ["PATH"], "HOME": "/nonexistent", "TZ": "UTC"}


def execute(binary, spec, root):
    return subprocess.run(
        [binary, *spec["args"]],
        env=ENV,
        cwd=root,
        input=spec.get("stdin", "").encode(),
        capture_output=True,
        timeout=5,
        check=False,
    )


def experiment(name, case, native_only):
    with tempfile.TemporaryDirectory(prefix="oil-conformance-") as folder:
        root = Path(folder)
        prepare(root, case)
        oracle = execute(PEERS[name], case, root)
        if oracle.returncode != case["status"]:
            raise ValueError(
                f"Native result changed for {case['name']}: expected {case['status']}, got {oracle.returncode} ({oracle.stderr[:160]!r})"
            )
        if native_only:
            return None
        try:
            oil = execute(BIN / name, case, root)
        except subprocess.TimeoutExpired:
            return {"error": "timeout"}
        if oil.returncode == oracle.returncode and normalize(
            oil.stdout, case.get("sort")
        ) == normalize(oracle.stdout, case.get("sort")):
            return None
        return {
            "expected": oracle.returncode,
            "actual": oil.returncode,
            "native_stdout": repr(oracle.stdout[:200]),
            "oil_stdout": repr(oil.stdout[:200]),
            "diagnostic": repr(oil.stderr[:200]),
        }


def run(only, native_only, pattern=None):
    report = {}
    for path in sorted(SUITE.glob("*.json")):
        tool = path.stem.split("-")[0]
        if only and tool not in only:
            continue
        cases = json.loads(path.read_text())
        if pattern:
            cases = [spec for spec in cases if pattern.casefold() in spec["name"].casefold()]
            if not cases:
                continue
        failures = {}
        seen = set()
        for spec in cases:
            name = spec["name"]
            if name in seen:
                raise ValueError(f"Duplicate scenario: {name}")
            seen.add(name)
            issue = experiment(tool, spec, native_only)
            if issue:
                failures[name] = issue
        report[path.stem] = {
            "cases_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "reference": PEERS[tool],
            "total": len(cases),
            "passed": len(cases) - len(failures),
            "failures": failures,
        }
    if not report:
        raise ValueError("no cases selected")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", choices=list(PEERS), action="append")
    parser.add_argument(
        "--native-only", action="store_true", help="validate recorded statuses without running Oil"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--case", help="only run names containing this substring")
    parser.add_argument(
        "--baseline", type=Path, help="fail if new differences appear or the case set changed"
    )
    args = parser.parse_args()
    if args.baseline and (args.case or args.native_only or args.tool):
        parser.error("baseline comparison requires the full suite")
    results = run(args.tool, args.native_only, args.case)
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for name, group in results.items():
            print(f"{name}: {group['passed']}/{group['total']}")
            for case, failure in group["failures"].items():
                print(" ", case, failure)
    if args.baseline:
        baseline = json.loads(args.baseline.read_text())
        if results.keys() != baseline.keys():
            raise SystemExit("Suite membership changed")
        for group, row in results.items():
            prior = baseline[group]
            if prior["cases_sha256"] != row["cases_sha256"]:
                raise SystemExit(f"Fixture changes in {group} require a new baseline")
            for case, failure in row["failures"].items():
                if (
                    prior["failures"].get(case) != failure
                    or failure.get("error")
                    or failure.get("actual", 0) < 0
                ):
                    raise SystemExit(f"Regression in {group}, {case}")
    else:
        raise SystemExit(int(any(row["failures"] for row in results.values())))
