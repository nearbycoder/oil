"""Compare a staged Oil source blob with two pinned seeds on Linux x64, offline."""
import argparse
import json
import os
import random
import subprocess
import tempfile
from pathlib import Path

from bench import selfhost
from bench.agent.recovery import run as recovery
from bench.agent.regression import compare
from bench.language import run as language
from bootstrap.tests.targets.check_elf import check_elf
from .cases import programs

original = recovery.original
CURRENT = "1e15b7d97d62c6eced45703ae68a90f9b86b57bf"
BASELINES = CURRENT, recovery.signed.BASE
SOURCE = "4a01789d73f4b55b798758a0beb52ad687b3308d"  # bootstrap/oil.oil
FIRST = "b1ebc251a88ede3f35dcab570b8a417a3c7434f7"  # fixed-copy trial
CORE, RUNS, WARMUPS = 11, 201, recovery.WARMUPS
FIXED_SEED, SEED, COPY_SEED, REPEAT_SEED = 73551, 73552, 73553, 73554
REPEAT_RUNS = 61


def pin():
    if language.HOST != original.HOST or CORE not in os.sched_getaffinity(0):
        raise ValueError("requires Linux x64 and logical CPU 11")
    os.sched_setaffinity(0, {CORE})
    if os.sched_getaffinity(0) != {CORE}:
        raise ValueError("affinity mismatch")


def copy_order():
    rng = random.Random(COPY_SEED)
    roles = [*BASELINES, SOURCE, "control"]
    return [rng.sample(roles, len(roles)) for _ in range(WARMUPS + RUNS)]


