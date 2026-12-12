"""Reproduce the two bddicken/languages Levenshtein workloads on one Linux CPU."""

import argparse
import hashlib
import io
import json
import math
import os
import platform
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
UPSTREAM = "https://github.com/bddicken/languages"
COMMIT = "48fce55eef1aab3d88cbc969ae0824d6fca31fcc"
SCHEMA = "oil.levenshtein.v1"
INPUTS = {
    "legacy": (
        "input.txt",
        "41052e433aec67a35420b3d2ad6d68a84d7527f3c3cd8426cc7fed9cb14efbeb",
        88,
        7656,
        455965030,
        7,
    ),
    "modern": (
        "levenshtein-words.txt",
        "d56994d755a1c7f7e89a6a35994c58b448ea664e822fb8c81b30d7a7a34967cb",
        72,
        2556,
        44238515,
        554324,
    ),
}
NAMES = {
    "oil": "Oil",
    "c": "C",
    "cpp": "C++",
    "rust": "Rust",
    "zig": "Zig",
    "go": "Go",
    "node": "Node",
    "deno": "Deno",
    "bun": "Bun",
    "bun_compiled": "Bun Compiled",
    "luajit": "LuaJIT",
    "python": "Python",
    "blood": "Blood",
    "objc": "Objective-C",
    "swift": "Swift",
    "php": "PHP",
    "php_jit": "PHP JIT",
    "ruby": "Ruby",
}
ALGORITHM = "Wagner–Fischer, two rows, shorter columns"
PACKED = "Wagner–Fischer, six packed 10-bit lanes, two bands with scalar fallback"
BLOOD = "No verifiable compiler or Levenshtein executable in the public Blood release index."


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def workload(suite):
    path, sha, count, pairs, cells, checksum = INPUTS[suite]
    return {
        "input": path,
        "sha256": sha,
        "words": count,
        "pairs": pairs,
        "cells": cells,
        "checksum": checksum,
        "reduction": "minimum" if suite == "legacy" else "sum",
        "pairing": "i != j" if suite == "legacy" else "i < j",
    }


def read_input(folder, suite):
    spec = workload(suite)
    path = folder / spec["input"]
    if digest(path) != spec["sha256"]:
        raise ValueError("input hash mismatch")
    text = path.read_text(encoding="ascii")
    words = text.split() if suite == "legacy" else text.splitlines()
    cells = sum(len(a) * len(b) for i, a in enumerate(words) for b in words[i + 1 :]) * (
        2 if suite == "legacy" else 1
    )
    if len(words) != spec["words"] or cells != spec["cells"]:
        raise ValueError("workload shape mismatch")
    return words


def execute(command, folder):
    start = time.perf_counter_ns()
    run = subprocess.run(
        command, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=240, check=True
    )
    return run.stdout, (time.perf_counter_ns() - start) / 1e6


def timed(command, folder, suite, words, identity):
    spec = workload(suite)
    if suite == "legacy":
        output, elapsed = execute([*command, *words], folder)
        expected = f"times: {spec['pairs']}\nmin_distance: {spec['checksum']}\n".encode()
        if output != expected:
            raise ValueError(f"{identity} did not match both legacy output lines: {output[:120]!r}")
    else:
        direct = identity in {"oil", "go", "node", "deno", "bun"}
        args = [] if direct else ["1", "0"]
        output, _ = execute([*command, *args, spec["input"]], folder)
        if direct:
            checksum, ns = map(int, output.split())
            elapsed = ns / 1e6
        else:
            mean, sd, minimum, maximum, runs, value = output.decode("ascii").strip().split(",")
            elapsed = float(mean)
            checksum = int(value)
            if (
                int(runs) != 1
                or float(sd) != 0
                or float(minimum) != elapsed
                or float(maximum) != elapsed
            ):
                raise ValueError(f"{identity} did not report one kernel sample")
        if checksum != spec["checksum"]:
            raise ValueError(f"{identity} modern checksum mismatch")
    if not math.isfinite(elapsed) or elapsed <= 0:
        raise ValueError("invalid timing")
    return elapsed


