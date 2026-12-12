"""Compare compiler versions or source order on four generated Oil workloads offline."""

import argparse
import hashlib
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

if __package__:
    from .workloads import generate
else:
    from workloads import generate

ROOT = Path(__file__).resolve().parents[2]
BASELINE = "b9a0b81f89b5df0abdaed2c3818116baa0cf36b2"
MACHINES = {"linux-x64": 62, "linux-arm64": 183}
HOST = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
SIDES = ("before", "after")
SEED = 73547


def sha(data):
    return hashlib.sha256(data).hexdigest()


def baseline(path):
    return subprocess.check_output(
        [
            "git",
            "--no-replace-objects",
            "-C",
            ROOT,
            "cat-file",
            "blob",
            f"{BASELINE}:bootstrap/{path}",
        ],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    )


def compiler(work, host, side, custom):
    if custom:
        data = custom.read_bytes()
        origin = "local"
    else:
        origin = BASELINE if side == "before" else "checkout"

        def read(path):
            if side == "before":
                return baseline(path)
            return (ROOT / "bootstrap" / path).read_bytes()

        name = f"seeds/oil-{host}"
        data = read(name)
        entries = read("SHA256SUMS").decode("ascii").splitlines()
        if [h for h, path in map(str.split, entries) if path == name] != [sha(data)]:
            raise ValueError(f"{side} seed checksum mismatch")
    path = work / side
    path.write_bytes(data)
    path.chmod(0o700)
    return {"origin": origin, "sha256": sha(data), "bytes": len(data)}


def runner(target, host):
    if target == host:
        return []
    machine = "x86_64" if target == "linux-x64" else "aarch64"
    var = f"QEMU_{machine.upper()}"
    command = shutil.which(os.environ.get(var, f"qemu-{machine}"))
    if not command:
        raise ValueError(f"set {var} to a user-mode emulator to verify {target}")
    return [str(Path(command).resolve())]


def schedule(cases, rounds):
    jobs = [f"{name}/{target}/{side}" for name in cases for target in MACHINES for side in SIDES]
    rng = random.Random(SEED)
    return [rng.sample(jobs, len(jobs)) for _ in range(rounds)]


def prepare(work, cases):
    for case in cases.values():
        for inputs in (case, case.forward):
            if inputs is None:
                continue
            (work / inputs.name).mkdir()
            for path, data in inputs.files.items():
                (work / inputs.name / path).write_bytes(data)


def invoke(compiler_path, directory, case, target):
    # A blocking wait avoids adding subprocess timeout polling to short builds.
    command = [compiler_path, *case.arguments(target)]
    start = time.perf_counter_ns()
    proc = subprocess.run(
        command, cwd=directory, env={}, stdin=subprocess.DEVNULL, capture_output=True, check=False
    )
    elapsed = time.perf_counter_ns() - start
    image = directory / "image"
    if proc.returncode or proc.stdout or proc.stderr or not os.access(image, os.X_OK):
        raise ValueError(f"{compiler_path.name} {case.name} {target} build failed: {proc}")
    return elapsed, image.read_bytes()


