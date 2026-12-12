"""Verify and time the integrated ogrep --files command against ripgrep."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import tempfile
from time import perf_counter_ns

ENV = {"PATH": os.environ["PATH"], "LC_ALL": "C", "HOME": "/nonexistent"}


def fixtures(root):
    """Deterministic, intentionally different shapes and filtering costs."""
    wide = root / "wide"
    nested = root / "nested"
    long = root / "long"
    mixed = root / "mixed"
    for folder in (wide, nested, long, mixed):
        folder.mkdir()
    for i in range(100):
        (nested / str(i)).mkdir()
    for i in range(10000):
        name = f"common-long-name-{i * 7919 % 10000:05d}." + ("rs", "py", "txt")[i % 3]
        (wide / name).touch()
        (nested / str(i // 100) / name).touch()
        other = hashlib.sha256(name.encode()).hexdigest()[:24]
        (mixed / (other + (".log" if i % 2 else ".rs"))).touch()
    (mixed / ".ignore").write_bytes(b"*.log\n!a*.log\n")
    for i in range(8000):
        (long / ("m" * 193 + f"{i * 17 % 8000:05d}.rs")).touch()


def invoke(executable, args, cwd, stdout):
    return subprocess.run(
        [*executable, "--files", "--sort=path", *args], cwd=cwd, env=ENV,
        stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.PIPE, check=True, timeout=30,
    )


def measure(root, commands, args, repeats):
    output = [invoke(command, args, root, subprocess.PIPE).stdout for command in commands.values()]
    if not output[0] or any(data != output[0] for data in output[1:]):
        raise ValueError(f"output mismatch for {args}")
    samples = {name: [] for name in commands}
    names = list(commands)
    for iteration in range(repeats):
        for name in names if iteration % 2 == 0 else reversed(names):
            start = perf_counter_ns()
            invoke(commands[name], args, root, subprocess.DEVNULL)
            samples[name].append(perf_counter_ns() - start)
    return {
        "args": ["--files", "--sort=path", *args],
        "files": output[0].count(b"\n"),
        "stdout_sha256": hashlib.sha256(output[0]).hexdigest(),
        "median_ms": {name: median(times) / 1e6 for name, times in samples.items()},
        "samples_ns": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ogrep", type=Path, help="built freestanding ogrep executable")
    parser.add_argument("--repeats", type=int, default=10)
    options = parser.parse_args()
    rg = shutil.which("rg")
    if not rg or options.repeats < 1:
        parser.error("requires ripgrep and a positive repeat count")
    executable = options.ogrep.resolve(strict=True)
    commands = {"ogrep": [executable], "rg": [rg, "--no-config"]}
    workloads = [["wide"], ["nested"], ["-g", "*.rs", "nested"], ["-t", "rust", "nested"],
                 ["long"], ["mixed"]]
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        if any((p / rule).exists() for p in root.parents for rule in (".ignore", ".rgignore", ".git", ".gitignore")):
            parser.error("set TMPDIR to a location outside repositories and inherited ignore rules")
        fixtures(root)
        results = [measure(root, commands, args, options.repeats) for args in workloads]
    print(json.dumps({
        "platform": platform.platform(),
        "rg": subprocess.check_output([rg, "--version"], env=ENV, text=True).splitlines()[0],
        "ogrep_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
