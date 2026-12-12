"""Compare current, patched and lowered checked updates in adjacent x64 pairs."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

from bench import selfhost
from bench.language.run import runner
from bootstrap.tests.targets.check_elf import check_elf

prior = import_module("bench.agent.array-updates.run")
base = prior.base
HERE = Path(__file__).resolve().parent
PATCH = HERE / "candidate.patch"
REVISION = "3d5118430adcd4fd8af6df9dadaeba7b9431b7b2"
CANDIDATE = "4ec9110103c8249566a40b2f14c1ea1ba134551013723219bad8af8d53b6cfe8"
MAIN = (64, 73561)
REPEAT = (32, 73562)


def plan(study):
    return dict(prior.plan(study), revision=REVISION, patch=prior.identity(PATCH.read_bytes()),
                candidate_sha256=CANDIDATE,
                columns=["comparison/job", "order (C current, P patched, L lowered)",
                         "first_ns", "second_ns"])


def jobs():
    for stage in ("run", "build", "full"):
        # Full starts with the original source and charges L for translation.
        for pair in (("CP", "LP", "LC") if stage != "full" else ("LP", "LC")):
            for job in prior.jobs():
                if job.startswith(stage + "/"):
                    yield f"{pair}/{job}"


def schedule(study):
    for row in base.measure.schedule(jobs(), *study):
        yield [(key, key[:2] if first == "oil" else key[:2][::-1]) for key, first in row]


def patch_source(root, original):
    """Only the compiler source is present when applying the candidate."""
    src = root / "bootstrap/oil.oil"
    src.parent.mkdir(parents=True)
    src.write_bytes(original)
    # TMPDIR can itself be inside a Git checkout. Don't let its prefix skip the patch.
    subprocess.run(["git", "apply", "--include=bootstrap/oil.oil", PATCH], cwd=root,
                   env={"PATH": os.defpath, "GIT_CEILING_DIRECTORIES": str(root.parent)}, check=True)
    if selfhost.sha(src.read_bytes()) != CANDIDATE:
        raise ValueError("patched source mismatch")


def tools(work, qemu):
    current, patched = work / "C", work / "P"
    selfhost.archive(current, REVISION, {"bootstrap/oil.oil", "bootstrap/SHA256SUMS",
                                         *(f"bootstrap/seeds/oil-{t}" for t in base.TARGETS),
                                         *(f"bootstrap/tools/{p}" for p in base.TOOLS)})
    boot = current / "bootstrap"
    patch_source(patched, (boot / "oil.oil").read_bytes())
    sums = (boot / "SHA256SUMS").read_text().splitlines()
    seeds = {}
    for target in base.TARGETS:
        seed = boot / f"seeds/oil-{target}"
        data = seed.read_bytes()
        check_elf(data, target)
        if sums.count(f"{selfhost.sha(data)}  seeds/{seed.name}") != 1:
            raise ValueError(f"unexpected seed for {target}")
        seed.chmod(0o700)
        seeds[target] = seed

    info = {}
    for root in (current, patched):
        source = root / "bootstrap/oil.oil"
        info[root.name] = {"source": prior.identity(source.read_bytes())}
        compiler = seeds[selfhost.X64] if root == current else current / "oil"
        base.checked([compiler, "check", *base.STRICT, source])
        images = {selfhost.X64: root / "oil", selfhost.ARM: root / "oil-arm64"}
        for target, image in images.items():
            base.checked([compiler, "build", *base.STRICT, source, "-o", image, "--target", target])
            data = image.read_bytes()
            check_elf(data, target)
            if root == current and data != seeds[target].read_bytes():
                raise ValueError(f"current compiler differs from {target} seed")
            info[root.name][target] = prior.identity(data)
        for host, compiler in images.items():
            prefix = qemu if host == selfhost.ARM else []
            env = os.environ if prefix else None
            base.checked([*prefix, compiler, "check", *base.STRICT, source], env=env)
            for target, image in images.items():
                rebuilt = root / f"{host}-to-{target}"
                base.checked([*prefix, compiler, "build", *base.STRICT, source, "-o", rebuilt,
                              "--target", target], env=env)
                if rebuilt.read_bytes() != image.read_bytes():
                    raise ValueError(f"{root.name} failed to reproduce {target} from {host}")

    # Use one fixed oarray translation for both compilers.
    for target in base.TARGETS:
        lower = current / ("oarray" if target == selfhost.X64 else "oarray-arm64")
        base.checked(["bash", boot / "tools/oarray/build.sh", lower, target],
                     env={"OIL_SEED": str(current / "oil"), "TMPDIR": str(work), "PATH": os.defpath})
        check_elf(lower.read_bytes(), target)
        info[lower.name] = prior.identity(lower.read_bytes())
    (patched / "oarray").hardlink_to(current / "oarray")
    return info


def translate(root, name, case, qemu):
    folder = root / name
    folder.mkdir()
    src, lowered = folder / "N-source.oil", folder / "L-source.oil"
    src.write_bytes((prior.HERE / f"{name}.oil").read_bytes())
    if prior.identity(src.read_bytes()) != case["source"]:
        raise ValueError("source changed during collection")
    with src.open("rb") as stdin, lowered.open("xb") as stdout:
        base.checked([root / "oarray"], stdin=stdin, stdout=stdout, expected=None)
    control = lowered.read_bytes()
    if b"array_set(" in control or control.count(b"fn OarraySet") != 1:
        raise ValueError(f"missing update helper for {name}")
    with src.open("rb") as stdin:
        base.checked([*qemu, root / "oarray-arm64"], env=os.environ, stdin=stdin, expected=control)
    return prior.identity(control)


def preflight(work, design):
    """Check both compiler hosts and execute all distinct programs on both targets."""
    qemu = runner(selfhost.ARM, selfhost.X64)
    manifest = {"tools": tools(work, qemu), "programs": {}}
    for name, case in design["programs"].items():
        images = {}
        manifest["programs"][name] = {
            "lowered": translate(work / "C", name, case, qemu), "images": images}
        traces = [*case["traces"].values(), *prior.cases.probes(name)]
        (work / "P" / name).mkdir()
        for side in "CP":
            root = work / side
            guest = [*qemu, root / "oil-arm64"]
            for form in "LN":
                src = root / name / f"{form}-source.oil"
                if side == "P":
                    src.write_bytes((work / "C" / name / src.name).read_bytes())
                base.checked([root / "oil", "check", *base.STRICT, src])
                base.checked([*guest, "check", *base.STRICT, src], env=os.environ)
                for target in base.TARGETS:
                    image = root / name / f"{form}-{target}"
                    metadata = image.with_suffix(".map")
                    base.checked([root / "oil", "build", "--map", metadata, *base.STRICT, src,
                                  "-o", image, "--target", target])
                    data = image.read_bytes()
                    check_elf(data, target)
                    other = image.with_suffix(".guest")
                    base.checked([*guest, "build", *base.STRICT, src, "-o", other, "--target", target],
                                 env=os.environ)
                    if other.read_bytes() != data:
                        raise ValueError(f"{side}/{name}/{image.name}: compiler hosts disagree")
                    info = dict(prior.identity(data),
                                function_bytes=prior.function_bytes(data, metadata.read_bytes()))
                    if form == "L" and side == "P":
                        if data != (work / "C" / name / image.name).read_bytes() or info != images[image.name]:
                            raise ValueError(f"{name}: changed lowered control on {target}")
                        continue  # Identical lowered bytes already ran.
                    label = "L" if form == "L" else side
                    images[f"{label}-{target}"] = info
                    prefix = qemu if target == selfhost.ARM else []
                    for trace in traces:
                        base.checked([*prefix, image, *trace["args"]], env=os.environ if prefix else None,
                                     expected=trace["stdout"].encode())
    return manifest


def collect(work, study):
    design = plan(study)
    manifest = preflight(work, design)
    cpu = Path(f"/sys/devices/system/cpu/cpu{prior.CPU}")
    qemu = runner(selfhost.ARM, selfhost.X64)
    host = dict(selfhost.host(prior.CPU),
                siblings=(cpu / "topology/thread_siblings_list").read_text().strip(),
                governor=(cpu / "cpufreq/scaling_governor").read_text().strip(),
                filesystem=subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
                qemu=subprocess.check_output([*qemu, "--version"], text=True).splitlines()[0])
    report = dict(plan=design, manifest=manifest, host=host, start=prior.stamp())
    rounds = []
    serial = 0
    for row in schedule(study):
        samples = []
        for key, order in row:
            pair, job = key.split("/", 1)
            values = []
            for side in order:
                # Build the lowered form with the compiler on the other side of this pair.
                root = work / (pair[1] if side == "L" else side)
                form = "L" if side == "L" else "N"
                values.append(base.timed(root, design, job, form, serial))
                serial += 1
            samples.append([key, order, *values])
        rounds.append(dict(samples=samples, end=prior.stamp()))
    return report, rounds


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--repeat", action="store_true", help="32 fresh pairs with a different shuffle")
    args = cli.parse_args()
    if ((platform.system(), platform.machine()) != ("Linux", "x86_64")
            or prior.CPU not in os.sched_getaffinity(0)):
        cli.error(f"requires Linux x64 and logical CPU {prior.CPU}")
    os.sched_setaffinity(0, {prior.CPU})
    with tempfile.TemporaryDirectory() as tmp:
        report, rounds = collect(Path(tmp).resolve(), REPEAT if args.repeat else MAIN)
    with args.output.open("x") as out:
        out.write(json.dumps(report, indent=2, allow_nan=False)[:-2] + ',\n  "rounds": [\n')
        out.write(",\n".join("    " + json.dumps(row, separators=(",", ":")) for row in rounds))
        out.write("\n  ]\n}\n")


if __name__ == "__main__":
    main()