def execute(directory, prefix, target, case, image):
    if (
        image[:6] != b"\x7fELF\x02\x01"
        or int.from_bytes(image[18:20], "little") != MACHINES[target]
    ):
        raise ValueError(f"{case.name}: expected a {target} executable")
    path = directory / "image"
    proc = subprocess.run(
        [*prefix, path],
        cwd=directory,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if (proc.returncode, proc.stdout, proc.stderr) != (0, case.stdout, b""):
        raise ValueError(f"{case.name} {target} expected {case.stdout!r}, got {proc}")


def builds(work, cases, runners, order):
    images = {}
    samples = {}
    for jobs in order:
        for job in jobs:
            name, target, side = job.split("/")
            case = cases[name]
            if side == "after" and case.forward:
                case = case.forward
            directory = work / case.name
            elapsed, image = invoke(work / side, directory, case, target)
            if job not in images:
                execute(directory, runners[target], target, case, image)
                images[job] = image
            elif image != images[job]:
                raise ValueError(f"non-deterministic executable from {job}")
            (directory / "image").unlink()
            samples.setdefault(job, []).append(elapsed)
    return samples, images


def summary(samples, image, runs, warmups):
    if len(samples) != warmups + runs or any(type(t) is not int or t <= 0 for t in samples):
        raise ValueError("expected positive integer nanoseconds for each build")
    measured = samples[warmups:]
    return {
        "output_bytes": len(image),
        "output_sha256": sha(image),
        "median_ms": statistics.median(measured) / 1e6,
        "min_ms": min(measured) / 1e6,
        "max_ms": max(measured) / 1e6,
        "warmup_ns": samples[:warmups],
        "samples_ns": measured,
    }


def report(cases, compilers, environment, samples, images, runs, warmups):
    ordering = any(case.forward for case in cases.values())
    if ordering and (
        not all(case.forward for case in cases.values()) or compilers["before"] != compilers["after"]
    ):
        raise ValueError("source order comparison requires one compiler and paired fixtures")
    rows = []
    for name, case in cases.items():
        source = b"\n".join(case.files.values())
        for target in MACHINES:
            row = {
                "id": name,
                "target": target,
                "args": case.arguments(target),
                "input_bytes": len(source),
                "input_sha256": sha(source),
                "files": len(case.files),
                "functions": source.count(b"fn "),
                "stdout": case.stdout.decode(),
            }
            if case.forward:
                row["forward_args"] = case.forward.arguments(target)
                row["forward_input_sha256"] = sha(b"\n".join(case.forward.files.values()))
            for side in SIDES:
                key = f"{name}/{target}/{side}"
                row[side] = summary(samples[key], images[key], runs, warmups)
            before, after = row["before"], row["after"]
            row["speedup"] = round(before["median_ms"] / after["median_ms"], 6)
            row["bytes_delta"] = after["output_bytes"] - before["output_bytes"]
            rows.append(row)
    return {
        "schema": "oil.order.v1" if ordering else "oil.language.v1",
        "environment": environment,
        "compilers": compilers,
        "clock": "perf_counter_ns",
        "random_seed": SEED,
        "runs": runs,
        "warmups": warmups,
        "order": schedule(cases, runs + warmups),
        "results": rows,
    }


def verify(work, cases, compilers, runners, saved, host):
    # Replay a fixed set of builds. No paths or commands come from the report.
    runs, warmups = saved["runs"], saved["warmups"]
    if (
        type(runs) is not int
        or runs < 1
        or type(warmups) is not int
        or warmups < 0
        or len(saved["order"]) != runs + warmups
    ):
        raise ValueError("invalid round counts")
    env = saved["environment"]
    if (
        set(env) != {"host", "cpu", "platform", "python", "core"}
        or env["host"] != host
        or type(env["core"]) is not int
        or env["core"] < 0
        or any(
            not isinstance(env[k], str) or not env[k].strip() for k in ("cpu", "platform", "python")
        )
    ):
        raise ValueError("missing or incompatible host details")
    samples = {}
    for row in saved["results"]:
        for side in SIDES:
            key = f"{row['id']}/{row['target']}/{side}"
            samples[key] = row[side]["warmup_ns"] + row[side]["samples_ns"]
    _, images = builds(work, cases, runners, schedule(cases, 1))
    expected = report(cases, compilers, env, samples, images, runs, warmups)
    if json.dumps(saved, sort_keys=True, allow_nan=False) != json.dumps(
        expected, sort_keys=True, allow_nan=False
    ):
        raise ValueError("report differs from replayed builds, schedule or statistics")


def measure(work, cases, compilers, runners, host, core, runs, warmups):
    previous = os.sched_getaffinity(0)
    if core is None:
        core = min(previous)
    if core not in previous:
        raise ValueError(f"CPU {core} unavailable, choose an allowed CPU with --core")
    if runs < 1 or warmups < 0:
        raise ValueError("expected at least one run and nonnegative warmups")
    cpu = next(
        (
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        platform.machine(),
    )
    env = {
        "host": host,
        "cpu": cpu,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "core": core,
    }
    try:
        os.sched_setaffinity(0, {core})
        samples, images = builds(work, cases, runners, schedule(cases, runs + warmups))
    finally:
        os.sched_setaffinity(0, previous)
    return report(cases, compilers, env, samples, images, runs, warmups)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, help="trusted host compiler instead of pinned seed")
    parser.add_argument("--after", type=Path, help="trusted host compiler instead of checkout seed")
    parser.add_argument("--runs", type=int, default=31, help="recorded rounds (default 31)")
    parser.add_argument("--warmups", type=int, default=2, help="warmup rounds (default 2)")
    parser.add_argument("--core", type=int, help="logical CPU (default first allowed)")
    parser.add_argument("--check", type=Path, help="verify a saved report with one build per job")
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--callers-first", action="store_true",
                        help="compare compiler versions with callers first on both sides")
    layout.add_argument("--compare-order", action="store_true",
                        help="compare dependencies first vs callers first using the checkout seed")
    args = parser.parse_args()
    if args.compare_order and (args.before or args.after):
        parser.error("--compare-order always uses the same checked-out compiler")
    if platform.system() != "Linux" or HOST is None:
        parser.error("requires Linux x64 or ARM64")
    runners = {target: runner(target, HOST) for target in MACHINES}
    with tempfile.TemporaryDirectory(prefix="oil-language-") as tmp:
        work = Path(tmp)
        cases = {case.name: case for case in generate()}
        if args.compare_order:
            info = compiler(work, HOST, "after", None)
            (work / "before").hardlink_to(work / "after")
            compilers = dict.fromkeys(SIDES, info)
            cases = {name: case.with_reverse_order() for name, case in cases.items()}
        else:
            compilers = {side: compiler(work, HOST, side, getattr(args, side)) for side in SIDES}
            if args.callers_first:
                cases = {name: case.with_reverse_order().forward for name, case in cases.items()}
        prepare(work, cases)
        if args.check:
            verify(work, cases, compilers, runners, json.loads(args.check.read_text()), HOST)
        else:
            result = measure(
                work, cases, compilers, runners, HOST, args.core, args.runs, args.warmups
            )
            print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"language benchmark failed: {exc}") from exc
