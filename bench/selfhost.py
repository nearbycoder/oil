"""Time two local Oil compiler revisions on identical sources, or verify a saved run."""

import argparse
import hashlib
import io
import json
import math
import os
import platform
import random
import statistics
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVISIONS = {
    "before": "70e9eb78637c046c89f8be0638eb98d3474c93ca",
    "after": "0d989694d614b6f8d9118090115d0e5aececee8a",
}
X64, ARM = "linux-x64", "linux-arm64"
CASES = {
    "smoke": ("Smoke program", "bootstrap/smoke.oil", X64),
    "levenshtein": ("Levenshtein", "bench/levenshtein/oil/main.oil", X64),
    "compiler_x64": ("Compiler to x64", "bootstrap/oil.oil", X64),
    "compiler_arm64": ("Compiler to ARM64", "bootstrap/oil.oil", ARM),
}
JOBS = [f"{case}/{side}" for case in CASES for side in REVISIONS]
WARMUPS, RUNS, RANDOM_SEED = 2, 31, 73547


def sha(data):
    return hashlib.sha256(data).hexdigest()


def archive(dest, revision, paths):
    """Read exactly the selected local objects without touching the checkout."""
    # A source snapshot can live in a subdirectory of the same repository.
    # Archive pathspecs must still start at the root of the pinned tree.
    top = subprocess.check_output(
        ["git", "-C", ROOT, "rev-parse", "--show-toplevel"], text=True
    ).rstrip("\n")
    data = subprocess.check_output(
        [
            "git",
            "--no-replace-objects",
            "-C",
            top,
            "archive",
            "--format=tar",
            revision,
            "--",
            *sorted(paths),
        ],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    )
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for path in paths:
            entry = tar.getmember(path)
            if not entry.isfile():
                raise ValueError(f"expected a file at {revision}:{path}")
            file = dest / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(tar.extractfile(entry).read())


def prepare(work):
    metadata = {}
    manifest_path = "bootstrap/SHA256SUMS"
    for side, revision in REVISIONS.items():
        root = work / side
        paths = {manifest_path, f"bootstrap/seeds/oil-{X64}", f"bootstrap/seeds/oil-{ARM}"}
        if side == "after":
            paths.update(path for _, path, _ in CASES.values())
        archive(root, revision, paths)
        manifest = (root / manifest_path).read_bytes()
        checks = [line.split() for line in manifest.decode("ascii").splitlines() if line]
        for target in (X64, ARM):
            name = f"seeds/oil-{target}"
            file = root / "bootstrap" / name
            data = file.read_bytes()
            checksum = sha(data)
            if [digest for digest, path in checks if path == name] != [checksum]:
                raise ValueError(f"{side} {target} seed checksum mismatch")
            # Only the x64 compiler is executed. ARM64 is a reference image.
            if target == X64:
                file.chmod(0o700)
                metadata[side] = {
                    "revision": revision,
                    "sha256": checksum,
                    "bytes": len(data),
                    "manifest_sha256": sha(manifest),
                }
    return metadata


def schedule():
    rng = random.Random(RANDOM_SEED)
    return [rng.sample(JOBS, len(JOBS)) for _ in range(WARMUPS + RUNS)]


def arguments(case):
    _, source, target = CASES[case]
    return ["build", source, "-o", "image", "--target", target]


def invoke(work, case, side):
    root = work / "after"
    path = root / "image"
    cmd = [work / side / "bootstrap/seeds/oil-linux-x64", *arguments(case)]
    # Use a blocking wait. A polling timeout can add an entire millisecond
    # between pipe closure and noticing that a sub-millisecond build exited.
    start = time.perf_counter_ns()
    result = subprocess.run(
        cmd, cwd=root, env={}, stdin=subprocess.DEVNULL, capture_output=True, check=True
    )
    elapsed = (time.perf_counter_ns() - start) / 1_000_000
    if result.stdout or result.stderr or not os.access(path, os.X_OK):
        raise ValueError(f"unexpected build output from {side} on {case}")
    image = path.read_bytes()
    path.unlink()
    return elapsed, image


