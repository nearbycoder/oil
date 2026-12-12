"""Measure native cell validation on reproducible inputs. No network or downloads."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
import subprocess
import tempfile
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent.parent
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
SEED = HERE.parents[1] / "seeds" / f"oil-linux-{HOST}"
PATTERNS = {"ascii": "0123456789abcde\n", "multibyte": "é🙂雪雪", "mixed": "a line of text 雪🙂\n"}


def run(folder, validators, runs):
    commands = {}
    for name, source in validators.items():
        commands[name] = folder / name
        subprocess.run([SEED, "build", HERE / "codec.oil", source, HERE / "tests/measure.oil",
                        "-o", commands[name]], check=True, timeout=30)
    path = folder / "input.bin"
    for kind, text in PATTERNS.items():
        pattern = text.encode()
        raw = pattern * (4194304 // len(pattern))
        path.write_bytes(raw)
        expected = f"{len(raw.decode())}\n".encode() * 4
        timings = {name: [] for name in commands}
        # Warm each process once, then alternate which version goes first.
        for rep in range(runs + 1):
            for name in (reversed(commands) if rep % 2 else commands):
                start = perf_counter_ns()
                result = subprocess.run([commands[name], path], capture_output=True, timeout=60, check=True)
                elapsed = perf_counter_ns() - start
                if result.stdout != expected or result.stderr:
                    raise ValueError(f"unexpected {kind} output from {name}")
                if rep:
                    timings[name].append(elapsed)
        yield {
            "kind": kind,
            "input_bytes": len(raw),
            "input_sha256": sha256(raw).hexdigest(),
            "samples_ns": timings,
            "median_ns": {name: median(times) for name, times in timings.items()},
        }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--baseline", type=Path, help="earlier validate.oil compatible with this codec")
    cli.add_argument("--runs", type=int, default=7, help="timed runs per input and version")
    args = cli.parse_args()
    if args.runs < 1:
        cli.error("--runs must be positive")
    validators = {"current": HERE / "validate.oil"}
    if args.baseline:
        validators["baseline"] = args.baseline
    with tempfile.TemporaryDirectory() as tmp:
        report = {
            "target": "linux-" + HOST,
            "passes_per_process": 4,
            "seed_sha256": sha256(SEED.read_bytes()).hexdigest(),
            "validator_sha256": {name: sha256(path.read_bytes()).hexdigest()
                                 for name, path in validators.items()},
            "inputs": list(run(Path(tmp), validators, args.runs)),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
