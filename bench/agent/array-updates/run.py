"""Time native and oarray builds and complete programs on Linux x64."""

import argparse
from datetime import datetime, timezone
from importlib import import_module
import json
import os
from pathlib import Path
import platform
from struct import unpack_from
import subprocess
import tempfile

from bench import selfhost
from bench.language.run import runner
from bootstrap.tests.targets.check_elf import check_elf
from . import cases

# Share the read study's blocking timer, fresh output layout and balanced pair shuffle.
base = import_module("bench.agent.array-reads.run")
identity = base.measure.identity
HERE = Path(__file__).resolve().parent
REVISION = "9a2de40536a336bf07f2990fc1ab205f17590f20"
CPU = 14
MAIN = (64, 73559)
REPEAT = (32, 73560)


def digest(value):
    return selfhost.sha(json.dumps(value, sort_keys=True, allow_nan=False).encode())


def plan(study):
    programs = {}
    for name, traces in cases.TRACES.items():
        probes = list(cases.probes(name))
        programs[name] = {
            "source": identity((HERE / f"{name}.oil").read_bytes()),
            "traces": {k: cases.expected(name, args) for k, args in traces.items()},
            "probes": len(probes), "probes_sha256": digest(probes),
        }
    return dict(revision=REVISION, cpu=CPU, host=selfhost.X64, targets=list(base.TARGETS),
                flags=base.STRICT, batches=cases.BATCHES, programs=programs,
                clock="perf_counter_ns", warmups=base.measure.WARMUPS, pairs=study[0], shuffle=study[1],
                columns=["job", "order (L lowered, N native)", "first_ns", "second_ns"])


def jobs():
    for name, traces in cases.TRACES.items():
        for profile in traces:
            yield f"run/{name}/{profile}"
        for stage in ("build", "full"):
            for target in base.TARGETS:
                yield f"{stage}/{name}/{target}"


def schedule(study):
    for row in base.measure.schedule(jobs(), *study):
        yield [(job, "LN" if first == "oil" else "NL") for job, first in row]


def tools(work):
    selfhost.archive(work, REVISION, {"bootstrap/oil.oil", "bootstrap/SHA256SUMS",
                                      *(f"bootstrap/seeds/oil-{t}" for t in base.TARGETS),
                                      *(f"bootstrap/tools/{p}" for p in base.TOOLS)})
    boot = work / "bootstrap"
    source = boot / "oil.oil"
    sums = (boot / "SHA256SUMS").read_text().splitlines()
    info = {"source": identity(source.read_bytes())}
    for target in base.TARGETS:
        seed = boot / f"seeds/oil-{target}"
        data = seed.read_bytes()
        check_elf(data, target)
        if [h for h, path in map(str.split, sums) if path == f"seeds/{seed.name}"] != [selfhost.sha(data)]:
            raise ValueError(f"seed checksum mismatch for {target}")
        seed.chmod(0o700)
        info[seed.name] = identity(data)

    host = boot / "seeds/oil-linux-x64"
    base.checked([host, "check", *base.STRICT, source])
    for target in base.TARGETS:
        stage = work / ("oil" if target == selfhost.X64 else "oil-arm64")
        base.checked([host, "build", *base.STRICT, source, "-o", stage, "--target", target])
        if stage.read_bytes() != (boot / f"seeds/oil-{target}").read_bytes():
            raise ValueError(f"{target} compiler rebuild differs from seed")
        lower = work / ("oarray" if target == selfhost.X64 else "oarray-arm64")
        base.checked(["bash", boot / "tools/oarray/build.sh", lower, target],
                     env={"OIL_SEED": str(host), "TMPDIR": str(work), "PATH": os.defpath})
        check_elf(lower.read_bytes(), target)
        info[lower.name] = identity(lower.read_bytes())
    return info


def function_bytes(image, metadata):
    """Linux oil.map1 ranges run from the first user function through EOF."""
    magic, cpu, length, checksum, _, files, count, _ = unpack_from("<8s7Q", metadata)
    h = 14695981039346656037
    for byte in image:
        h = ((h ^ byte) * 1099511628211) & (2**64 - 1)
    if (magic, cpu, length, checksum, files) != (b"oil.map1", unpack_from("<H", image, 18)[0],
                                                len(image), h, 1):
        raise ValueError("map header does not match single-source ELF")
    path_bytes, = unpack_from("<Q", metadata, 72)
    first, = unpack_from("<Q", metadata, 80 + path_bytes)
    size = 0x400000 + len(image) - first
    if not count or not 0 < size < len(image):
        raise ValueError("missing user functions")
    return size


