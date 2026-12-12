"""Time native Oil builds on Apple silicon and verify every emitted executable."""

import argparse
import hashlib
import json
import os
import platform
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


SEED = 73547
WARMUPS = 2
HELLO = b"Oil on Apple silicon\nAnswer 42\n"
DEFAULT_SOURCES = [
    f"src/{name}.oil" for name in
    ("before", "literals", "after", "sha256", "image", "stat", "redirect", "runtime", "macho")
]


def sources(root):
    manifest = root / "sources.txt"
    files = manifest.read_text(encoding="utf-8").splitlines() if manifest.exists() else DEFAULT_SOURCES
    if not files or len(set(files)) != len(files):
        raise ValueError("expected a nonempty, ordered list of unique compiler source paths")
    for name in files:
        path = Path(name)
        if (name.startswith("-") or name != path.as_posix() or path.suffix != ".oil"
                or ".." in path.parts or path.is_absolute() or root not in (root / path).resolve().parents):
            raise ValueError(f"invalid source path in sources.txt: {name!r}")
    return files


def identity(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def build(root, inputs, output):
    command = [root / "oil-macos", "build", *inputs, "-o", output]
    # A blocking wait avoids timeout polling on the shortest jobs.
    start = time.perf_counter_ns()
    process = subprocess.run(command, cwd=root, env={}, stdin=subprocess.DEVNULL,
                             capture_output=True, check=True)
    elapsed = time.perf_counter_ns() - start
    if process.stdout or process.stderr or not os.access(output, os.X_OK):
        raise ValueError(f"unexpected compiler output for {output.name}")
    return elapsed / 1_000_000


def measure(root, rounds):
    root = root.resolve()
    jobs = {"hello": ["hello.oil"], "compiler": sources(root)}
    inputs = {name: identity((root / name).read_bytes()) for paths in jobs.values() for name in paths}
    images = {"compiler": (root / "oil-macos").read_bytes()}
    samples = {name: [] for name in jobs}
    rng = random.Random(SEED)
    order = [rng.sample(list(jobs), len(jobs)) for _ in range(rounds + WARMUPS)]
    with tempfile.TemporaryDirectory(prefix="oil-macos-") as tmp:
        for index, tasks in enumerate(order):
            for name in tasks:
                output = Path(tmp) / f"{name}-{index}"
                elapsed = build(root, jobs[name], output)
                image = output.read_bytes()
                if not image or image != images.setdefault(name, image):
                    raise ValueError(f"{name} image differs from its reference in round {index + 1}")
                if name == "hello":
                    result = subprocess.run([output], cwd=tmp, env={}, stdin=subprocess.DEVNULL,
                                            capture_output=True, check=True, timeout=10)
                    if result.stdout != HELLO or result.stderr:
                        raise ValueError(f"hello output mismatch in round {index + 1}")
                samples[name].append(elapsed)

    results = {}
    for name, paths in jobs.items():
        recorded = samples[name][WARMUPS:]
        results[name] = {
            "sources": paths,
            "input_bytes": sum(inputs[path]["bytes"] for path in paths),
            "output": identity(images[name]),
            "warmup_ms": samples[name][:WARMUPS],
            "samples_ms": recorded,
            "median_ms": statistics.median(recorded),
            "min_ms": min(recorded),
            "max_ms": max(recorded),
        }
    return {
        "rounds": rounds, "warmups": WARMUPS, "seed": SEED, "order": order,
        "inputs": inputs, "workloads": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="trusted native compiler bundle")
    parser.add_argument("--rounds", type=int, default=31, help="measured rounds (default 31)")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.error("requires a native ARM64 Python on macOS")
    with (args.root / "oil-macos").open("rb") as file:
        if file.read(8) != bytes.fromhex("cffaedfe0c000001"):
            parser.error("expected an ARM64 Mach-O compiler")
    environment = {
        "host": "macos-arm64",
        "macos": platform.mac_ver()[0],
        "cpu": subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], text=True
        ).strip(),
        "python": platform.python_version(),
        "timer": "perf_counter_ns",
    }
    report = {"schema": "oil.macos.compile.v1", "environment": environment}
    report.update(measure(args.root, args.rounds))
    print(json.dumps(report, allow_nan=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(f"macOS compiler benchmark failed: {error}") from error