def collect(folder, suite, words, identity, command, version, artifact, runs, warmups, build):
    print(
        f"{suite} {identity}: {warmups} warmups + {runs} observations", file=sys.stderr, flush=True
    )
    if suite == "legacy":
        probe, _ = execute([*command, "kitten", "sitting", "test"], folder)
        if probe != b"times: 6\nmin_distance: 3\n":
            raise ValueError(f"{identity} failed the independent probe")
    samples = [timed(command, folder, suite, words, identity) for _ in range(warmups + runs)]
    kept = samples[warmups:]
    return {
        "id": identity,
        "name": NAMES[identity],
        "version": version,
        "algorithm": PACKED if identity == "oil" else ALGORITHM,
        "command": command,
        "build": build,
        "artifact_sha256": digest(folder / artifact),
        "checksum": workload(suite)["checksum"],
        "samples_ms": kept,
        "warmup_ms": samples[:warmups],
        "median_ms": statistics.median(kept),
        "min_ms": min(kept),
        "max_ms": max(kept),
    }


def checkout(work, source):
    """Read pinned Git objects, never a caller's working copy or branch tip."""
    if source is None:
        source = work / "upstream"
        subprocess.run(["git", "init", "--quiet", source], check=True)
        subprocess.run(
            ["git", "-C", source, "fetch", "--depth=1", UPSTREAM + ".git", COMMIT], check=True
        )
    dest = work / "sources"
    dest.mkdir()
    git = ["git", "--no-replace-objects", "-C", source]
    paths = ["levenshtein", "lib/c", "lib/cpp", "lib/rust", "lib/zig"]
    archive = subprocess.check_output([*git, "archive", "--format=tar", COMMIT, "--", *paths])
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(dest, filter="data")
    folder = dest / "levenshtein"
    shutil.copyfile(HERE / "rust.lock", folder / "rust/Cargo.lock")
    return folder


def adapters(folder):
    # These two upstream kernels only have legacy drivers. Retain the original
    # distance functions verbatim and replace just the input and pairs loop.
    js = (folder / "js/code.js").read_text()
    before, marker, _ = js.partition("/**\n* Main function")
    if not marker:
        raise ValueError("JS distance function boundary changed")
    (folder / "js/kernel.cjs").write_text(before + (HERE / "kernel.js.inc").read_text())
    go = (folder / "go/code.go").read_text()
    before, marker, _ = go.partition("func main()")
    if not marker:
        raise ValueError("Go distance function boundary changed")
    before = before.replace("import (", 'import (\n\t"time"\n\t"strings"', 1)
    (folder / "go/kernel.go").write_text(before + (HERE / "kernel.go.inc").read_text())


def recipes(suite):
    legacy = suite == "legacy"
    key = "code" if legacy else "run"
    js = "js/code.js" if legacy else "js/kernel.cjs"
    c = (
        ["gcc -O3 c/legacy/code.c -o c/code"]
        if legacy
        else [
            "gcc -O3 -I../lib/c -c ../lib/c/benchmark.c -o c/benchmark.o",
            "gcc -O3 -I../lib/c c/benchmark.o c/levenshtein.c c/run.c -o c/run -lm",
        ]
    )
    cpp = (
        ["g++ -std=c++23 -march=native -O3 -Ofast -o cpp/code cpp/code.cpp"]
        if legacy
        else ["g++ -march=native -std=c++23 -O3 -Ofast -I../lib/cpp cpp/run.cpp -o cpp/run"]
    )
    zig = (
        ["zig build-exe -O ReleaseFast -femit-bin=zig/code zig/code.zig"]
        if legacy
        else [
            "zig build --build-file zig/build.zig --prefix {cwd}/zig/zig-out --cache-dir {cwd}/zig/.zig-cache --release=fast"
        ]
    )
    result = {
        "c": ("gcc --version", c, f"./c/{key}"),
        "cpp": ("g++ --version", cpp, f"./cpp/{key}"),
        "rust": (
            "rustc --version",
            ["cargo build --manifest-path rust/Cargo.toml --locked --release"],
            f"./rust/target/release/{key}",
        ),
        "zig": ("zig version", zig, "./zig/code" if legacy else "./zig/zig-out/bin/run"),
        "go": (
            "go version",
            ['go build -ldflags "-s -w" -o go/code go/' + ("code.go" if legacy else "kernel.go")],
            "./go/code",
        ),
        "node": ("node --version", [], "node " + js),
        "deno": (
            "deno --version",
            [],
            ("deno run " if legacy else "deno run --allow-read=levenshtein-words.txt ") + js,
        ),
        "bun": ("bun --version", [], "bun " + js),
    }
    if legacy:
        result.update(
            {
                "bun_compiled": (
                    "bun --version",
                    ["bun build --bytecode --compile js/code.js --outfile js/bun"],
                    "./js/bun",
                ),
                "luajit": ("luajit -v", ["luajit -b lua/code.lua lua/code"], "luajit lua/code"),
                "python": ("python3.12 --version", [], "python3.12 py/code.py"),
                "php": ("php --version", [], "php php/code.php"),
                "php_jit": (
                    "php --version",
                    [],
                    "php -dopcache.enable_cli=1 -dopcache.jit=on -dopcache.jit_buffer_size=64M php/code.php",
                ),
                "ruby": ("ruby --version", [], "ruby ruby/code.rb"),
                "swift": (
                    "swiftc --version",
                    [
                        "swiftc -O -parse-as-library -Xcc -funroll-loops -Xcc -march=native -Xcc -ftree-vectorize -Xcc -ffast-math swift/legacy/code.swift -o swift/code"
                    ],
                    "./swift/code",
                ),
            }
        )
    return result


