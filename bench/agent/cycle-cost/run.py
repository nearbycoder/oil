"""Compare the dependency walk with the pinned Linux compilers on CPU 11."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
from importlib import import_module
from pathlib import Path

from bench.agent.regression import compare
from bench.language import run as language
from bootstrap.tests.targets.check_elf import check_elf

signed = import_module("bench.agent.signed-cost.run")
original = signed.original
BASE = signed.CURRENT
SOURCE = "6eea1365c583e2a3f250049271dfc361e84d7d10"  # Git blob for bootstrap/oil.oil
HOST = original.HOST
CORE, RUNS, WARMUPS = 11, 201, signed.WARMUPS
SEEDS = {"build": 73550, "history": 73551, "walk": 73552}
WALK = ("many_functions-forward", "fanout-forward", "deep_chain-forward",
        "repeated_files-forward", "oil", "ogrep", "odu")


def matrices(cases):
    step = signed.STEPS["7347f6fd"]
    return {
        "build": {job: (BASE, SOURCE) for job in signed.jobs(cases)},
        "history": {f"{tag}/{job}": pair for tag, pair in (
            ("step", tuple(step)), ("endpoint", (signed.BASE, SOURCE)))
            for job in signed.jobs(signed.FOCUS, (HOST,))},
        "walk": {job: (BASE, SOURCE) for job in signed.jobs(WALK, (HOST,))},
    }


def instrument(source):
    """Only in scratch copies, time the default DFS between indexing and restoration."""
    stamp = "match monotonic_ns() { ok(t) { t } err(e) { process_exit(2); 0 } }"
    for name in ("main", "compile", "declarations", "order_functions"):
        start = source.index("\nfn " + name + "(") + 1
        end = source.index("\n", start)
        declaration = source[start:end]
        if not declaration.endswith("stdout } {"):
            raise ValueError(f"unexpected {name} declaration")
        source = source.replace(declaration, declaration.replace("stdout }", "stdout, clock }"))
    call = "    visit_functions(prefix, n, false);"
    if source.count(call) != 1:
        raise ValueError("expected one default walk")
    return source.replace(call, f"    let begin = {stamp};\n{call}\n    let end = {stamp};\n"
                          "    print(wrap_sub(end, begin));").encode()


def prepare(work):
    # This checks all ordered inputs against compiler-cost and verifies seed manifests.
    cases, _, info = signed.prepare(work, steps=True)
    reference = json.loads(signed.integrated.ORIGINAL.read_bytes(), object_pairs_hook=compare.unique_keys)
    candidate = subprocess.check_output(
        ["git", "--no-replace-objects", "cat-file", "blob", SOURCE],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    (work / SOURCE).mkdir()
    (work / SOURCE / "oil.oil").write_bytes(candidate)
    return cases, {
        "schema": "oil.cycle-cost.v1", "source_blob": SOURCE, "candidate": original.identity(candidate),
        "compilers": info["compilers"], "original_sha256": info["original_sha256"],
        "source_revision": info["source_revision"], "inputs": reference["inputs"],
        "outputs": reference["outputs"], "runs": RUNS, "warmups": WARMUPS, "seeds": SEEDS,
    }


def build(compiler, source, output, target):
    p = subprocess.run([*compiler, "build", source, "-o", output, "--target", target],
                       stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=60)
    if p.stdout or p.stderr or not os.access(output, os.X_OK):
        raise ValueError(f"unexpected compiler response: {p}")
    return output.read_bytes()


def rebuild(work, metadata, runners):
    signed.rebuild(work, metadata["compilers"])
    paths = {(rev, cpu): work / rev / path for rev in metadata["compilers"]
             for cpu, path in signed.integrated.SEEDS.items()}
    sources = {BASE: work / BASE / "bootstrap/oil.oil", SOURCE: work / SOURCE / "oil.oil"}
    stages, probes = {}, {}
    for target in compare.TARGETS:
        path = work / SOURCE / f"oil-{target}"
        paths[SOURCE, target] = path
        stages[target] = original.identity(build([paths[BASE, HOST]], sources[SOURCE], path, target))
    # Both old and new compilers on both architectures must regenerate both
    # generations of both Linux images. QEMU is never in a timed command.
    for rev, source in sources.items():
        for host, runner in runners.items():
            compiler = paths[rev, host]
            compiler.chmod(0o700)
            for generation, program in sources.items():
                for target in compare.TARGETS:
                    out = work / "rebuilt"
                    if build([*runner, compiler], program, out, target) != paths[generation, target].read_bytes():
                        raise ValueError(f"reproduction failed: {host}/{rev} -> {target}/{generation}")
                    out.unlink()
        probe = work / rev / "walk.oil"
        probe.write_bytes(instrument(source.read_text()))
        image = build([paths[BASE, HOST]], probe, work / rev / "probe", HOST)
        probes[rev] = {"source": original.identity(probe.read_bytes()), **original.identity(image)}
    return {rev: exe for (rev, cpu), exe in paths.items() if cpu == HOST}, {
        "stages": stages, "probes": probes,
    }


def collect(work, report, replay=False):
    cases, metadata = prepare(work)
    report.update(metadata)
    runners = {cpu: language.runner(cpu, HOST) for cpu in compare.TARGETS}
    compilers, report["preflight"] = rebuild(work, metadata, runners)
    (work / "smoke").mkdir()
    (work / "smoke/a.oil").write_bytes(b"main\n")
    images = {}

    def invoke(revision, job, probe=False):
        name, target = job.split("/")
        case = cases[name]
        directory = work / original.BASE / "bootstrap" if name in original.APPS else work / name
        path = directory / "image"
        if probe:
            p = subprocess.run([work / revision / "probe", *case.arguments(target)], cwd=directory,
                               stdin=subprocess.DEVNULL, capture_output=True, env={}, check=True, timeout=15)
            if p.stderr or (name in WALK and not p.stdout.strip().isdigit()) or (name not in WALK and p.stdout):
                raise ValueError(f"{job}: unexpected DFS output: {p}")
            ns, image = int(p.stdout or 0), path.read_bytes()
        else:
            ns, image = language.invoke(compilers[revision], directory, case, target)
        if job not in images:
            if original.identity(image) != metadata["outputs"][job]:
                raise ValueError(f"{job}: incorrect reference image")
            check_elf(image, target)
            original.smoke(work, path, case, target, runners[target], image)
            images[job] = image
        elif image != images[job]:
            raise ValueError(f"{job}/{revision}: image changed")
        path.unlink()
        return ns

    suites = matrices(cases)
    for job, pair in suites["build"].items():
        for revision in pair:
            invoke(revision, job)
            invoke(revision, job, True)  # Also verify which controls skip DFS.
    for key, pair in suites["history"].items():
        for revision in pair:
            invoke(revision, key.split("/", 1)[1])
    if replay:
        return
    report["rounds_ns"] = {}
    for suite, jobs in suites.items():
        rows = report["rounds_ns"][suite] = []
        order = signed.integrated.schedule(jobs, RUNS, SEEDS[suite])
        signed.stamp(report["environment"], suite + "_start")
        for schedule in order:
            row = []
            rows.append(row)
            for entry in schedule:
                key, first = entry.rsplit("/", 1)
                job = key.split("/", 1)[1] if suite == "history" else key
                pair = jobs[key] if first == "before" else reversed(jobs[key])
                times = [invoke(rev, job, suite == "walk") for rev in pair]
                row.append([entry, *times])
        signed.stamp(report["environment"], suite + "_end")


def pin():
    if platform.system() != "Linux" or language.HOST != HOST or CORE not in os.sched_getaffinity(0):
        raise ValueError(f"requires Linux x64 and logical CPU {CORE}")
    os.sched_setaffinity(0, {CORE})
    if os.sched_getaffinity(0) != {CORE}:
        raise ValueError("affinity mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON file")
    args = parser.parse_args()
    pin()
    with tempfile.TemporaryDirectory(prefix="oil-cycle-") as tmp, args.output.open("x") as out:
        work = Path(tmp)
        report = {"environment": original.environment(work, CORE), "failures": []}
        try:
            collect(work, report)
        except Exception as exc:
            report["failures"].append(str(exc))
            raise
        finally:
            json.dump(report, out, indent=1, allow_nan=False)
            out.write("\n")


if __name__ == "__main__":
    main()
