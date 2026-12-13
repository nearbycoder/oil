"""Collect PERF-2 or replay its output checks on native Linux x64."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from . import fixtures

lab = import_module("bench.agent.commands-options.collect")
expect, identity, sha = lab.expect, lab.identity, lab.suite.sha
HERE = Path(__file__).resolve().parent
REVISION = "242765562d7962ede8e498309593a8407053fd73"
ENV = {"LC_ALL": "C"}
TOOLS = {"O": "odu", "B": "bdu", "N": "du", "D": "ordinary"}
FILESYSTEMS = ("tmpfs", "btrfs")
JOBS = [(fs, shape) for fs in FILESYSTEMS for shape in fixtures.SHAPES
        if fs == "tmpfs" or shape != "million"]


def protocol():
    # The candidate compiler has advanced since the tag. Its two stages must
    # agree with each other. The command sources and images still match PERF-1.
    data = (HERE.parent / "perf-baseline/evidence.json").read_bytes()
    expect(sha(data), "6a77af1563f57acfc616b043ae8f366a8fc66154be1168cb59cc975c30e08722", "PERF-1")
    baseline = json.loads(data)
    pins = (HERE.parent / "commands-passes/v0.2.0/nine/pins.json").read_bytes()
    expect(sha(pins), baseline["campaigns"]["nine"]["sha256"]["pins.json"], "release pins")
    sources = json.loads(pins)["sources"]
    images = {name: baseline["images"][name] for name in ("odu", "bdu", "du")}
    images["ordinary"] = images["odu"]
    images["meter"] = dict(bytes=16376, sha256="907a9244b127ca514e1caf52ae8843bbc3bcc541b8a560413144b36cd5c5b218")
    versions = baseline["peer_versions"]
    return dict(schema="oil.disk-03.v1", revision=REVISION, target="linux-x64",
                manifest_sha256=baseline["measured"]["manifest_sha256"], seed=baseline["measured"]["seed"],
                compiler_source=dict(bytes=457543, sha256="cda9afab4f38013123d74639563e113c0ed3ef329524a65b4f8eae9f7fdc1f0d"),
                stage1_and_rebuild=dict(bytes=323465, sha256="e595e0c9cd0ce5132713349e077a7470ae0c1c3165b08ab4a5da3bad16715ef0"),
                sources=[[p, sources[p]] for p in lab.freestanding.SOURCES["odu"]],
                flags={"ordinary": [], "odu": baseline["strict"]}, images=images,
                versions={"odu": "odu (freestanding Oil) 0.2.0", "du": versions["du"],
                          "bdu": "bdu " + versions["bdu"], "clang": "clang version 23.1.3"},
                meter_source_sha256="d5ce10e737e5a007b8212e63e72168b3ee8244b95edc65b5a283b3bd130cc85b",
                harness={p.name: sha(p.read_bytes()) for p in (Path(__file__), Path(fixtures.__file__))},
                affinity=[lab.CORE], warmups=lab.WARMUPS, environment=ENV, cache="warm",
                tools=TOOLS, columns=["wall_ns", "cpu_ns", "peak_rss_KiB", "exit", "stdout", "stderr_bytes"])


def build(work, plan, blood):
    paths = [p for p, _ in plan["sources"]]
    files = [lab.SEED, "SHA256SUMS", "oil.oil", *paths]
    lab.selfhost.archive(work, REVISION, ["bootstrap/" + p for p in files] + ["bench/meter.c"])
    boot = work / "bootstrap"
    seed = boot / lab.SEED
    manifest = (boot / "SHA256SUMS").read_bytes()
    expect(sha(manifest), plan["manifest_sha256"], "manifest")
    expect([h for h, p in map(str.split, manifest.decode().splitlines()) if p == lab.SEED],
           [plan["seed"]["sha256"]], "manifest entry")
    expect(identity(seed.read_bytes()), plan["seed"], "seed")
    expect(identity((boot / "oil.oil").read_bytes()), plan["compiler_source"], "compiler source")
    for path, digest in plan["sources"]:
        expect(sha((boot / path).read_bytes()), digest, path)
    seed.chmod(0o700)
    builds = {}

    def compile_image(compiler, args, name, pin):
        target = work / name
        report = json.loads(subprocess.check_output([compiler, "check", "--json", "--all", *args],
                                                    cwd=boot, env={}, timeout=60))
        if not report["ok"] or report["diagnostics"] or report["imageBytes"] != pin["bytes"]:
            raise ValueError(f"{name} check failed: {report}")
        start = time.monotonic_ns()
        subprocess.run([compiler, "build", *args, "-o", target], cwd=boot, env={}, check=True, timeout=60)
        duration = time.monotonic_ns() - start
        data = target.read_bytes()
        lab.check_elf(data, plan["target"])
        expect(identity(data), pin, name)
        builds[name] = dict(compiler=compiler.name, args=args, check=report,
                            build_ns=duration, image=identity(data))
        return target

    first = compile_image(seed, ["oil.oil"], "stage1", plan["stage1_and_rebuild"])
    rebuilt = compile_image(first, ["oil.oil"], "rebuilt", plan["stage1_and_rebuild"])
    for name, flags in plan["flags"].items():
        compile_image(rebuilt, [*flags, *paths], name, plan["images"][name])

    for name, src in (("bdu", blood / "bdu"), ("du", shutil.which("du"))):
        if not src:
            raise ValueError(f"missing {name}")
        shutil.copyfile(src, work / name)
        (work / name).chmod(0o700)
        expect(identity((work / name).read_bytes()), plan["images"][name], name)
    for name, version in plan["versions"].items():
        exe = "clang" if name == "clang" else work / name
        output = subprocess.check_output([exe, "--version"], text=True, timeout=10,
                                         env={**os.environ, **ENV} if name == "clang" else ENV)
        expect(output.splitlines()[0], version, name + " version")
    meter = work / "bench/meter.c"
    expect(sha(meter.read_bytes()), plan["meter_source_sha256"], "meter source")
    subprocess.run(["clang", "-O2", meter, "-o", work / "meter"], check=True, timeout=30)
    expect(identity((work / "meter").read_bytes()), plan["images"]["meter"], "meter")
    return builds


def arguments(flag, side):
    return [TOOLS[side], *(["-j", "1"] if side == "B" else []), flag, "."]


def invoke(work, root, side, flag, expected, timed):
    name, *args = arguments(flag, side)
    cmd = [work / name, *args]
    if timed:
        cmd.insert(0, work / "meter")
    proc = subprocess.run(cmd, cwd=root, env=ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    if proc.returncode or proc.stdout != expected.encode():
        raise ValueError(f"{name} {flag} failed: {proc.returncode}, {proc.stdout[:80]!r}, {proc.stderr[:100]!r}")
    if not timed:
        if proc.stderr:
            raise ValueError(f"{name} {flag}: {proc.stderr[:100]!r}")
        return [proc.returncode, proc.stdout.decode(), len(proc.stderr)]
    # bench/meter.c only succeeds on normal exit 0. No non-meter stderr allowed.
    if not re.fullmatch(rb"[0-9]+\.[0-9]{4} [0-9]+\.[0-9]{4} [0-9]+\n", proc.stderr):
        raise ValueError(f"{name} {flag}: unexpected meter output {proc.stderr[:100]!r}")
    wall, cpu, rss = proc.stderr.split()
    return [int(x.replace(b".", b"")) * 100 for x in (wall, cpu)] + [int(rss), 0, proc.stdout.decode(), 0]


def schedule(seed, flags, rounds):
    rng = random.Random(seed)
    first = {flag: rng.choice(lab.ORDERS) for flag in flags}
    for step in (1, -1):
        yield [(flag, first[flag][::step]) for flag in rng.sample(flags, len(flags))]
    for _ in range(rounds // 6):
        block = {flag: rng.sample(lab.ORDERS, 6) for flag in flags}
        for i in range(6):
            yield [(flag, block[flag][i]) for flag in rng.sample(flags, len(flags))]


def jobs():
    for run, seed in enumerate(lab.SEEDS, 1):
        for fs, shape in (JOBS if run == 1 else reversed(JOBS)):
            rounds = 360 if shape == "shallow" else 36
            yield dict(run=run, filesystem=fs, shape=shape, seed=seed + JOBS.index((fs, shape)), rounds=rounds)


def experiment(work, base, job, timed):
    shape = job["shape"]
    storage = fixtures.storage(base, shape)
    expect(storage["filesystem"], job["filesystem"], "fixture filesystem")
    print(f"Run {job['run']} {job['filesystem']} {shape}", file=sys.stderr, flush=True)
    with TemporaryDirectory(dir=base, prefix="oil-disk-") as tmp:
        root = Path(tmp)
        fixtures.create(root, shape)
        tree = fixtures.inspect(root, shape)
        # Allow pending filesystem allocation to settle before *any* launches.
        for _ in range(4):
            again = fixtures.inspect(root, shape)
            if again == tree:
                break
            tree = again
        else:
            raise ValueError("unstable fixture")
        oracle = fixtures.oracle(tree)

        def parity():
            return {flag: {side: invoke(work, root, side, flag, expected, False) for side in TOOLS}
                    for flag, expected in oracle.items()}

        before = parity()
        samples = []
        if timed:
            for order in schedule(job["seed"], list(oracle), job["rounds"]):
                stamp, load = time.time_ns(), os.getloadavg()[0]
                trials = [[flag, sides, *(invoke(work, root, side, flag, oracle[flag], True)
                                          for side in sides)] for flag, sides in order]
                samples.append([stamp, load, trials])
        end = time.time_ns()
        after = parity()
        final = fixtures.inspect(root, shape)
        expect(final, tree, "postflight tree")
        return dict(job=job, storage=storage, tree=tree, final=final, oracle=oracle,
                    commands={f: {s: arguments(f, s) for s in TOOLS} for f in oracle},
                    preflight=before, samples=samples, end_ns=end, postflight=after)


def collect(disk, blood, output, small=False):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or lab.CORE not in os.sched_getaffinity(0):
        raise ValueError("Linux x64 with CPU 9 available required")
    os.sched_setaffinity(0, {lab.CORE})
    plan = protocol()
    with TemporaryDirectory(prefix="oil-disk-build-") as tmp:
        work = Path(tmp)
        host = lab.host(work)
        expect(host["filesystem"], "tmpfs", "TMPDIR filesystem")
        expect(host["clang"], plan["versions"]["clang"], "clang version")
        builds = build(work, plan, blood)
        header = dict(plan=plan, host=host, builds=builds, affinity=sorted(os.sched_getaffinity(0)))
        if output:
            print(json.dumps(header, indent=2)[:-2] + ',\n  "runs": [', file=output)
        count = 0
        for job in jobs():
            if not output and (job["run"] == 2 or (small and job["shape"] == "million")):
                continue
            base = work if job["filesystem"] == "tmpfs" else disk
            record = experiment(work, base, job, bool(output))
            if output:
                # Keep one round per line, and flush completed trees as we go.
                samples = record.pop("samples")
                if count:
                    print(",", file=output)
                print(json.dumps(record, indent=2)[:-2] + ',\n  "samples": [', file=output)
                print(",\n".join("    " + json.dumps(row, allow_nan=False) for row in samples), file=output)
                print("  ]\n}", file=output, end="", flush=True)
            count += 1
        if output:
            print("\n  ]\n}", file=output)
        return count


def terminate(signum, frame):
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disk", type=Path, required=True, help="existing Btrfs scratch directory")
    parser.add_argument("--collect", type=Path, metavar="NEW_JSON", help="otherwise replay parity without timing")
    parser.add_argument("--small", action="store_true", help="omit the million-entry tree in untimed replay")
    args = parser.parse_args()
    if args.collect and (args.collect.exists() or args.small):
        parser.error("collection needs a fresh output path and all fixtures")
    if not os.environ.get("BLOOD_DIR"):
        parser.error("set BLOOD_DIR to the pinned bdu directory")
    signal.signal(signal.SIGTERM, terminate)
    disk, blood = args.disk.resolve(), Path(os.environ["BLOOD_DIR"])
    if args.collect:
        with args.collect.open("x") as output:
            collect(disk, blood, output)
    else:
        count = collect(disk, blood, None, args.small)
        print(f"Rebuilt compiler and both odu images. All {count} fixture checks passed.")


if __name__ == "__main__":
    main()
