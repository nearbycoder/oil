"""Collect adjacent pairs for checked Oil reads. Only Linux x64 processes are timed."""

import argparse
from datetime import datetime, timezone
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
from time import perf_counter_ns

from bench import selfhost
from bench.language.run import runner
from bootstrap.tests.targets.check_elf import check_elf
from . import cases

measure = import_module("bench.agent.apple-tools.measure")
HERE = Path(__file__).resolve().parent
REVISION = "6997768347a13ae81091b7ab21bdd799e3161880"
CPU = 12
MAIN = (64, 73555)
REPEAT = (32, 73556)
TARGETS = (selfhost.X64, selfhost.ARM)
STRICT = ["--must-use", "--strict-borrows"]
TOOLS = ("oarray/build.sh", "oarray/arrays.oil", "oarray/emit.oil", "oarray/main.oil",
         "ocheck/prepare.oil", "ocheck/single.oil", "ocheck/oneshot.oil")


def plan(study):
    pairs, shuffle = study
    programs = {}
    for name, traces in cases.TRACES.items():
        probes = cases.probes(name)
        programs[name] = {
            "source": measure.identity((HERE / f"{name}.oil").read_bytes()),
            "traces": {k: cases.expected(name, args) for k, args in traces.items()},
            "probes": len(probes),
            "probes_sha256": selfhost.sha(json.dumps(probes, sort_keys=True).encode()),
        }
    return dict(revision=REVISION, cpu=CPU, host=selfhost.X64, targets=list(TARGETS),
                flags=STRICT, batches=cases.BATCHES, programs=programs,
                clock="perf_counter_ns", warmups=measure.WARMUPS, pairs=pairs, shuffle=shuffle,
                columns=["job", "order (L lowered, N native)", "first_ns", "second_ns"])


def jobs():
    for name, traces in cases.TRACES.items():
        for profile in traces:
            yield f"run/{name}/{profile}"
        for stage in ("build", "full"):
            for target in TARGETS:
                yield f"{stage}/{name}/{target}"


def schedule(study):
    for row in measure.schedule(jobs(), *study):
        yield [(job, "LN" if first == "oil" else "NL") for job, first in row]


def checked(command, *, env=None, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            expected=b""):
    proc = subprocess.run(command, env={} if env is None else env, stdin=stdin,
                          stdout=stdout, stderr=subprocess.PIPE, timeout=30, check=True)
    if proc.stderr or proc.stdout != expected:
        raise ValueError(f"unexpected output from {command}: {proc.stdout!r} {proc.stderr!r}")


def tools(work):
    selfhost.archive(work, REVISION, {"bootstrap/oil.oil", "bootstrap/SHA256SUMS",
                                      "bootstrap/seeds/oil-linux-x64",
                                      *(f"bootstrap/tools/{p}" for p in TOOLS)})
    boot = work / "bootstrap"
    seed, source = boot / "seeds/oil-linux-x64", boot / "oil.oil"
    data = seed.read_bytes()
    check_elf(data, selfhost.X64)
    manifest = (boot / "SHA256SUMS").read_text().splitlines()
    if manifest.count(f"{selfhost.sha(data)}  seeds/oil-linux-x64") != 1:
        raise ValueError("seed checksum mismatch")
    seed.chmod(0o700)
    oil, lower = work / "oil", work / "oarray"
    checked([seed, "build", source, "-o", oil, "--target", selfhost.X64])
    if oil.read_bytes() != data:
        raise ValueError("compiler did not reproduce the pinned seed")
    checked(["bash", boot / "tools/oarray/build.sh", lower, selfhost.X64],
            env={"OIL_SEED": str(oil), "PATH": os.defpath, "TMPDIR": str(work)})
    check_elf(lower.read_bytes(), selfhost.X64)
    return {"source": measure.identity(source.read_bytes()), "seed_and_stage": measure.identity(data),
            "oarray": measure.identity(lower.read_bytes())}


def build(work, source, image, target):
    return [work / "oil", "build", *STRICT, source, "-o", image, "--target", target]


