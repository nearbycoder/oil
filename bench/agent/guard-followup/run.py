"""Rebuild temporary compiler stages and repeat the guard-cost copy experiment."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
from importlib import import_module
from pathlib import Path

from bench import selfhost
from bench.language import run as language
from bench.language.workloads import Case
from bootstrap.tests.targets.check_elf import check_elf

guard = import_module("bench.agent.guard-cost.run")
identity = guard.original.identity
HERE = Path(__file__).resolve().parent
# Pin source blobs so the follow-up can ship with the compiler change.
BLOBS = {
    "prior": "2b528a6517bee1fff793c897577fadd2ddfff6be",  # 65061691
    "base": "e82e81e199b8cacb5971d0ef69042a46bb01815c",   # f282dda1
    "fixed": "f1a3a1ddfae6c0df6485b132bb3b3c6148f2983a",
}
PAIRS = {"reproduce": ("prior", "base"), "fix": ("base", "fixed"), "net": ("prior", "fixed")}


def source(side):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "cat-file", "blob", BLOBS[side]],
        cwd=HERE, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})


def cases(pair):
    mixed = guard.project("mixed")
    if pair != "fix":
        return [mixed]
    # Every route now has a real receiver call. Keep all 769 outputs unchanged.
    files = {path: data.replace(b"dividend/n", b"apply(identity,dividend/n)")
             for path, data in mixed.files.items()}
    files["types.oil"] += b"fn identity(n:u64)->u64{n}\n"
    return [
        Case("tiny", {"main.oil": b"fn main()->unit needs{stdout}{print(42)}\n"}, b"42\n"),
        guard.project("small", 1, 2), mixed, guard.project("direct"), guard.project("ordered"),
        Case("dense", files, mixed.stdout), Case("oil", {"oil.oil": source("base")}, b""),
    ]


def design(pair):
    inputs = cases(pair)
    jobs = {f"{c.name}/{t}": (c, t) for c in inputs for t in guard.TARGETS}
    info = {c.name: dict(files=list(c.files), **identity(b"\n".join(c.files.values())),
                         stdout=None if c.name == "oil" else identity(c.stdout)) for c in inputs}
    return jobs, dict(schema="oil.guard-followup.v1", pair=pair, sides=list(PAIRS[pair]),
                      blobs=BLOBS, inputs=info, copies=guard.COPIES, warmups=guard.WARMUPS,
                      steady=guard.STEADY, clock="perf_counter_ns")


def build_stages(work):
    # Both shipped seeds build each temporary stage. Each resulting compiler
    # must in turn reproduce both output architectures from its own source.
    root = work / "seed"
    selfhost.archive(root, guard.NEW, {"bootstrap/SHA256SUMS", *guard.SEEDS.values()})
    manifest = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
    runners = {t: language.runner(t, selfhost.X64) for t in guard.TARGETS}
    seeds = {t: root / guard.SEEDS[t] for t in guard.TARGETS}
    for t, path in seeds.items():
        if manifest.count(f"{selfhost.sha(path.read_bytes())}  seeds/oil-{t}") != 1:
            raise ValueError(f"wrong {t} seed")
        path.chmod(0o700)
    info = {"seed_revision": guard.NEW}
    for side in BLOBS:
        src = work / f"{side}.oil"
        src.write_bytes(source(side))
        info[side] = {"source": identity(src.read_bytes())}
        stages = {t: work / f"{side}-{t}" for t in guard.TARGETS}
        for label, compilers in (("seed", seeds), ("stage", stages)):
            for host, compiler in compilers.items():
                for target, stage in stages.items():
                    first = label == "seed" and host == selfhost.X64
                    dest = stage if first else work / f"{side}-{label}-{host}-{target}"
                    command = [*runners[host], compiler, "build", src, "-o", dest, "--target", target]
                    p = subprocess.run(command, capture_output=True, timeout=60, check=True)
                    data = dest.read_bytes()
                    check_elf(data, target)
                    if p.stdout or p.stderr or data != stage.read_bytes():
                        raise ValueError(f"{side} stage mismatch on {command}")
                    info[side][target] = identity(data)
    return info


def preflight(work, jobs, pair):
    compilers = build_stages(work)
    # The original measurement loop reads two fixed paths before making
    # independent executable copies. Populate those slots with our stages.
    paths = []
    for slot, side in zip((guard.OLD, guard.NEW), PAIRS[pair], strict=True):
        path = work / slot / guard.original.SEED
        path.parent.mkdir(parents=True)
        path.hardlink_to(work / f"{side}-{selfhost.X64}")
        paths.append(path)
    language.prepare(work, {c.name: c for c, _ in jobs.values()})
    images = {}
    for job, (case, target) in jobs.items():
        directory = work / case.name
        for path in paths:
            _, data = language.invoke(path, directory, case, target)
            check_elf(data, target)
            if data != images.setdefault(job, data):
                raise ValueError(f"{job} output mismatch")
            if case.name == "oil":
                if data != (work / f"base-{target}").read_bytes():
                    raise ValueError(f"{job} failed to reproduce the provisional compiler")
            elif path == paths[0]:
                language.execute(directory, language.runner(target, selfhost.X64), target, case, data)
            (directory / "image").unlink()
    return images, dict(compilers=compilers, outputs={k: identity(v) for k, v in images.items()})


def collect(work, args, report):
    jobs, design_info = design(args.pair)
    images, metadata = preflight(work, jobs, args.pair)
    if args.counters:
        subprocess.run(["cc", "-O2", guard.COUNTER, "-o", work / "count"], check=True)
    env = guard.original.environment(work, args.core)
    env["isolated_cpus"] = Path("/sys/devices/system/cpu/isolated").read_text().strip()
    rows = guard.schedule(jobs, args.shuffle)
    report.update(design_info, **metadata, environment=env, shuffle=args.shuffle,
                  counter_sha256=selfhost.sha(guard.COUNTER.read_bytes()) if args.counters else None,
                  start=guard.stamp(), rows=rows)
    guard.measure(work, jobs, images, rows, args.counters)
    report["end"] = guard.stamp()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pair", choices=PAIRS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--core", type=int, default=8)
    parser.add_argument("--shuffle", type=int, choices=guard.SHUFFLES, default=guard.SHUFFLES[0])
    parser.add_argument("--counters", action="store_true")
    args = parser.parse_args()
    if (platform.system() != "Linux" or language.HOST != selfhost.X64
            or args.core not in os.sched_getaffinity(0)):
        parser.error("requires Linux x64 and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    if os.sched_getaffinity(0) != {args.core}:
        parser.error("CPU pinning failed")
    with tempfile.TemporaryDirectory() as tmp, args.output.open("x") as out:
        report = {}
        try:
            collect(Path(tmp).resolve(), args, report)
        except Exception as exc:
            report["failure"] = str(exc)
            raise
        finally:
            rows = report.pop("rows", [])
            out.write(json.dumps(report, allow_nan=False, indent=2)[:-2] + ',\n  "rows": [\n')
            out.write(",\n".join("    " + json.dumps(row, separators=(",", ":")) for row in rows))
            out.write("\n  ]\n}\n")


if __name__ == "__main__":
    main()
