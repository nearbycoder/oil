"""Rebuild pinned Linux programs, exercise both CPUs and time only distinct x64 images."""
import argparse
from datetime import datetime, timezone
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import tempfile
from time import perf_counter_ns

from bench import selfhost
from bench.language.run import runner
from bench.selfhost import ARM, X64
from bootstrap.tests.targets.check_elf import check_elf
from . import cases

measure = import_module("bench.agent.apple-tools.measure")
REV = "86f9d87859c7fdb1f7a2cf77bdaa4886b56a8475"
CPU = 14
STUDIES = {"base": [(64, 73561), (32, 73562)], "first": [(64, 73563)], "swap": [(64, 73564)]}
STRICT = ["--must-use", "--strict-borrows"]
READER = ["targets/macos/sha256.oil", "targets/macos/image.oil",
          *(f"tools/oaddr/{name}.oil" for name in ("map", "image", "snapshot", "stack", "json", "main"))]


def execute(command, status=0, stderr=b"", stdin=b""):
    p = subprocess.run(command, input=stdin, capture_output=True, timeout=30)
    if p.returncode != status or p.stderr != stderr:
        raise ValueError(p)
    return p.stdout


def build(compiler, sources, dest, target, issue=None, mapping=False):
    status = 2 if issue else 0
    flags = [] if issue else ["--all"]
    check = execute([*compiler, "check", "--json", *flags, *STRICT, *sources], status)
    doc = json.loads(check)
    if (doc["schema"] != "oil.check.v1" or doc["ok"] is not (issue is None)
            or doc["diagnostics"] != ([issue] if issue else [])):
        raise ValueError(doc)
    error = f"{issue['message']} {issue['byte']}\n".encode() if issue else b""
    path = dest.with_suffix(".map")
    flags = ["--map", path] if mapping else []
    command = [*compiler, "build", *STRICT, *flags, *sources, "-o", dest, "--target", target]
    if execute(command, status, error) or (issue and (dest.exists() or path.exists())):
        raise ValueError(f"unexpected compiler output from {command}")
    if not issue:
        image = dest.read_bytes()
        check_elf(image, target)
        if doc["imageBytes"] != len(image):
            raise ValueError(f"wrong check size for {dest}")
        return image


def reject(compiler, target, folder, test, marked, reason):
    prefix, suffix = marked.encode().split(b"@")
    path = folder / f"{test}.oil"
    path.write_bytes(prefix + suffix)
    issue = dict(code="discarded-result" if reason == cases.DROP else "check",
                 file=str(path), message=reason, byte=len(prefix), combinedByte=len(prefix),
                 line=1 + prefix.count(b"\n"), column=len(prefix) - prefix.rfind(b"\n"))
    build(compiler, [path], folder / test, target, issue, mapping=True)
    return issue["byte"]


def functions(reader, app):
    rows = execute([reader, "--image", app, "--functions", app.with_suffix(".map")])
    sizes = {}
    for line in rows.decode().splitlines():
        start, end, name, _ = line.split("\t")
        sizes[name] = int(end, 16) - int(start, 16)
    if len(sizes) != 3 or min(sizes.values()) <= 0:
        raise ValueError(rows)
    return sizes


def fixtures(study):
    return {key: dict(args=args, stdin=measure.identity(data), stdout=measure.identity(expected))
            for key, args, data, expected in cases.inputs(study, probes=True)}