def preflight(work, design):
    """Check both compilers, both lowerers and every form on both Linux targets."""
    qemu = runner(selfhost.ARM, selfhost.X64)
    manifest = {"tools": tools(work), "programs": {}}
    for name, case in design["programs"].items():
        root = work / name
        root.mkdir()
        src, lowered = root / "N-source.oil", root / "L-source.oil"
        src.write_bytes((HERE / f"{name}.oil").read_bytes())
        if identity(src.read_bytes()) != case["source"]:
            raise ValueError("source changed during collection")
        with src.open("rb") as stdin, lowered.open("xb") as stdout:
            base.checked([work / "oarray"], stdin=stdin, stdout=stdout, expected=None)
        control = lowered.read_bytes()
        if b"array_set(" in control or control.count(b"fn OarraySet") != 1:
            raise ValueError(f"missing update helper for {name}")
        with src.open("rb") as stdin:
            base.checked([*qemu, work / "oarray-arm64"], env=os.environ, stdin=stdin, expected=control)
        images = {}
        traces = [*case["traces"].values(), *cases.probes(name)]
        for side, source in (("L", lowered), ("N", src)):
            base.checked([work / "oil", "check", *base.STRICT, source])
            guest = [*qemu, work / "oil-arm64"]
            base.checked([*guest, "check", *base.STRICT, source], env=os.environ)
            for target in base.TARGETS:
                image = root / f"{side}-{target}"
                metadata = image.with_suffix(".map")
                base.checked([work / "oil", "build", "--map", metadata, *base.STRICT, source,
                              "-o", image, "--target", target])
                data = image.read_bytes()
                check_elf(data, target)
                other = image.with_suffix(".guest")
                base.checked([*guest, "build", *base.STRICT, source, "-o", other, "--target", target],
                             env=os.environ)
                if other.read_bytes() != data:
                    raise ValueError(f"cross-compiler mismatch for {image.name}")
                images[image.name] = dict(identity(data), function_bytes=function_bytes(
                    data, metadata.read_bytes()))
                prefix = qemu if target == selfhost.ARM else []
                for trace in traces:
                    base.checked([*prefix, image, *trace["args"]], env=os.environ if prefix else None,
                                 expected=trace["stdout"].encode())
        manifest["programs"][name] = {"lowered": identity(control), "images": images}
    return manifest


def stamp():
    if os.sched_getaffinity(0) != {CPU}:
        raise ValueError("lost CPU affinity")
    return dict(utc=datetime.now(timezone.utc).isoformat(), affinity=[CPU], load=list(os.getloadavg()))


def collect(work, study):
    design = plan(study)
    manifest = preflight(work, design)
    cpu = Path(f"/sys/devices/system/cpu/cpu{CPU}")
    qemu = runner(selfhost.ARM, selfhost.X64)
    host = dict(selfhost.host(CPU),
                siblings=(cpu / "topology/thread_siblings_list").read_text().strip(),
                governor=(cpu / "cpufreq/scaling_governor").read_text().strip(),
                filesystem=subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
                qemu=subprocess.check_output([*qemu, "--version"], text=True).splitlines()[0])
    report = dict(plan=design, manifest=manifest, host=host, start=stamp())
    rounds = []
    serial = 0
    for row in schedule(study):
        samples = []
        for job, order in row:
            values = [base.timed(work, design, job, side, serial + i) for i, side in enumerate(order)]
            samples.append([job, order, *values])
            serial += 2
        rounds.append(dict(samples=samples, end=stamp()))
    return report, rounds


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--repeat", action="store_true")
    args = cli.parse_args()
    if ((platform.system(), platform.machine()) != ("Linux", "x86_64")
            or CPU not in os.sched_getaffinity(0)):
        cli.error(f"requires Linux x64 and logical CPU {CPU}")
    os.sched_setaffinity(0, {CPU})
    with tempfile.TemporaryDirectory() as tmp:
        report, rounds = collect(Path(tmp).resolve(), REPEAT if args.repeat else MAIN)
    with args.output.open("x") as out:
        out.write(json.dumps(report, indent=2, allow_nan=False)[:-2] + ',\n  "rounds": [\n')
        out.write(",\n".join("    " + json.dumps(row, separators=(",", ":")) for row in rounds))
        out.write("\n  ]\n}\n")


if __name__ == "__main__":
    main()