def prepare(work, fixed=False, repeat=False):
    data = recovery.integrated.ORIGINAL.read_bytes()
    if selfhost.sha(data) != recovery.integrated.ORIGINAL_SHA:
        raise ValueError("compiler-cost reference changed")
    saved = json.loads(data, object_pairs_hook=compare.unique_keys)
    cases, info = original.prepare(work)
    if (any(saved[k] != v for k, v in info.items()) or len(cases) != 17
            or set(recovery.signed.jobs(cases)) != saved["outputs"].keys()):
        raise ValueError("original 34 builds changed")
    extra = programs()
    language.prepare(work, extra)
    inputs = {name: {"files": list(c.files), **original.identity(c.files["main.oil"]),
                     "stdout": original.identity(c.stdout)} for name, c in extra.items()}
    compilers = {rev: recovery.compiler(work, rev) for rev in BASELINES}
    for compiler in compilers.values():
        del compiler["probe_source"]  # Only uninstrumented builds are measured.
    source = subprocess.check_output(
        ["git", "--no-replace-objects", "cat-file", "blob", SOURCE], cwd=selfhost.ROOT,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    candidate = FIRST if fixed else SOURCE
    if fixed:
        # Reconstruct the earlier short-name loop without requiring a
        # discarded worktree or a dangling Git object.
        start = source.index(b"                let last = wrap_sub(n, 1);", source.index(b"fn same("))
        end = source.index(b"\n            }", start)
        source = source[:start] + b"""                fold k in range(n) with yes = true {
                    yes && packed_get(wrap_add(p, k)) == packed_get(wrap_add(q, k))
                }""" + source[end:]
        if selfhost.sha(source) != "9e5678cf365edbb475693edc0f311cc33098fa73ea81453255141dd662695c92":
            raise ValueError("fixed-copy candidate changed")
    (work / "candidate.oil").write_bytes(source)
    metadata = {
        "schema": "oil.record-cost.v1", "candidate_blob": candidate,
        "source_revision": original.BASE, "original_sha256": recovery.integrated.ORIGINAL_SHA,
        "compilers": compilers, "candidate_source": original.identity(source),
        "pairs": {rev[:8]: [rev, candidate] for rev in BASELINES},
        "inputs": {**info["inputs"], **inputs}, "outputs": saved["outputs"],
    }

    if not fixed:
        metadata["schema"] = "oil.record-cost.copies.v1"
        metadata["pairs"]["control"] = [CURRENT, "control"]
        metadata.update(copy_seed=COPY_SEED, copy_order=copy_order(), control=CURRENT)
        if repeat:
            metadata["schema"] = "oil.record-cost.repeat.v1"
            metadata["copy_order"] = metadata["copy_order"][:1]
    return {**cases, **extra}, metadata


def build(command, directory):
    proc = subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    if proc.returncode or proc.stdout or proc.stderr:
        raise ValueError(f"unexpected build result: {proc}")


def stages(work, runners, candidate):
    paths = {rev: {host: work / rev / path for host, path in recovery.integrated.SEEDS.items()}
             for rev in BASELINES}
    for compilers in paths.values():
        for binary in compilers.values():
            binary.chmod(0o700)
    paths[candidate] = {target: work / f"oil-{target}" for target in runners}
    for target, stage in paths[candidate].items():
        build([paths[CURRENT][original.HOST], "build", "candidate.oil", "-o", stage, "--target", target], work)
        check_elf(stage.read_bytes(), target)

    # Both seed hosts reproduce their own pair. Both current seeds and
    # both staged compilers must agree on the candidate, for both targets.
    for rev, compilers in paths.items():
        for host, binary in compilers.items():
            for output in ([rev, candidate] if rev == CURRENT else [rev]):
                src = "candidate.oil" if output == candidate else work / rev / "bootstrap/oil.oil"
                for target, expected in paths[output].items():
                    rebuilt = work / "rebuilt"
                    build([*runners[host], binary, "build", src, "-o", rebuilt, "--target", target], work)
                    if rebuilt.read_bytes() != expected.read_bytes():
                        raise ValueError(f"{rev}/{host}: failed to reproduce {output}/{target}")
                    rebuilt.unlink()
    return paths


def preflight(work, cases, report):
    runners = {t: language.runner(t, original.HOST) for t in compare.TARGETS}
    candidate = report["candidate_blob"]
    paths = stages(work, runners, candidate)
    report["stages"] = {t: original.identity(p.read_bytes()) for t, p in paths[candidate].items()}
    (work / "smoke").mkdir()
    (work / "smoke/a.oil").write_bytes(b"main\n")
    images = {}

    def invoke(revision, job, host=original.HOST, copy=None):
        name, target = job.split("/")
        directory = work / original.BASE / "bootstrap" if name in original.APPS else work / name
        binary = paths[revision][host] if copy is None else copy
        case = cases[name]
        path = directory / "image"
        if host == original.HOST:
            elapsed, image = language.invoke(binary, directory, case, target)
        else:
            build([*runners[host], binary, *case.arguments(target)], directory)
            elapsed, image = None, path.read_bytes()
        if job not in images:
            identity = original.identity(image)
            if report["outputs"].setdefault(job, identity) != identity:
                raise ValueError(f"{job}: different from original image")
            check_elf(image, target)
            original.smoke(work, path, case, target, runners[target], image)
            images[job] = image
        elif images[job] != image:
            raise ValueError(f"{revision}/{host}/{job}: image changed")
        path.unlink()
        return elapsed

    for job in recovery.signed.jobs(cases):
        for revision in paths:
            for host in runners:
                invoke(revision, job, host)
    data = {rev: files[original.HOST].read_bytes() for rev, files in paths.items()}
    data["control"] = data[CURRENT]
    return invoke, data


def collect(work, fixed, repeat):
    pin()
    env = original.environment(work, CORE)
    cases, report = prepare(work, fixed, repeat)
    invoke, data = preflight(work, cases, report)
    jobs = recovery.matrix(report)
    seed = FIXED_SEED if fixed else SEED
    runs = RUNS
    if repeat:
        seed, runs = REPEAT_SEED, REPEAT_RUNS
    order = recovery.integrated.schedule(jobs, runs, seed)
    results = {key: {s: {"warmups_ns": [], "samples_ns": []} for s in compare.SIDES} for key in jobs}
    recovery.signed.stamp(env, "build_start")
    copies = {}
    for i, row in enumerate(order):
        if not fixed and (not repeat or i == 0):
            # Equal-length executable paths in randomized order. The
            # repeat reuses one set of copies. Keep all files until the
            # run finishes and prime each new copy with the Oil build.
            for slot, role in enumerate(report["copy_order"][i]):
                path = work / f"compiler-{i:03}-{slot}"
                path.write_bytes(data[role])
                path.chmod(0o700)
                if path.read_bytes() != data[role]:
                    raise ValueError(f"bad copy of {role}")
                copies[role] = path
            for role, path in copies.items():
                invoke(role, "oil/linux-x64", copy=path)
        series = "warmups_ns" if i < WARMUPS else "samples_ns"
        for item in row:
            key, first = item.rsplit("/", 1)
            revisions, job = jobs[key]
            pair = list(zip(compare.SIDES, revisions, strict=True))
            if first == "after":
                pair.reverse()
            for side, revision in pair:
                results[key][side][series].append(invoke(revision, job, copy=copies.get(revision)))
    recovery.signed.stamp(env, "build_end")
    report.update(environment=env, clock="perf_counter_ns", runs=runs, warmups=WARMUPS,
                  random_seed=seed, pair_order_first_side=order, results=results)
    report["content_sha256"] = recovery.digest(report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fixed", action="store_true", help="repeat the initial fixed-copy trial")
    mode.add_argument("--repeat", action="store_true", help="use one set of copies of the final binaries")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="oil-record-") as tmp, args.output.open("x") as out:
        json.dump(collect(Path(tmp).resolve(), args.fixed, args.repeat), out, indent=1, allow_nan=False)
        out.write("\n")
