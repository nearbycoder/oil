"""Optional file selection benchmark. Run after scripts/tools.sh ogrep.

Pass --before /path/to/older/ogrep to compare two builds on the same files.
This deliberately stresses rule matching and does not measure content search.
"""

import argparse
import json
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


def fixture(root):
    suffixes = ["rs", "c", "html", "json", "so", "txt", "css", "md", "py", "o"]
    for d in range(24):
        folder = root / f"d{d}"
        folder.mkdir()
        for i in range(300):
            (folder / f"file{i}.{suffixes[i % len(suffixes)]}").touch()
    rules = ["*.o", "*.so", *[f"cache{i}" for i in range(60)], *[f"*.ext{i}" for i in range(60)]]
    (root / ".ignore").write_text("\n".join(rules) + "\n")


def sample(root, tools, flags, rounds):
    env = dict(os.environ, LC_ALL="C", HOME=str(root), XDG_CONFIG_HOME=str(root))
    names = list(tools)
    timings = {name: [] for name in names}

    def invoke(name):
        # Piped output makes subprocess wait for EOF instead of polling
        # waitpid with a timeout, which quantizes short runs on Linux.
        return subprocess.run(
            [*tools[name], "--files", "--sort=path", *flags], cwd=root, env=env,
            capture_output=True, check=True, timeout=30,
        ).stdout

    expected = invoke("rg")
    for name in names:
        if invoke(name) != expected:
            raise RuntimeError(f"{name} disagrees with rg for {flags}")
    for i in range(rounds):
        start = i % len(names)
        for name in names[start:] + names[:start]:
            begin = time.perf_counter_ns()
            actual = invoke(name)
            timings[name].append((time.perf_counter_ns() - begin) / 1e6)
            if actual != expected:
                raise RuntimeError(f"{name} changed its output during timing for {flags}")
    return {
        "flags": flags,
        "selected": len(expected.splitlines()),
        "median_ms": {name: round(statistics.median(times), 3) for name, times in timings.items()},
        "samples_ms": timings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ogrep", type=Path, default=Path(__file__).resolve().parents[2] / "out/bin/ogrep")
    parser.add_argument("--before", type=Path)
    parser.add_argument("--rounds", type=int, default=15)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    tools = {"rg": ["rg", "--no-config", "-j1"], "ogrep": [str(args.ogrep.resolve())]}
    if args.before:
        tools["before"] = [str(args.before.resolve())]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fixture(root)
        cases = [
            ["--no-ignore-parent"],
            ["--no-ignore-parent", "--type=all"],
            ["--no-ignore-parent", "--type=rust"],
            ["--no-ignore-parent", "--type=rust", "--max-filesize=1K"],
            ["--no-ignore", "--glob=*.rs"],
        ]
        results = [sample(root, tools, flags, args.rounds) for flags in cases]
    print(json.dumps({"tools": tools, "paths": 7200, "ignore_rules": 122, "cases": results}))


if __name__ == "__main__":
    main()
