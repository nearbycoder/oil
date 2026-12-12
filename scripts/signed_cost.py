"""Prepare paired build charts from frozen reports, without requiring Git history."""

import hashlib
from importlib import import_module
import json
from pathlib import Path

from bench.agent.recovery import check as recovery

check = import_module("bench.agent.signed-cost.check")
run = check.run
ROOT = Path(__file__).resolve().parents[1] / "bench" / "agent"
PINS = {
    "raw.json": "1918ea857f79cdded3445ba6039d0f88edfe89ce6a651561db588d274eef4122",
    "steps.json": "684eb287f811746e708c7897ca572e84747b2d11836ccd7da5b259a6db250463",
}
CANDIDATE = "1e15b7d97d62c6eced45703ae68a90f9b86b57bf"
RECOVERY_SHA = "cac0158756d83865e89fcf35f1cb18fbc7b4bd02fac03f4a4940bacfa5f091d5"
FIRST_SHA = "fbd08041141e7bb74dab525d7a75af609ba03f634ce2758268bcf8070d261f9f"
RECORD_COMPILER = "b1a4951444b296f18ebd6a9e76b06e5aaf37b568"
RECORD_SHA = "f38901725e8c032ae348272e420010da68799399ff3aca392445810be19b262a"


def read_pinned(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"review build regression captions for changed {path}")
    return json.loads(data, object_pairs_hook=check.compare.unique_keys)


def build_rows(data, suite, jobs, runs=run.RUNS):
    # The same checker as results.md verifies every shuffled round, both
    # warmups and each metric. Only unmodified compiler times go on the site.
    results = check.analyze_suite(data, suite, jobs, expected_runs=runs)["results"]
    columns = ("before_ms", "after_ms", "paired_median_pct", "interval_95_pct", "losses")
    return {job: {key: metrics["build"][key] for key in columns}
            for job, metrics in results.items()}


def recovery_rows(data, earlier, candidate, runs=run.RUNS):
    # A Pages build may have no Git history. Pin the full report bytes,
    # verify the runner's own checksum, and match both previous compilers.
    pairs = {base[:8]: [base, candidate] for base in recovery.run.BASELINES}
    recovery.check_host(data["environment"])
    if (data["schema"] != recovery.run.SCHEMA or data["smoke"] is not False
            or data["failures"] != [] or data["candidate"] != candidate
            or data["content_sha256"] != recovery.run.digest(data)
            or data["pairs"] != pairs or data["phases"] != list(run.integrated.PHASES)
            or any(data[k] != earlier[k] for k in ("inputs", "outputs", "source_revision", "original_sha256"))
            or any(data["compilers"][rev] != earlier["compilers"][rev] for rev in recovery.run.BASELINES)):
        raise ValueError("mismatched recovery evidence")
    # This run has the same timing fields and seed as the default suite.
    # Check one shuffled 68-job schedule before splitting the baselines.
    results = build_rows(data, "default", recovery.run.matrix(data), runs)
    return {"candidate": candidate, "runs": runs, "pairs": pairs, "results": results}


def charts():
    raw, steps = (read_pinned(ROOT / "signed-cost" / name, sha) for name, sha in PINS.items())
    original = read_pinned(ROOT / "compiler-cost/raw.json", run.integrated.ORIGINAL_SHA)
    for report, pairs in ((raw, run.PAIRS), (steps, run.STEPS)):
        if (report["failures"] or report["pairs"] != pairs
                or report["original_sha256"] != run.integrated.ORIGINAL_SHA
                or report["source_revision"] != original["source_revision"]
                or report["environment"]["affinity"] != [6]
                or report["environment"]["filesystem"] != "btrfs"):
            raise ValueError("unexpected build experiment")
    focus = run.jobs(run.FOCUS, ("linux-x64",))
    if (raw["inputs"] != original["inputs"] or raw["outputs"] != original["outputs"]
            or steps["inputs"] != {job: raw["inputs"][job] for job in run.FOCUS}
            or steps["outputs"] != {job: raw["outputs"][job] for job in focus}):
        raise ValueError("changed build fixtures")
    return {
        "runs": run.RUNS,
        "default": build_rows(raw["default"], "default", run.jobs(raw["inputs"])),
        "steps": build_rows(steps["steps"], "steps", [f"{step}/{key}" for step in run.STEPS for key in focus]),
        "signed": build_rows(raw["signed"], "signed", run.jobs(run.EXTRAS)),
        "recovery": recovery_rows(read_pinned(ROOT / "recovery/raw.json", RECOVERY_SHA), raw, CANDIDATE),
        "first": recovery_rows(read_pinned(ROOT / "recovery/record-checks-first.json", FIRST_SHA),
                               raw, RECORD_COMPILER, 61),
        "records": recovery_rows(read_pinned(ROOT / "recovery/record-checks.json", RECORD_SHA),
                                 raw, RECORD_COMPILER),
    }


if __name__ == "__main__":
    print(json.dumps(charts(), separators=(",", ":"), allow_nan=False))
