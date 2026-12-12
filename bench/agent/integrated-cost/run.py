"""Time the original 34 default builds with each pair of three pinned Oil seeds."""

import argparse
import json
import os
import platform
import random
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from importlib import import_module
from itertools import combinations, pairwise
from pathlib import Path

from bench import selfhost
from bench.agent.regression import compare
from bench.language import run as language
from bootstrap.tests.targets.check_elf import check_elf

original = import_module("bench.agent.compiler-cost.run")
ORIGINAL = Path(original.__file__).with_name("raw.json")
ORIGINAL_SHA = "73770c7bbe213f09c50c86273b4587566c25ec5a962e5af81edbac41cae6632a"
CURRENT = "1462112ec78cf6fb10185046fe16157f439fb0ae"
REVISIONS = (original.REVISIONS[0], original.BASE, CURRENT)
PAIRS = {f"{a[:7]}-{b[:7]}": (a, b) for a, b in combinations(REVISIONS, 2)}
SEEDS = {t: f"bootstrap/seeds/oil-{t}" for t in compare.TARGETS}
RUNS, WARMUPS, RANDOM_SEED = 61, 2, 73547
REPEAT_RUNS, REPEAT_SEED = 201, 73548
PHASES = ("startup", "read", "lex", "declarations", "finish")
SCHEMA = "oil.integrated-cost.v1"
REPEAT = "oil.integrated-cost.records.v1"


def instrument(source):
    """Stamp main entry, compile entry, declarations and link completion in scratch copies."""
    effects = " -> unit needs { native, args, fs, stdin, stdout"
    stamp = "match monotonic_ns() { ok(t) { t } err(e) { process_exit(2); 0 } }"
    end = "        patch(160, 109051912)\n    }\n}"
    edits = (
        ("fn main()" + effects + " } {",
         "fn main()" + effects + ", clock } {\n    let t0 = " + stamp + ";"),
        ("    compile();", "    let t1 = " + stamp + ";\n    compile(t0, t1);"),
        ("fn compile()" + effects + " } {",
         "fn compile(t0: u64, t1: u64)" + effects + ", clock } {"),
        ("    declarations(true);", "    let t2 = " + stamp + ";\n    declarations(true);"),
        (end, end[:-2] + ";\n    let t3 = " + stamp
         + ";\n    print(t0); print(t1); print(t2); print(t3)\n}"),
    )
    for old, new in edits:
        if source.count(old) != 1:
            raise ValueError(f"expected exactly one probe site: {old}")
        source = source.replace(old, new)
    return source.encode()


def prepare(work):
    data = ORIGINAL.read_bytes()
    if selfhost.sha(data) != ORIGINAL_SHA:
        raise ValueError("original compiler-cost report changed")
    saved = json.loads(data, object_pairs_hook=compare.unique_keys)
    cases, metadata = original.prepare(work)
    if any(saved[k] != v for k, v in metadata.items()):
        raise ValueError("original compiler-cost fixtures changed")
    if len(cases) != 17 or set(saved["outputs"]) != {
        f"{name}/{target}" for name in cases for target in compare.TARGETS
    }:
        raise ValueError("expected all 34 original jobs")
    compilers = {}
    for revision in REVISIONS:
        root = work / revision
        selfhost.archive(root, revision, {"bootstrap/oil.oil", "bootstrap/SHA256SUMS", *SEEDS.values()})
        manifest = (root / "bootstrap/SHA256SUMS").read_bytes()
        entries = [line.split() for line in manifest.decode("ascii").splitlines()]
        source = (root / "bootstrap/oil.oil").read_bytes()
        probe = instrument(source.decode())
        (root / "probe.oil").write_bytes(probe)
        info = {"source": original.identity(source), "probe_source": original.identity(probe),
                "manifest_sha256": selfhost.sha(manifest)}
        for target, path in SEEDS.items():
            seed = (root / path).read_bytes()
            if [h for h, p in entries if p == path.removeprefix("bootstrap/")] != [selfhost.sha(seed)]:
                raise ValueError(f"bad seed manifest for {revision}/{target}")
            info[target] = original.identity(seed)
        (root / original.SEED).chmod(0o700)
        compilers[revision] = info
    return cases, {
        "schema": SCHEMA, "original_sha256": ORIGINAL_SHA, "compilers": compilers,
        "source_revision": original.BASE, "inputs": metadata["inputs"], "outputs": saved["outputs"],
        "pairs": {key: list(pair) for key, pair in PAIRS.items()}, "phases": list(PHASES),
    }


def build_probes(work):
    probes = {}
    for revision in REVISIONS:
        root = work / revision
        seed = root / original.SEED
        for target, path in SEEDS.items():
            subprocess.run([seed, "build", "bootstrap/oil.oil", "-o", "rebuilt", "--target", target],
                           cwd=root, env={}, check=True, timeout=15)
            if (root / "rebuilt").read_bytes() != (root / path).read_bytes():
                raise ValueError(f"{revision}: failed to reproduce {target} seed")
            (root / "rebuilt").unlink()
        subprocess.run([seed, "build", "probe.oil", "-o", "probe", "--target", original.HOST],
                       cwd=root, env={}, check=True, timeout=15)
        probes[revision] = original.identity((root / "probe").read_bytes())
    return probes


