"""Rerun array-reads with adjacent, independently scheduled binary comparisons."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

from bench import selfhost
from bootstrap.tests.targets.check_elf import check_elf

original = import_module("bench.agent.array-reads.check")
base = original.run
identity = base.measure.identity
HERE = Path(__file__).resolve().parent
DIRECT = "9f2ea92ee62390ecdd6ebe7ed6079cac7b68609c"
COMBINED = "65e192eaa0d21075ff6b13ebf50aa7c8402f210d"
MAIN = (64, 73557)
REPEAT = (32, 73558)


def plan(study):
    return dict(base.plan(study), direct=DIRECT, combined=COMBINED,
                columns=["comparison/job", "order (L lowered, P previous, N new)",
                         "first_ns", "second_ns"])


def jobs():
    for pair in ("LN", "PN", "LP"):
        for job in base.jobs():
            # Full includes oarray, so it only applies to the lowered comparison.
            if pair == "LN" or job.startswith("run/") or (pair == "PN" and job.startswith("build/")):
                yield f"{pair}/{job}"


def schedule(study):
    for row in base.measure.schedule(jobs(), *study):
        yield [(job, job[:2] if first == "oil" else job[:2][::-1]) for job, first in row]


def source(revision):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "show", f"{revision}:bootstrap/oil.oil"],
        cwd=HERE, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})


def stage(previous, root, revision):
    root.mkdir()
    src = root / "oil.oil"
    src.write_bytes(source(revision))
    oil = root / "oil"
    base.checked([previous / "oil", "check", *base.STRICT, src])
    base.checked(base.build(previous, src, oil, selfhost.X64))
    check_elf(oil.read_bytes(), selfhost.X64)
    base.checked(base.build(root, src, root / "self", selfhost.X64))
    if (root / "self").read_bytes() != oil.read_bytes():
        raise ValueError(f"{revision} failed to self-rebuild")
    return {"source": identity(src.read_bytes()), "stage": identity(oil.read_bytes())}


def preflight(work, design, *, combined_only=False):
    previous, direct, combined = work / "P", work / "N", work / "C"
    baseline = base.preflight(previous, design)
    if (selfhost.sha(json.dumps(baseline, sort_keys=True).encode()) != original.MANIFEST or
            source(base.REVISION) != (previous / "bootstrap/oil.oil").read_bytes()):
        raise ValueError("previous tools, lowered sources or programs changed")
    # The isolated compiler commit can be absent in a clone of the combined branch.
    manifest = {"previous": baseline}
    if not combined_only:
        manifest["direct"] = stage(previous, direct, DIRECT)
        (direct / "oarray").hardlink_to(previous / "oarray")
    manifest["combined"] = stage(previous, combined, COMBINED)
    manifest["images"] = {}
    roots = (combined,) if combined_only else (direct, combined)
    for name, case in design["programs"].items():
        images = manifest["images"][name] = {}
        for root in roots:
            (root / name).mkdir()
            for side in "LN":
                src = root / name / f"{side}-source.oil"
                src.write_bytes((previous / name / src.name).read_bytes())
                base.checked([root / "oil", "check", *base.STRICT, src])
                for target in base.TARGETS:
                    image = root / name / f"{side}-{target}"
                    base.checked(base.build(root, src, image, target))
                    data = image.read_bytes()
                    check_elf(data, target)
                    if side == "L" and data != (previous / name / image.name).read_bytes():
                        raise ValueError(f"{name}: lowered control changed on {target}")
                    if root != roots[0] and data != (direct / name / image.name).read_bytes():
                        raise ValueError(f"{name}: combined compiler changed {image.name}")
                    images[image.name] = identity(data)
                    # The original preflight already ran the identical lowered bytes.
                    if side == "N" and root == roots[0]:
                        prefix = base.runner(target, selfhost.X64)
                        for trace in [*case["traces"].values(), *base.cases.probes(name)]:
                            base.checked([*prefix, image, *trace["args"]],
                                         env=os.environ if prefix else None,
                                         expected=trace["stdout"].encode())
    return manifest


def collect(work, study):
    design = plan(study)
    manifest = preflight(work, design)
    cpu = Path(f"/sys/devices/system/cpu/cpu{base.CPU}")
    qemu = base.runner(selfhost.ARM, selfhost.X64)
    host = dict(selfhost.host(base.CPU),
                siblings=(cpu / "topology/thread_siblings_list").read_text().strip(),
                governor=(cpu / "cpufreq/scaling_governor").read_text().strip(),
                filesystem=subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
                qemu=subprocess.check_output([*qemu, "--version"], text=True).splitlines()[0])
    report = dict(plan=design, manifest=manifest, host=host, start=base.stamp())
    rounds = []
    serial = 0
    for row in schedule(study):
        samples = []
        for key, order in row:
            pair, job = key.split("/", 1)
            values = []
            for side in order:
                # Each compiler directory follows the original L/N source and image layout.
                compiler = pair[1] if side == "L" else side
                form = "L" if side == "L" else "N"
                values.append(base.timed(work / compiler, design, job, form, serial))
                serial += 1
            samples.append([key, order, *values])
        rounds.append(samples)
    report["end"] = base.stamp()
    return report, rounds


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--repeat", action="store_true")
    args = cli.parse_args()
    if ((platform.system(), platform.machine()) != ("Linux", "x86_64")
            or base.CPU not in os.sched_getaffinity(0)):
        cli.error(f"requires Linux x64 and logical CPU {base.CPU}")
    os.sched_setaffinity(0, {base.CPU})
    with args.output.open("x") as out, tempfile.TemporaryDirectory() as tmp:
        report, rounds = collect(Path(tmp).resolve(), REPEAT if args.repeat else MAIN)
        out.write(json.dumps(report, indent=2, allow_nan=False)[:-2] + ',\n  "rounds": [\n')
        out.write(",\n".join("    " + json.dumps(row, separators=(",", ":")) for row in rounds))
        out.write("\n  ]\n}\n")


if __name__ == "__main__":
    main()