def preflight(work, qemu, study):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("requires Linux x64 and QEMU AArch64")
    paths = ["oil.oil", "SHA256SUMS", f"seeds/oil-{X64}", f"seeds/oil-{ARM}", *READER]
    selfhost.archive(work, REV, {cases.GAUGE, *(f"bootstrap/{p}" for p in paths)})
    boot = work / "bootstrap"
    sums = (boot / "SHA256SUMS").read_text().splitlines()
    reader = work / "oaddr"
    manifest = {}
    for target, prefix in [(X64, []), (ARM, qemu)]:
        seed = boot / f"seeds/oil-{target}"
        data = seed.read_bytes()
        check_elf(data, target)
        if sums.count(f"{selfhost.sha(data)}  seeds/{seed.name}") != 1:
            raise ValueError("seed checksum mismatch")
        seed.chmod(0o700)
        oil = work / seed.name
        if build([*prefix, seed], [boot / "oil.oil"], oil, target) != data:
            raise ValueError("seed did not reproduce itself")
        compiler = [*prefix, oil]
        manifest[target] = {"compiler": measure.identity(data)}
        if target == X64:
            build(compiler, [boot / f for f in READER], reader, X64)
        for name, sources in cases.programs(work / cases.GAUGE, study):
            images = {}
            for side, source in sources.items():
                folder = work / target / name / side
                folder.mkdir(parents=True)
                path, app = folder / "main.oil", folder / "app"
                path.write_text(source)
                image = build(compiler, [path], app, target, mapping=True)
                images[side] = dict(source=measure.identity(path.read_bytes()),
                                    elf=measure.identity(image), functions=functions(reader, app))
                for job, args, stdin, expected in cases.inputs(study, probes=True):
                    if job.startswith(name + "/") and execute([*prefix, app, *args], stdin=stdin) != expected:
                        raise ValueError(f"wrong stdout for {job} from {app}")
                images[side]["rejected_at"] = {
                    test: reject(compiler, target, folder, test, marked, reason)
                    for test, marked, reason in cases.rejections(name, source)
                }
            manifest[target][name] = images
    return manifest


def schedule(pairs, seed, study):
    jobs = [job for job, *_ in cases.inputs(study)]
    for row in measure.schedule(jobs, pairs, seed):
        yield [(job, "RD" if first == "oil" else "DR") for job, first in row]


def timed(work, side, name, args, path, expected):
    app = work / X64 / name / side / "app"
    with path.open("rb") as src, tempfile.TemporaryFile(dir=work) as out:
        signal.alarm(30)
        try:
            start = perf_counter_ns()
            p = subprocess.run([app, *args], stdin=src, stdout=out, stderr=subprocess.PIPE, env={})
            elapsed = perf_counter_ns() - start
        finally:
            signal.alarm(0)
        out.seek(0)
        if p.returncode or p.stderr or out.read() != expected:
            raise ValueError(f"timed execution failed for {app}")
    return elapsed


def stamp():
    if os.sched_getaffinity(0) != {CPU}:
        raise ValueError("lost CPU affinity")
    return dict(utc=datetime.now(timezone.utc).isoformat(), load=os.getloadavg()[0], affinity=[CPU])


def collect(work, study):
    qemu = runner(ARM, X64)
    manifest = preflight(work, qemu, study)
    jobs = {}
    for job, args, data, expected in cases.inputs(study):
        name = job.split("/")[0]
        pair = manifest[X64][name]
        if pair["R"]["elf"] == pair["D"]["elf"]:
            raise ValueError(f"no distinct x64 code to time for {name}")
        path = work / job.replace("/", "-")
        path.write_bytes(data)
        jobs[job] = (name, args, path, expected)
    cpu = Path(f"/sys/devices/system/cpu/cpu{CPU}")
    host = dict(selfhost.host(CPU), siblings=(cpu / "topology/thread_siblings_list").read_text().strip(),
                governor=(cpu / "cpufreq/scaling_governor").read_text().strip(),
                filesystem=execute(["stat", "-fc", "%T", work]).decode().strip(),
                qemu=execute([*qemu, "--version"]).decode().splitlines()[0])
    batches = STUDIES[study]
    report = dict(revision=REV, flags=STRICT, host=host, fixtures=fixtures(study), manifest=manifest,
                  clock="perf_counter_ns", columns=["job", "order", "first_ns", "second_ns"],
                  warmups=measure.WARMUPS, batches=batches, start=stamp())
    rounds = []
    for batch in batches:
        for row in schedule(*batch, study):
            rounds.append([[job, order, *(timed(work, s, *jobs[job]) for s in order)]
                           for job, order in row])
    report["end"] = stamp()
    return report, rounds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--study", choices=STUDIES, default="base")
    args = parser.parse_args()
    os.sched_setaffinity(0, {CPU})
    signal.signal(signal.SIGALRM, measure.timeout)
    with tempfile.TemporaryDirectory() as tmp:
        report, rounds = collect(Path(tmp).resolve(), args.study)
    with args.output.open("x") as out:
        out.write(json.dumps(report, indent=2, allow_nan=False)[:-2] + ',\n  "rounds": [\n')
        out.write(",\n".join("    " + json.dumps(row) for row in rounds))
        out.write("\n  ]\n}\n")
