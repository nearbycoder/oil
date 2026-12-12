"""Exercise real locked oproject invocations against independent project and ELF oracles."""

import argparse
import contextlib
import json
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from bench import gaps, selfhost
from bench.selfhost import ARM, X64, sha
from . import projects

PIN = "9081eeba7209ac5de2ce74989ffc85cea5987fde"
SCHEMA = "oil.project-graph.v1"
CPU, WARMUPS, ROUNDS, SHUFFLE = 12, 2, 15, 73547
NAMES = ("diamond", "protocol")
JOBS = ("check", X64, "full", *projects.TESTS, ARM)
SEED = Path("bootstrap/seeds/oil-linux-x64")
DRIVER = Path("bootstrap/tools/oproject/oproject")
PACK = Path("bootstrap/tools/opack/build.sh")
APP = Path("app")
IMAGE = Path("image")
ENV = {"PATH": os.defpath, "LC_ALL": "C"}


def equal(got, expected, label):
    if got != expected:
        if isinstance(got, bytes):
            got, expected = sha(got), sha(expected)
        raise ValueError(label, got, expected)


def execute(args, status=0, cwd=None, env=ENV):
    p = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    equal((p.returncode, p.stderr), (status, b""), (args, p.stdout[:500]))
    return p.stdout


def prepare():
    paths = {str(DRIVER), str(PACK), str(SEED), "bootstrap/SHA256SUMS",
             "bootstrap/tools/oproject/cache.sh", "bootstrap/targets/macos/sha256.oil", "bootstrap/lib/ascii.oil"}
    for folder, names in [
        ("bootstrap/tools/opack", "manifest order imports main"),
        ("bootstrap/tools/oindex", "scan declarations buffer"),
        ("bootstrap/tools/oproject", "baseline suite"),
        ("bootstrap/lib/json", "strings parse navigation values"),
        (projects.DIAMOND, "main inspect reading limits lower upper sample window"),
        (projects.PROTOCOL, "units frame checksum main"),
    ]:
        paths.update(f"{folder}/{name}.oil" for name in names.split())
    selfhost.archive(Path.cwd(), PIN, paths)
    for file in (DRIVER, PACK, SEED):
        file.chmod(0o700)
    digest = sha(SEED.read_bytes())
    if f"{digest}  seeds/{SEED.name}" not in Path("bootstrap/SHA256SUMS").read_text().splitlines():
        raise ValueError("pinned x64 seed digest mismatch")
    ENV["TMPDIR"] = str(Path.cwd())
    execute([PACK, "opack", X64])
    APP.mkdir()
    return dict(pin=PIN, seed=digest, driver=sha(DRIVER.read_bytes()), opack=sha(Path("opack").read_bytes()))


def compile_image(folder, files, target=X64):
    equal(execute([SEED.resolve(), "build", *files, "-o", "ref", "--target", target], cwd=folder),
          b"", "direct build")
    image = (folder / "ref").read_bytes()
    (folder / "ref").unlink()
    return image


def run_image(target, expected):
    if target == ARM:
        out = execute([os.environ["QEMU_AARCH64"], IMAGE], env={"LD_LIBRARY_PATH": os.getenv("LD_LIBRARY_PATH", "")})
    else:
        out = execute(["./image"])
    equal(out, expected.encode(), f"{target} stdout")


def describe(image):
    return dict(bytes=len(image), sha256=sha(image))