def preflight(work, design):
    """Rebuild both forms, check ELF layout and execute all profile and single-request oracles."""
    qemu = runner(selfhost.ARM, selfhost.X64)
    manifest = {"tools": tools(work), "programs": {}}
    for name, case in design["programs"].items():
        root = work / name
        root.mkdir()
        native, lowered = root / "N-source.oil", root / "L-source.oil"
        native.write_bytes((HERE / f"{name}.oil").read_bytes())
        if measure.identity(native.read_bytes()) != case["source"]:
            raise ValueError("source changed during collection")
        with native.open("rb") as src, lowered.open("xb") as dst:
            checked([work / "oarray"], stdin=src, stdout=dst, expected=None)
        if b"OarrayGet" not in lowered.read_bytes() or b"array_get(" in lowered.read_bytes():
            raise ValueError(f"{name}: expected record helpers for all reads")
        images = {}
        for side, source in (("L", lowered), ("N", native)):
            checked([work / "oil", "check", *STRICT, source])
            for target in TARGETS:
                image = root / f"{side}-{target}"
                checked(build(work, source, image, target))
                data = image.read_bytes()
                check_elf(data, target)
                images[image.name] = measure.identity(data)
                prefix = qemu if target == selfhost.ARM else []
                for trace in [*case["traces"].values(), *cases.probes(name)]:
                    checked([*prefix, image, *trace["args"]], env=None if not prefix else os.environ,
                            expected=trace["stdout"].encode())
        manifest["programs"][name] = {"lowered": measure.identity(lowered.read_bytes()),
                                      "images": images}
    return manifest


def timed(work, design, job, side, serial):
    stage, name, variant = job.split("/")
    root = work / name
    source = root / f"{side}-source.oil"
    image = root / f"out-{serial:04d}"
    translate = stage == "full" and side == "L"
    if stage == "run":
        trace = design["programs"][name]["traces"][variant]
        command = [root / f"{side}-{selfhost.X64}", *trace["args"]]
        expected = trace["stdout"].encode()
    else:
        if translate:
            source = root / f"src-{serial:04d}.oil"
        command = build(work, source, image, variant)
        expected = b""

    # Both launches in a full lowered build are inside one wall interval.
    # Use blocking waits, avoiding timeout polling on sub-millisecond builds.
    start = perf_counter_ns()
    if translate:
        with (root / "N-source.oil").open("rb") as src, source.open("xb") as dst:
            lower = subprocess.run([work / "oarray"], stdin=src, stdout=dst, stderr=subprocess.PIPE,
                                   env={}, check=True)
    proc = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, env={}, check=True)
    elapsed = perf_counter_ns() - start

    if proc.stderr or proc.stdout != expected:
        raise ValueError(f"{job}/{side}: unexpected output {proc.stdout!r} {proc.stderr!r}")
    if translate and (lower.stderr or source.read_bytes() != (root / "L-source.oil").read_bytes()):
        raise ValueError(f"{job}: translation mismatch")
    if stage != "run" and (not os.access(image, os.X_OK) or
                           image.read_bytes() != (root / f"{side}-{variant}").read_bytes()):
        raise ValueError(f"{job}/{side}: build mismatch")
    return elapsed


def stamp():
    if os.sched_getaffinity(0) != {CPU}:
        raise ValueError("lost CPU affinity")
    return dict(utc=datetime.now(timezone.utc).isoformat(), affinity=[CPU], load=list(os.getloadavg()))


def collect(work, study):
    design = plan(study)
    manifest = preflight(work, design)
    sys_cpu = Path(f"/sys/devices/system/cpu/cpu{CPU}")
    qemu = runner(selfhost.ARM, selfhost.X64)
    host = dict(selfhost.host(CPU),
                siblings=(sys_cpu / "topology/thread_siblings_list").read_text().strip(),
                governor=(sys_cpu / "cpufreq/scaling_governor").read_text().strip(),
                filesystem=subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
                qemu=subprocess.check_output([*qemu, "--version"], text=True).splitlines()[0])
    report = dict(plan=design, manifest=manifest, host=host, start=stamp())
    rounds = []
    serial = 0
    for row in schedule(study):
        samples = []
        for job, order in row:
            values = [timed(work, design, job, side, serial + i) for i, side in enumerate(order)]
            samples.append([job, order, *values])
            serial += 2
        rounds.append(samples)
    report["end"] = stamp()
    return report, rounds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeat", action="store_true", help="32 pairs with a different shuffle")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x64")
    if CPU not in os.sched_getaffinity(0):
        parser.error(f"logical CPU {CPU} unavailable")
    os.sched_setaffinity(0, {CPU})
    with args.output.open("x") as out, tempfile.TemporaryDirectory() as tmp:
        report, rounds = collect(Path(tmp).resolve(), REPEAT if args.repeat else MAIN)
        out.write(json.dumps(report, indent=2, allow_nan=False)[:-2] + ',\n  "rounds": [\n')
        out.write(",\n".join("    " + json.dumps(row) for row in rounds))
        out.write("\n  ]\n}\n")


if __name__ == "__main__":
    main()
