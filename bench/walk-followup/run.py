"""Compare odu's shallow reopen policy and ancestor checks on warm Linux trees."""

import argparse
import json
import os
import random
import subprocess
import tempfile
from importlib import import_module
from pathlib import Path

from .. import delivery, run, selfhost

du = import_module("..du-next.run", __package__)
BASE = "d511d75b8c2dd9f59035c51e50b47053e350413f"
SEED = 38329
# Tree name, directory stride, extra levels and operand. Short components
# let us vary resolution cost independently of the walker's stack depth.
TREES = [
    ("lab", 0, 0, "."),
    ("one", 2, 0, "."),
    ("three", 4, 0, "."),
    ("four", 5, 0, "."),
    ("five", 6, 0, "."),
    ("five-two", 6, 1, "."),
    ("five-prefix", 6, 0, "x/x/x/x/x/y"),
    ("six", 7, 0, "."),
    ("deep", 2, 36, "."),
    ("deeper", 2, 110, "."),
]


def variant(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"expected one occurrence of {old!r}")
    return source.replace(old, new)


def build(work, trace):
    sources = ["bootstrap/" + path for path in delivery.SOURCES["odu"]]
    seed = "bootstrap/seeds/oil-linux-x64"
    selfhost.archive(work, BASE, [seed, "bootstrap/SHA256SUMS", *sources])
    compiler = work / seed
    digest = run.sha(compiler.read_bytes())
    if f"{digest}  seeds/oil-linux-x64" not in (work / "bootstrap/SHA256SUMS").read_text().splitlines():
        raise ValueError("starting compiler checksum mismatch")
    compiler.chmod(0o700)
    info = {"base": BASE, "pre_lookahead": du.BASE, "compiler_sha256": digest,
            "common": {p: run.sha((work / p).read_bytes()) for p in sources[:-1]}}
    walker = sources[-1]
    selfhost.archive(work / "early", du.BASE, [walker])
    before = (work / walker).read_text()
    variants = {
        "before": before,
        "after": (run.ROOT / walker).read_text(),
        "early": (work / "early" / walker).read_text(),
        "fixed-five": variant(before, "wrap_sub(end, next), 0) < 4", "wrap_sub(end, next), 0) < 5"),
        "all-depths": variant(before, "path_len > 32 || cell(23) > 3 || !du_short_run(next)",
                              "!du_short_run(next)"),
    }
    for name, text in variants.items():
        path = work / f"{name}.oil"
        path.write_text(text)
        info[name] = {"walk_sha256": run.sha(path.read_bytes())}
        for arch in (["x64", "arm64"] if trace and name in du.SIDES else ["x64"]):
            image = work / f"{name}-{arch}"
            subprocess.run([compiler, "build", *sources[:-1], path, "-o", image,
                            "--target", f"linux-{arch}"], cwd=work, env={}, check=True)
            info[name][arch] = {"bytes": image.stat().st_size, "sha256": run.sha(image.read_bytes())}
    # Reuse du-next's paired runner. Each probe changes only one side.
    for name in ("early", "fixed-five", "all-depths"):
        pair = work / f"probe-{name}"
        pair.mkdir()
        left, right = ("early", "after") if name == "early" else ("before", name)
        (pair / "before-x64").hardlink_to(work / f"{left}-x64")
        (pair / "after-x64").hardlink_to(work / f"{right}-x64")
    return info


def study(work, options):
    env = selfhost.host(options.core)
    env["filesystem"] = subprocess.check_output(["stat", "-f", "-c", "%T", work], text=True).strip()
    env["oracle"] = subprocess.check_output(["du", "--version"], text=True).splitlines()[0]
    if options.qemu:
        env["qemu"] = subprocess.check_output([options.qemu, "--version"], text=True).splitlines()[0]
    images = build(work, options.qemu)
    rng = random.Random(SEED)
    results, probes, traces = {}, {}, {}
    for name, stride, depth, operand in TREES:
        tree = work / name
        target = tree / operand
        target.mkdir(parents=True)
        if stride:
            du.mixed(target, stride, depth)
        else:
            delivery.tree(target)
        args = ["-sbl", operand]
        jobs = {"apparent": args}
        if name in ("one", "five", "deep"):
            jobs["allocated"] = ["-skl", operand]
        if name in ("five", "deep"):
            jobs["filtered"] = ["-sbl", "--exclude=dir012", "--exclude=leaf", operand]
        for mode, flags in jobs.items():
            results[f"{name}/{mode}"] = du.measure(work, tree, flags, options.runs, rng)
        for probe, cases in (("early", {"one", "four", "five", "deep"}),
                             ("fixed-five", {"five", "five-prefix"}),
                             ("all-depths", {"deep"})):
            if name in cases:
                probes[f"{probe}/{name}"] = du.measure(work / f"probe-{probe}", tree, args,
                                                       options.probes, rng)
        if options.qemu and name in ("one", "four", "five", "five-two", "six", "deep"):
            traces[name] = du.trace_calls(work, tree, options.qemu, args)
    return {"environment": env, "build": images, "seed": SEED, "warmups": du.WARMUPS,
            "runs": options.runs, "probe_runs": options.probes, "results": results,
            "probes": probes, "qemu_sbl": traces}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--runs", type=int, default=101)
    parser.add_argument("--probes", type=int, default=41)
    parser.add_argument("--qemu", type=Path, help="absolute path to qemu-aarch64 for untimed traces")
    options = parser.parse_args()
    if min(options.runs, options.probes) < 1 or options.core not in os.sched_getaffinity(0):
        parser.error("choose positive run counts and a permitted logical CPU")
    os.sched_setaffinity(0, {options.core})
    with tempfile.TemporaryDirectory(prefix="oil-walk-followup-") as tmp:
        print(json.dumps(study(Path(tmp), options), indent=2, allow_nan=False))