class Case:
    """Expectations before any oproject cache lookup. Paths are relative to the scratch directory."""

    def __init__(self, name, edit):
        self.name, self.edit = name, edit
        self.inputs, graph, self.stdout = projects.project(name, edit)
        self.folder = Path(name) / edit
        self.folder.mkdir(parents=True)
        self.cold = self.folder / "cache"
        for path, data in self.inputs.items():
            (self.folder / path).write_bytes(data)
        self.lock = "".join(f"{sha(data)}  {path}\n" for path, data in self.inputs.items()).encode()
        equal(execute([DRIVER, "lock", self.folder]), self.lock, "lock")
        (self.folder / "Oil.lock").write_bytes(self.lock)
        equal(json.loads(execute(["./opack", "graph-locked", self.folder])), graph, "locked graph")
        self.paths = list(self.inputs)[1:]
        self.valid = not edit.startswith("bad-")
        self.checked = execute([SEED.resolve(), "check", "--json", *self.paths],
                               0 if self.valid else 2, cwd=self.folder)
        self.check = json.loads(self.checked)
        self.images, self.suites, self.focus = {}, {}, {}
        self.record = dict(lock_sha256=sha(self.lock), check=self.check, cache={})
        if edit == "base":
            self.record["graph"] = graph
        if not self.valid:
            error = projects.rejection(self.inputs, name, edit)
            equal(self.check, dict(schema="oil.check.v1", ok=False, diagnostics=[error]), "direct diagnostic")
            return

        size = sum(len(self.inputs[p]) + 1 for p in self.paths) - 1
        equal((self.check["ok"], self.check["sourceBytes"], self.check["reused"], self.check["diagnostics"]),
              (True, size, 0, []), "direct check")
        for target in (X64, ARM):
            self.images[target] = compile_image(self.folder, self.paths, target)
        equal(len(self.images[X64]), self.check["imageBytes"], "host image size")

        # Generate test executables independently. The full program keeps all
        # modules, each focused one includes only the known live declarations.
        main = self.inputs["main.oil"].decode()
        start = main.index("fn main")
        stop = main.index("\n}", start) + 2
        file = self.folder / "main.oil"
        file.write_text(main[:start] + projects.entry(projects.TESTS) + main[stop:])
        self.images["full"] = compile_image(self.folder, self.paths)
        file.write_bytes(self.inputs["main.oil"])
        for branch in projects.TESTS:
            data = projects.focused(self.inputs, name, branch).encode()
            (self.folder / "standalone.oil").write_bytes(data)
            self.images[branch] = compile_image(self.folder, ["standalone.oil"])
            self.focus[branch] = sha(self.inputs["Oil.pack"] + b"\0" + data)
        for job in ("full", *projects.TESTS):
            self.suites[job] = projects.suite(self.inputs, edit, job)
        self.record.update(stdout=self.stdout, images={j: describe(b) for j, b in self.images.items()},
                           suite=self.suites["full"], focused_inputs=self.focus)

    def install(self, lock=True):
        for dest in APP.glob("*.oil"):
            if dest.name not in self.inputs:
                dest.unlink()
        for path, data in self.inputs.items():
            dest = APP / path
            if not dest.exists() or dest.read_bytes() != data:
                dest.write_bytes(data)
        if lock:
            (APP / "Oil.lock").write_bytes(self.lock)

    def expected(self, job):
        build = job in (X64, ARM)
        command = "build" if build else "check" if job == "check" else "test"
        report = dict(schema="oil.project.v1", command=command, locked=True, target=job if build else X64,
                      ok=self.valid, stage=command if self.valid else "check")
        if self.valid and command == "test":
            report.update(suite=self.suites[job], ok=self.suites[job]["ok"])
        else:
            report.update(checkTarget=X64, check=self.check)
        if not self.valid:
            report["message"] = "compiler rejected project"
        elif build:
            report["artifact"] = describe(self.images[job])
        return report


class Keys:
    """Check both directions. Absolute tool paths make raw key text scratch-specific."""

    def __init__(self):
        self.keys = {}
        self.owners = {}

    def bind(self, identity, key):
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("malformed cache key", key)
        equal(self.keys.setdefault(identity, key), key, "same input, different key")
        equal(self.owners.setdefault(key, identity), identity, "stale key alias")


def check_entry(folder, key, payload):
    digest = sha(key.encode() + b"\n" + payload)
    equal((folder / key).read_bytes(), digest.encode() + b"\n" + payload, f"stale {key}")


def validate_cache(case, job, directory, info, phase, keys, base):
    folder = directory / "oproject-v1"
    key = info["key"]
    keys.bind(("snapshot", job, sha(case.lock)), key)
    hit = case.valid and phase in ("warm", "repeat", "reverted")
    wanted = dict(key=key, hit=hit)
    if case.valid:
        image = case.images[job] if job in (X64, ARM, "full") else b""
        check_entry(folder, key, case.checked + image)
        if job in projects.TESTS:
            runner = info["runner"]["key"]
            keys.bind(("runner", job, case.focus[job]), runner)
            reused = hit or (phase == "changed" and case.focus[job] == base.focus[job])
            wanted["runner"] = dict(key=runner, hit=reused)
            check_entry(folder, runner, case.images[job])
    elif (folder / key).exists():
        raise ValueError("cached a rejection", job, case.edit)
    equal(info, wanted, (case.name, case.edit, job, phase))
    return [info["hit"]] + ([info["runner"]["hit"]] if "runner" in info else [])