def oil_image(folder):
    seed = ROOT / "bootstrap/seeds/oil-linux-x64"
    expected = [
        line.split()[0]
        for line in (ROOT / "bootstrap/SHA256SUMS").read_text().splitlines()
        if line.split()[-1] == "seeds/oil-linux-x64"
    ]
    blob = folder / "seed"
    shutil.copyfile(seed, blob)
    if [digest(blob)] != expected:
        raise ValueError("Oil seed SHA-256 mismatch")
    blob.chmod(0o700)
    shutil.copyfile(HERE / "oil/main.oil", folder / "main.oil")
    return (
        f"Oil linux-x64 seed {expected[0][:12]}",
        ["./seed build main.oil -o oilbench"],
        "./oilbench",
    )


def build(folder, identity, recipe):
    if identity == "oil":
        version, steps, program = oil_image(folder)
    else:
        version_cmd, steps, program = recipe
        version = subprocess.check_output(
            shlex.split(version_cmd), cwd=folder, text=True, stderr=subprocess.STDOUT, timeout=15
        ).splitlines()[0]
    for step in steps:
        subprocess.run(
            [arg.replace("{cwd}", str(folder)) for arg in shlex.split(step)],
            cwd=folder,
            check=True,
            stdout=sys.stderr,
            timeout=300,
        )
    return version, steps, shlex.split(program)


