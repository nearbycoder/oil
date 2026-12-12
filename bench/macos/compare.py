"""Native half of compare.sh. Run inside the freshly staged bundle."""

import json
import platform
import random
import shutil
import statistics
import subprocess
from pathlib import Path

import run
from verify import verify_sha


SEED = 20261212
WARMUPS = 3
SHA = "src/sha256.oil"
VARIANTS = ("before", "after")


def require_equal(actual, expected, label):
    if actual != expected:
        raise ValueError(f"mismatch in {label}")


def check_hello(output):
    result = subprocess.run([output], env={}, stdin=subprocess.DEVNULL,
                            capture_output=True, check=True, timeout=10)
    require_equal((result.stdout, result.stderr), (run.HELLO, b""), output.name)


def prepare(root):
    after, before = root / "after", root / "before"
    files = run.sources(after)
    if SHA not in files or (after / SHA).read_bytes() == (root / "original.oil").read_bytes():
        raise ValueError("expected a distinct SHA-256 implementation")
    shutil.copytree(after / "src", before / "src")
    shutil.copyfile(root / "original.oil", before / SHA)
    run.build(after, [before / path for path in files], before / "oil-macos")

    images = {}
    samples = {}
    for variant in VARIANTS:
        base = root / variant
        compiler = base / "oil-macos"
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", compiler], check=True)
        images[variant] = compiler.read_bytes()
        run.build(base, files, base / "self")
        require_equal((base / "self").read_bytes(), images[variant], variant)
        run.build(base, [SHA, root / "cases/sha_test.oil"], base / "digest")
        verify_sha(base, [str(base / "digest")])
        for case in ("hello", "args", "mirror", "stream", "packed-stream", "prepare", "wc"):
            paths = [root / "cases" / f"{case}.oil"]
            if case == "wc":
                paths.insert(0, root / "cases/counts.oil")
            if case == "hello":
                paths = [after / "hello.oil"]
            output = base / case
            run.build(base, paths, output)
            data = output.read_bytes()
            require_equal(data, samples.setdefault(case, data), case)
    return files, images, samples


def measure(root, rounds):
    files, images, samples = prepare(root)
    common = root / "after"
    workloads = {"fixed": [common / path for path in files],
                 "self": files, "hello": [common / "hello.oil"]}
    jobs = {f"{case}-{variant}": (case, variant) for case in workloads for variant in VARIANTS}
    rng = random.Random(SEED)
    order = [rng.sample(list(jobs), len(jobs)) for _ in range(rounds + WARMUPS)]
    times = {job: [] for job in jobs}
    for index, tasks in enumerate(order):
        for job in tasks:
            case, variant = jobs[job]
            output = root / f"{job}-{index}"
            elapsed = run.build(root / variant, workloads[case], output)
            expected = images[variant] if case == "self" else images["after"]
            if case == "hello":
                expected = samples["hello"]
                check_hello(output)
            require_equal(output.read_bytes(), expected, output.name)
            times[job].append(elapsed)
            output.unlink()

    results = {}
    for case in workloads:
        row = {}
        for variant in VARIANTS:
            raw = times[f"{case}-{variant}"]
            recorded = raw[WARMUPS:]
            row[variant] = {"median_ms": statistics.median(recorded),
                            "warmup_ms": raw[:WARMUPS], "samples_ms": recorded}
        ratio = row["after"]["median_ms"] / row["before"]["median_ms"]
        row["median_reduction_pct"] = 100 * (1 - ratio)
        row["faster_rounds"] = sum(a < b for a, b in zip(
            row["after"]["samples_ms"], row["before"]["samples_ms"]))
        results[case] = row
    return {
        "rounds": rounds, "warmups": WARMUPS, "seed": SEED, "order": order,
        "before_sha256_revision": (root / "revision").read_text().strip(),
        "before_sha256_source": run.identity((root / "before" / SHA).read_bytes()),
        "after_inputs": {path: run.identity((common / path).read_bytes())
                         for path in [*files, "hello.oil"]},
        "compilers": {name: run.identity(image) for name, image in images.items()},
        "sample_images": {name: run.identity(image) for name, image in samples.items()},
        "workloads": results,
    }


def main():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("requires a native ARM64 Python on macOS")
    report = {
        "schema": "oil.macos.sha256.v1",
        "environment": {
            "host": "macos-arm64", "macos": platform.mac_ver()[0],
            "cpu": subprocess.check_output(
                ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], text=True
            ).strip(),
            "python": platform.python_version(), "timer": "perf_counter_ns",
        },
    }
    report.update(measure(Path.cwd(), int(Path("rounds").read_text())))
    print(json.dumps(report, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