def invoke(case, job, phase, cache, keys, base, timed=False):
    expected = case.expected(job)
    args = [DRIVER, expected["command"], APP]
    if job in (X64, ARM):
        args.extend(["-o", IMAGE, "--target", job])
    elif job in projects.TESTS:
        args.extend(["--only", "test_" + job])
    if cache:
        args.extend(["--cache-dir", cache])
    if timed and (job == ARM or os.sched_getaffinity(0) != {CPU}):
        raise ValueError("timed commands require x64 on CPU 12")
    start = time.perf_counter_ns() if timed else 0
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, env=ENV, timeout=None if timed else 60)
    elapsed = time.perf_counter_ns() - start if timed else None
    report = json.loads(p.stdout)
    info = report.pop("cache") if cache else None
    label = (case.name, case.edit, job, phase)
    status = 2 if not case.valid else 0 if expected["ok"] else 1
    equal((p.returncode, p.stderr, report), (status, b"", expected), label)
    if case.valid and job in (X64, ARM):
        equal(IMAGE.read_bytes(), case.images[job], label)
        run_image(job, case.stdout)
        IMAGE.unlink()
    elif os.path.lexists(IMAGE):
        raise ValueError("unexpected executable", label)
    if cache:
        hits = validate_cache(case, job, cache, info, phase, keys, base)
        if not timed:
            case.record["cache"].setdefault(phase, {})[job] = hits
    return elapsed


def stale_lock(case, base, cache):
    # Hold the old lock for one lookup against the previously populated cache.
    changed, = [p for p in case.inputs if case.inputs[p] != base.inputs[p]]
    case.install(lock=False)
    raw = execute([DRIVER, "test", APP, "--only", "test_api", "--cache-dir", cache], 2)
    expected = dict(schema="oil.project.v1", command="test", locked=True, target=X64, ok=False,
                    stage="pack", message=f"opack: Oil.lock mismatch: {changed}")
    equal(json.loads(raw), expected, "stale lock")
    case.record["stale_lock"] = expected["message"]


def controls(base, changed, keys):
    # Feed the verifier a successful *old* compilation for the new constant.
    # No cache file is modified. These must fail even if hit flags look right.
    cases = {}
    for job in (X64, ARM, "api", "local"):
        if base.images[job] == changed.images[job]:
            raise ValueError("expected different emitted code", job)
        identity = ("runner", job, base.focus[job]) if job in projects.TESTS else ("snapshot", job, sha(base.lock))
        key = keys.keys[identity]
        body = changed.images[job]
        if job in (X64, ARM):
            body = changed.checked + body
        try:
            check_entry(base.cold / "oproject-v1", key, body)
        except ValueError:
            cases[job] = "stale bytes detected"
        else:
            raise ValueError("insensitive image control", job)
    return cases


def audit(keys):
    all_cases = {}
    for name in NAMES:
        cases = all_cases[name] = {}
        for edit in projects.EDITS:
            case = cases[edit] = Case(name, edit)
            base = cases["base"]
            history = case.folder / "history"
            if case != base:
                shutil.copytree(base.cold, history)
                stale_lock(case, base, history)
            case.install()
            for job in JOBS:
                invoke(case, job, "clean", None, keys, base)
                invoke(case, job, "cold", case.cold, keys, base)
                invoke(case, job, "warm", case.cold, keys, base)
                if case != base:
                    invoke(case, job, "changed", history, keys, base)
                    invoke(case, job, "repeat", history, keys, base)
            if case != base:
                base.install()
                for job in JOBS:
                    invoke(base, job, "reverted", history, keys, base)
                case.record["cache"]["reverted"] = base.record["cache"].pop("reverted")
        base.record["controls"] = controls(base, cases["constant"], keys)
    return all_cases


def design():
    jobs = {}
    for name in NAMES:
        for edit in projects.TIMED:
            for job in JOBS:
                if job != ARM:
                    phases = ["clean", "cold", "warm"]
                    if edit != "base":
                        phases += ["changed", "reverted"]
                    jobs[f"{name}/{edit}/{job}"] = {phase: [] for phase in phases}
    return jobs


