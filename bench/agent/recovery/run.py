"""Compare one trusted local Oil revision with two baselines on 34 fixed builds."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
import time
from importlib import import_module
from pathlib import Path

from bench import selfhost
from bench.agent.regression import compare
from bench.language import run as language
from bootstrap.tests.targets.check_elf import check_elf

signed = import_module("bench.agent.signed-cost.run")
integrated = signed.integrated
original = signed.original

BASELINES = (signed.BASE, signed.CURRENT)
RUNS = (integrated.RUNS, signed.RUNS)
WARMUPS, SEED = integrated.WARMUPS, integrated.RANDOM_SEED
METRICS = ("build", *integrated.PHASES)
SCHEMA = "oil.compiler-recovery.v1"


def verify_commit(candidate):
    compare.check_hash(candidate, "candidate commit", 40)
    if candidate in (*BASELINES, *original.REVISIONS):
        raise ValueError("choose a distinct candidate commit")
    commit = subprocess.check_output(
        ["git", "--no-replace-objects", "rev-parse", "--verify", candidate + "^{commit}"],
        cwd=selfhost.ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, text=True
    ).strip()
    if commit != candidate:
        raise ValueError("candidate must be a full commit ID")


def compiler(work, revision):
    root = work / revision
    selfhost.archive(root, revision, {"bootstrap/oil.oil", "bootstrap/SHA256SUMS", *integrated.SEEDS.values()})
    manifest = (root / "bootstrap/SHA256SUMS").read_bytes()
    entries = [line.split() for line in manifest.decode("ascii").splitlines()]
    source = (root / "bootstrap/oil.oil").read_bytes()
    probe = integrated.instrument(source.decode())
    (root / "probe.oil").write_bytes(probe)
    info = {"source": original.identity(source), "probe_source": original.identity(probe),
            "manifest_sha256": selfhost.sha(manifest)}
    for target, path in integrated.SEEDS.items():
        seed = (root / path).read_bytes()
        if [h for h, p in entries if p == path.removeprefix("bootstrap/")] != [selfhost.sha(seed)]:
            raise ValueError(f"{revision}/{target}: seed manifest mismatch")
        check_elf(seed, target)
        info[target] = original.identity(seed)
    (root / original.SEED).chmod(0o700)
    return info


def prepare(work, candidate):
    verify_commit(candidate)
    data = integrated.ORIGINAL.read_bytes()
    if selfhost.sha(data) != integrated.ORIGINAL_SHA:
        raise ValueError("original compiler-cost report changed")
    saved = json.loads(data, object_pairs_hook=compare.unique_keys)
    cases, inputs = original.prepare(work)
    if any(saved[k] != v for k, v in inputs.items()):
        raise ValueError("original fixtures changed")
    if len(cases) != 17 or set(signed.jobs(cases)) != saved["outputs"].keys():
        raise ValueError("expected all 34 original builds")
    compilers = {rev: compiler(work, rev) for rev in (*BASELINES, candidate)}
    return cases, {
        "schema": SCHEMA, "candidate": candidate, "compilers": compilers,
        "pairs": {base[:8]: [base, candidate] for base in BASELINES},
        "original_sha256": integrated.ORIGINAL_SHA, "source_revision": original.BASE,
        "inputs": inputs["inputs"], "outputs": saved["outputs"], "phases": list(integrated.PHASES),
    }


def matrix(metadata):
    return {f"{label}/{job}": (revisions, job)
            for label, revisions in metadata["pairs"].items() for job in signed.jobs(metadata["inputs"])}


def preflight(work, candidate, report):
    """Return a build function only after every image passes the untimed checks."""
    if time.get_clock_info("perf_counter").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise ValueError("the parent and Oil probes must share CLOCK_MONOTONIC")
    cases, metadata = prepare(work, candidate)
    report.update(metadata)
    report["probes"] = signed.rebuild(work, metadata["compilers"])
    runners = {target: language.runner(target, original.HOST) for target in compare.TARGETS}
    (work / "smoke").mkdir()
    (work / "smoke/a.oil").write_bytes(b"main\n")
    images = {}

    def invoke(revision, job, mode):
        name, target = job.split("/")
        directory = work / original.BASE / "bootstrap" if name in original.APPS else work / name
        root = work / revision
        if mode == "build":
            elapsed, image = language.invoke(root / original.SEED, directory, cases[name], target)
            times = {"build": elapsed}
        else:
            times, image = integrated.profile(root / "probe", directory, cases[name], target)
        path = directory / "image"
        if job not in images:
            if original.identity(image) != metadata["outputs"][job]:
                raise ValueError(f"{job}: differs from original image")
            check_elf(image, target)
            original.smoke(work, path, cases[name], target, runners[target], image)
            images[job] = image
        elif image != images[job]:
            raise ValueError(f"{job}/{revision}/{mode}: image changed to {original.identity(image)}")
        path.unlink()
        return times

    for job in signed.jobs(cases):
        for revision in metadata["compilers"]:
            for mode in ("build", "probe"):
                invoke(revision, job, mode)
    return invoke


def collect(work, candidate, runs, report):
    invoke = preflight(work, candidate, report)
    jobs = matrix(report)
    order = integrated.schedule(jobs, runs, SEED)
    results = {key: {s: {k: {"warmups_ns": [], "samples_ns": []} for k in METRICS}
                     for s in compare.SIDES} for key in jobs}
    report.update(smoke=runs == 0, runs=runs, warmups=WARMUPS, random_seed=SEED,
                  clock="perf_counter_ns", pair_order_first_side=order, results=results)
    # Seed measurements finish before any timed probe. Both passes have identical shuffles.
    for mode in ("build", "probe"):
        signed.stamp(report["environment"], mode + "_start")
        for i, row in enumerate(order):
            series = "warmups_ns" if i < WARMUPS else "samples_ns"
            for entry in row:
                key, first = entry.rsplit("/", 1)
                revisions, job = jobs[key]
                pair = list(zip(compare.SIDES, revisions, strict=True))
                if first == "after":
                    pair.reverse()
                for side, revision in pair:
                    try:
                        values = invoke(revision, job, mode)
                    except Exception as exc:
                        raise ValueError(f"{mode} round {i + 1} {key}/{side}: {exc}") from exc
                    for metric, value in values.items():
                        results[key][side][metric][series].append(value)
        signed.stamp(report["environment"], mode + "_end")


def digest(report):
    content = {k: v for k, v in report.items() if k != "content_sha256"}
    return selfhost.sha(json.dumps(content, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new report path, created exclusively")
    parser.add_argument("--candidate", required=True, help="trusted local commit, full 40-digit Git ID")
    parser.add_argument("--core", required=True, type=int, help="one available logical CPU")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--runs", type=int, choices=RUNS, default=signed.RUNS)
    mode.add_argument("--smoke", action="store_true", help="preflight and two warmups only, no estimates")
    args = parser.parse_args()
    if platform.system() != "Linux" or language.HOST != original.HOST or args.core not in os.sched_getaffinity(0):
        parser.error("requires Linux x64 and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    if os.sched_getaffinity(0) != {args.core}:
        parser.error("CPU pinning failed")
    with tempfile.TemporaryDirectory(prefix="oil-recovery-") as tmp, args.output.open("x") as out:
        work = Path(tmp).resolve()
        report = {"environment": original.environment(work, args.core), "failures": []}
        try:
            collect(work, args.candidate, 0 if args.smoke else args.runs, report)
        except Exception as exc:
            report["failures"].append(str(exc))
            raise
        finally:
            report["content_sha256"] = digest(report)
            json.dump(report, out, indent=1, allow_nan=False)
            out.write("\n")


if __name__ == "__main__":
    main()