def builds(work, rounds):
    reference = {
        case: (work / "after" / "bootstrap" / "seeds" / f"oil-{target}").read_bytes()
        for case, (_, path, target) in CASES.items()
        if path == "bootstrap/oil.oil"
    }
    samples = {job: [] for job in JOBS}
    for order in rounds:
        for job in order:
            case, side = job.split("/")
            elapsed, image = invoke(work, case, side)
            if not image or reference.setdefault(case, image) != image:
                raise ValueError(f"non-identical executable from {job}")
            samples[job].append(elapsed)
    return samples, reference


def summary(values):
    if len(values) != WARMUPS + RUNS or any(
        type(value) not in (float, int) or not math.isfinite(value) or value <= 0
        for value in values
    ):
        raise ValueError("expected two warmups and 31 positive finite timings")
    recorded = values[WARMUPS:]
    return {
        "median_ms": statistics.median(recorded),
        "min_ms": min(recorded),
        "max_ms": max(recorded),
        "warmup_ms": values[:WARMUPS],
        "samples_ms": recorded,
    }


def host(core):
    model = next(
        line.split(":", 1)[1].strip()
        for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    return {
        "cpu": model,
        "platform": platform.platform(),
        "core": core,
        "python": platform.python_version(),
    }


def report(work, environment, compilers, samples, images):
    rows = []
    for case, (name, path, target) in CASES.items():
        source = (work / "after" / path).read_bytes()
        times = {side: summary(samples[f"{case}/{side}"]) for side in REVISIONS}
        rows.append(
            {
                "id": case,
                "name": name,
                "source": path,
                "target": target,
                "args": arguments(case),
                "input_sha256": sha(source),
                "input_bytes": len(source),
                "output_sha256": sha(images[case]),
                "output_bytes": len(images[case]),
                **times,
                "speedup": round(times["before"]["median_ms"] / times["after"]["median_ms"], 6),
            }
        )
    return {
        "schema": "oil.selfhost.v1",
        "source_revision": REVISIONS["after"],
        "environment": {
            **environment,
            "runs": RUNS,
            "warmups": WARMUPS,
            "clock": "perf_counter_ns",
            "timing": "process",
            "random_seed": RANDOM_SEED,
        },
        "compilers": compilers,
        "order": schedule(),
        "results": rows,
    }


def measure(work, core):
    compilers = prepare(work)
    previous = os.sched_getaffinity(0)
    if core not in previous:
        raise ValueError(f"CPU {core} unavailable, choose a permitted logical CPU")
    try:
        os.sched_setaffinity(0, {core})
        samples, images = builds(work, schedule())
    finally:
        os.sched_setaffinity(0, previous)
    return report(work, host(core), compilers, samples, images)


def verify(work, saved):
    """Replay all eight builds from trusted local commits and recompute the report."""
    compilers = prepare(work)
    _, images = builds(work, [JOBS])
    env = {key: saved["environment"][key] for key in ("cpu", "platform", "core", "python")}
    if (
        type(env["core"]) is not int
        or env["core"] < 0
        or any(
            not isinstance(env[key], str) or not env[key].strip()
            for key in ("cpu", "platform", "python")
        )
    ):
        raise ValueError("missing host information")
    samples = {}
    for case, row in zip(CASES, saved["results"], strict=True):
        for side in REVISIONS:
            series = row[side]
            samples[f"{case}/{side}"] = series["warmup_ms"] + series["samples_ms"]
    expected = report(work, env, compilers, samples, images)
    if json.dumps(expected, sort_keys=True, allow_nan=False) != json.dumps(
        saved, sort_keys=True, allow_nan=False
    ):
        raise ValueError("report differs from the pinned builds, schedule or recomputed statistics")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--core", type=int, default=19, help="logical CPU to pin (default 19)")
    mode.add_argument(
        "--check", type=Path, help="verify a saved report and rebuild all outputs offline"
    )
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires a Linux x64 host")
    with tempfile.TemporaryDirectory(prefix="oil-selfhost-") as tmp:
        work = Path(tmp)
        if args.check:
            verify(work, json.loads(args.check.read_text()))
        else:
            print(json.dumps(measure(work, args.core), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"self-host benchmark failed: {exc}") from exc