def measure(cases, keys):
    samples = design()
    rng = random.Random(SHUFFLE)
    for iteration in range(WARMUPS + ROUNDS):
        jobs = list(samples)
        rng.shuffle(jobs)
        for key in jobs:
            name, edit, job = key.split("/")
            case, base = cases[name][edit], cases[name]["base"]
            phases = list(samples[key])
            rng.shuffle(phases)
            for phase in phases:
                # Independent preparations allow shuffling even the first
                # request after each edit. No prefill or copying is timed.
                current = base if phase == "reverted" else case
                current.install()
                with tempfile.TemporaryDirectory() as scratch:
                    cache = None if phase == "clean" else Path(scratch)
                    prior = {"changed": base.cold, "warm": case.cold, "reverted": case.folder / "history"}
                    if phase in prior:
                        shutil.copytree(prior[phase], cache, dirs_exist_ok=True)
                    elapsed = invoke(current, job, phase, cache, keys, base, timed=True)
                if iteration >= WARMUPS:
                    samples[key][phase].append(elapsed)
    return samples


def summarize(samples):
    expected = design()
    equal(samples.keys(), expected.keys(), "jobs")
    summary = {}
    for key, phases in samples.items():
        equal(phases.keys(), expected[key].keys(), "phases")
        medians, paired = {}, {}
        for phase, values in phases.items():
            if (not isinstance(values, list) or len(values) != ROUNDS or
                    any(type(v) is not int or v <= 0 for v in values)):
                raise ValueError("invalid samples", key, phase)
            medians[phase] = statistics.median(values) / 1e6
            if phase in ("changed", "warm"):
                # Reuse the suite sign-test calculation in integer ns before conversion.
                result = gaps.paired_wall([[v] for v in values], [[v] for v in phases["clean"]])
                result["median_ms"] /= 1e6
                result["interval_95_ms"] = [v / 1e6 for v in result["interval_95_ms"]]
                paired[phase] = result
        summary[key] = dict(median_ms=medians, paired_vs_clean=paired)
    return summary


def environment():
    cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    return dict(cpu=cpu, platform=platform.platform(), python=platform.python_version(),
                filesystem=execute(["stat", "-f", "-c", "%T", "."]).decode().strip(),
                bash=execute(["bash", "--version"]).decode().splitlines()[0],
                qemu=execute([os.environ["QEMU_AARCH64"], "--version"], env=os.environ).decode().splitlines()[0])


def sample_digest(samples):
    return sha(json.dumps(samples, sort_keys=True, separators=(",", ":")).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, help="repeat correctness checks and recompute saved statistics")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64" or not os.getenv("QEMU_AARCH64"):
        parser.error("requires Linux x64 and QEMU_AARCH64 for untimed ARM64 execution")
    saved = json.loads(args.verify.read_text()) if args.verify else None
    if not args.verify:
        os.sched_setaffinity(0, {CPU})
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
        metadata = dict(prepare(), cpu=CPU, rounds=ROUNDS, warmups=WARMUPS, shuffle=SHUFFLE)
        keys = Keys()
        cases = audit(keys)
        evidence = {name: {edit: c.record for edit, c in group.items()} for name, group in cases.items()}
        if args.verify:
            equal(saved["schema"], SCHEMA, "schema")
            equal(saved["study"], metadata, "pinned inputs and design")
            equal(saved["audit"].keys(), evidence.keys(), "projects")
            for name in NAMES:
                equal(saved["audit"][name].keys(), evidence[name].keys(), "edits")
                for edit in projects.EDITS:
                    equal(saved["audit"][name][edit], evidence[name][edit], (name, edit))
            equal(saved["samples_sha256"], sample_digest(saved["samples_ns"]), "samples")
            equal(saved["summary"], summarize(saved["samples_ns"]), "statistics")
            print(f"Verified {len(keys.keys)} key identities, {len(design())} jobs and all saved statistics.")
        else:
            host = environment()
            samples = measure(cases, keys)
            data = dict(schema=SCHEMA, study=metadata, environment=host, audit=evidence,
                        samples_ns=samples, samples_sha256=sample_digest(samples), summary=summarize(samples))
            print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