def machine(core, runs, warmups, suite):
    model = next(
        line.split(":", 1)[1].strip()
        for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    return {
        "cpu": model,
        "platform": platform.platform(),
        "core": core,
        "runs": runs,
        "warmups": warmups,
        "timing": "process" if suite == "legacy" else "kernel",
        "clock": "perf_counter_ns" if suite == "legacy" else "per-language in-process clock",
        "runner": platform.python_version(),
    }


def participants(suite):
    exclusions = [{"id": "blood", "name": "Blood", "reason": BLOOD}]
    if suite == "legacy":
        exclusions.append(
            {
                "id": "objc",
                "name": "Objective-C",
                "reason": "The upstream Foundation build targets macOS.",
            }
        )
    selected = {"oil": None}
    for identity, recipe in recipes(suite).items():
        exe = recipe[0].split()[0]
        if shutil.which(exe):
            selected[identity] = recipe
        else:
            exclusions.append(
                {
                    "id": identity,
                    "name": NAMES[identity],
                    "reason": f"{exe} unavailable on the measurement host.",
                }
            )
    return selected, exclusions


def source(suite):
    files = ["rust.lock"]
    if suite == "modern":
        files += ["kernel.go.inc", "kernel.js.inc"]
    return {
        "url": f"{UPSTREAM}/tree/{COMMIT}/levenshtein",
        "commit": COMMIT,
        "support_sha256": {name: digest(HERE / name) for name in files},
    }


def assemble(suite, core, runs, warmups, results, excluded):
    report = {
        "schema": SCHEMA,
        "suite": suite,
        "source": source(suite),
        "workload": workload(suite),
        "environment": machine(core, runs, warmups, suite),
        "results": results,
        "excluded": excluded,
    }
    validate(report)
    return report


def sample(folder, suite, identity, item, runs, warmups):
    version, steps, command = item
    row = collect(
        folder,
        suite,
        read_input(folder, suite),
        identity,
        command,
        version,
        command[-1],
        runs,
        warmups,
        steps,
    )
    if identity == "oil":
        row["seed_sha256"] = digest(folder / "seed")
        row["source_sha256"] = digest(folder / "main.oil")
    return row


def run(folder, suite, core, runs, warmups):
    read_input(folder, suite)
    if suite == "modern":
        adapters(folder)
    selected, excluded = participants(suite)
    prepared = {key: build(folder, key, recipe) for key, recipe in selected.items()}
    original = os.sched_getaffinity(0)
    try:
        os.sched_setaffinity(0, {core})
        results = [
            sample(folder, suite, key, item, runs, warmups) for key, item in prepared.items()
        ]
    finally:
        os.sched_setaffinity(0, original)
    return assemble(suite, core, runs, warmups, results, excluded)


def validate(report):
    """Validate the evidence offline. Re-running the program is a separate operation."""
    suite = report["suite"]
    if report["schema"] != SCHEMA or suite not in INPUTS or report["source"] != source(suite):
        raise ValueError("incompatible source or harness inputs")
    if report["workload"] != workload(suite):
        raise ValueError("wrong fixture, scope or expected output")
    env = report["environment"]
    if env["timing"] != ("process" if suite == "legacy" else "kernel"):
        raise ValueError("mixed timing scopes")
    if any(
        type(env[k]) is not int or env[k] < low
        for k, low in (("runs", 1), ("warmups", 0), ("core", 0))
    ):
        raise ValueError("invalid run settings")
    if not env["cpu"] or not env["platform"]:
        raise ValueError("missing environment")
    metadata = recipes(suite)
    required = {*metadata, "oil", "blood"}
    if suite == "legacy":
        required.add("objc")
    rows = report["results"]
    excluded = report["excluded"]
    keys = [row["id"] for row in [*rows, *excluded]]
    measured = {row["id"] for row in rows}
    if (
        set(keys) != required
        or len(set(keys)) != len(keys)
        or "oil" not in measured
        or len(measured) < 2
        or measured - {"oil", *metadata}
    ):
        raise ValueError("missing, duplicate or unexpected participant")
    if any(not row["reason"] or row["name"] != NAMES[row["id"]] for row in excluded):
        raise ValueError("missing exclusion reason")
    for row in rows:
        key = row["id"]
        if (
            row["name"] != NAMES[key]
            or not row["version"]
            or row["algorithm"] != (PACKED if key == "oil" else ALGORITHM)
        ):
            raise ValueError(f"invalid {key} metadata")
        if row["checksum"] != report["workload"]["checksum"] or not re.fullmatch(
            "[0-9a-f]{64}", row["artifact_sha256"]
        ):
            raise ValueError(f"missing {key} output or executable identity")
        if key == "oil":
            steps = ["./seed build main.oil -o oilbench"]
            command = "./oilbench"
            if (
                digest(HERE / "oil/main.oil") != row["source_sha256"]
                or digest(ROOT / "bootstrap/seeds/oil-linux-x64") != row["seed_sha256"]
            ):
                raise ValueError("Oil source or seed changed, check the original revision")
        else:
            _, steps, command = metadata[key]
        if row["build"] != steps or row["command"] != shlex.split(command):
            raise ValueError(f"changed {key} recipe")
        samples = row["samples_ms"]
        warmups = row["warmup_ms"]
        if (
            len(samples) != env["runs"]
            or len(warmups) != env["warmups"]
            or any(
                type(v) not in (int, float) or not math.isfinite(v) or v <= 0
                for v in [*samples, *warmups]
            )
        ):
            raise ValueError(f"invalid {key} observations")
        expected = (statistics.median(samples), min(samples), max(samples))
        if (row["median_ms"], row["min_ms"], row["max_ms"]) != expected:
            raise ValueError(f"incorrect {key} statistics")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        help="local Git checkout containing the pinned bddicken/languages commit",
    )
    parser.add_argument("--suite", choices=INPUTS, default="legacy")
    parser.add_argument("--core", type=int, default=19)
    parser.add_argument("--runs", type=int)
    parser.add_argument("--warmups", type=int)
    parser.add_argument("--check", type=Path, help="verify saved JSON without network or execution")
    args = parser.parse_args()
    if args.check:
        validate(json.loads(args.check.read_text()))
        return
    runs = args.runs if args.runs is not None else (3 if args.suite == "legacy" else 7)
    warmups = args.warmups if args.warmups is not None else (2 if args.suite == "legacy" else 1)
    if (
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or args.core not in os.sched_getaffinity(0)
    ):
        parser.error("select an available CPU on a Linux x64 host")
    if runs <= 0 or warmups < 0:
        parser.error("need positive runs and nonnegative warmups")
    with tempfile.TemporaryDirectory(prefix="oil-levenshtein-") as work:
        report = run(checkout(Path(work), args.source), args.suite, args.core, runs, warmups)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"study failed: {exc}") from exc