def profile(compiler, directory, case, target):
    command = [compiler, *case.arguments(target)]
    start = time.perf_counter_ns()
    proc = subprocess.run(command, cwd=directory, env={}, stdin=subprocess.DEVNULL, capture_output=True)
    end = time.perf_counter_ns()
    stamps = proc.stdout.splitlines()
    if (proc.returncode or proc.stderr or len(stamps) != 4 or not all(t.isdigit() for t in stamps)
            or not os.access(directory / "image", os.X_OK)):
        raise ValueError(f"bad profile response: {proc}")
    times = [b - a for a, b in pairwise([start, *map(int, stamps), end])]
    compare.check_times(times, len(PHASES), "probe")
    return dict(zip(PHASES, times, strict=True)), (directory / "image").read_bytes()


def jobs(inputs):
    return {f"{pair}/{name}/{target}": (revisions, name, target)
            for pair, revisions in PAIRS.items() for name in inputs for target in compare.TARGETS}


def schedule(matrix, runs, seed):
    rng = random.Random(seed)
    return [[f"{key}/{rng.sample(compare.SIDES, 2)[0]}" for key in rng.sample(list(matrix), len(matrix))]
            for _ in range(WARMUPS + runs)]


def collect(work, report, replay=False, records=False):
    if time.get_clock_info("perf_counter").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise ValueError("the parent and Oil probes must share CLOCK_MONOTONIC")
    cases, metadata = prepare(work)
    if records:
        metadata["schema"] = REPEAT
    report.update(metadata, probes=build_probes(work))
    runners = {t: language.runner(t, original.HOST) for t in compare.TARGETS}
    (work / "smoke").mkdir()
    (work / "smoke/a.oil").write_bytes(b"main\n")
    images = {}

    def invoke(revision, name, target, probe):
        directory = work / original.BASE / "bootstrap" if name in original.APPS else work / name
        case = cases[name]
        if probe:
            values, image = profile(work / revision / "probe", directory, case, target)
        else:
            ns, image = language.invoke(work / revision / original.SEED, directory, case, target)
            values = {"build": ns}
        key = f"{name}/{target}"
        exe = directory / "image"
        if key not in images:
            if original.identity(image) != metadata["outputs"][key]:
                raise ValueError(f"{key}: differs from original image")
            check_elf(image, target)
            original.smoke(work, exe, case, target, runners[target], image)
            images[key] = image
        if image != images[key]:
            raise ValueError(f"{key}/{revision}: image changed to {original.identity(image)}")
        exe.unlink()
        return values

    # Preflight all distinct commands before any measured rounds.
    for name in cases:
        for target in compare.TARGETS:
            for revision in REVISIONS:
                for probe in (False, True):
                    invoke(revision, name, target, probe)
    if replay:
        return

    # The follow-up keeps the entire preflight and only changes the timed schedule.
    matrix = jobs(["records"] if records else cases)
    runs, seed = (REPEAT_RUNS, REPEAT_SEED) if records else (RUNS, RANDOM_SEED)
    order = schedule(matrix, runs, seed)
    report.update(clock="perf_counter_ns", runs=runs, warmups=WARMUPS, random_seed=seed,
                  pair_order_first_side=order, results={})
    for key in matrix:
        report["results"][key] = {
            side: {k: {"warmups_ns": [], "samples_ns": []} for k in ("build", *PHASES)}
            for side in compare.SIDES
        }
    # Repeat the same schedule in a separate pass. No probe runs between timed seed builds.
    env = report["environment"]
    for probe in (False, True):
        mode = "probe" if probe else "build"
        env[mode + "_start"] = datetime.now(timezone.utc).isoformat()
        env[mode + "_loadavg_start"] = os.getloadavg()
        for i, row in enumerate(order):
            series = "warmups_ns" if i < WARMUPS else "samples_ns"
            for entry in row:
                key, first = entry.rsplit("/", 1)
                revisions, name, target = matrix[key]
                sides = compare.SIDES if first == "before" else reversed(compare.SIDES)
                for side in sides:
                    try:
                        values = invoke(revisions[compare.SIDES.index(side)], name, target, probe)
                    except Exception as exc:
                        raise ValueError(f"{mode} round {i + 1} {key}/{side}: {exc}") from exc
                    for metric, value in values.items():
                        report["results"][key][side][metric][series].append(value)
        env[mode + "_loadavg_end"] = os.getloadavg()
        env[mode + "_end"] = datetime.now(timezone.utc).isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON report, never overwritten")
    parser.add_argument("--core", type=int, default=22)
    parser.add_argument("--records", action="store_true", help="repeat only the two records jobs")
    args = parser.parse_args()
    if (platform.system() != "Linux" or language.HOST != original.HOST
            or args.core not in os.sched_getaffinity(0)):
        parser.error("requires Linux x64 and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory(prefix="oil-integrated-") as tmp, args.output.open("x") as out:
        work = Path(tmp)
        report = {"environment": original.environment(work, args.core), "failures": []}
        try:
            collect(work, report, records=args.records)
        except Exception as exc:
            report["failures"].append(str(exc))
            raise
        finally:
            json.dump(report, out, indent=1, allow_nan=False)
            out.write("\n")


if __name__ == "__main__":
    main()
