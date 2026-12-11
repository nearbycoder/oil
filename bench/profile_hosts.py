"""Count host operations on parity-checked inputs with Clang source coverage.

Run this separately from timing. The test drivers bypass command-line parsing.
"""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from run import CASES, ROOT, fixtures, sha


def hosts(tree, work):
    for program, driver, libs in [
        ("oawk", "test_engine.c", []),
        ("ofd", "test_discovery.c", ["-lpcre2-8"]),
    ]:
        exe = work / program
        subprocess.run(
            [
                "clang", "-O3", "-fprofile-instr-generate", "-fcoverage-mapping",
                tree / "tools" / program / driver, *libs, "-lm", "-o", exe,
            ],
            check=True,
        )
        yield program, exe


def profile(exe, work, case):
    _, _, flags, data = CASES[case]
    if data:
        # The host ABI splits -F and the separator into separate arguments.
        args = ["-F", flags[0][2:], *flags[1:]]
    else:
        args = ["threads=1", "hidden", "no-ignore", "type=f"]
        if "-e" in flags:
            args.append("extension=" + flags[flags.index("-e") + 1])
        args.extend(["--", "", "."])
    raw = work / (case + ".profraw")
    merged = work / (case + ".profdata")
    with open(work / data if data else os.devnull, "rb") as stream:
        out = subprocess.check_output(
            [exe, *args], cwd=work / "tree", stdin=stream, timeout=60,
            env={**os.environ, "LC_ALL": "C", "LLVM_PROFILE_FILE": str(raw)},
        )
    if not data:
        out = b"".join(sorted(out.splitlines(keepends=True)))
    if out != (work / (case + ".expected")).read_bytes():
        raise ValueError(f"Unexpected output from {case}")
    subprocess.run(["llvm-profdata", "merge", "-sparse", raw, "-o", merged], check=True)
    report = json.loads(subprocess.check_output(
        ["llvm-cov", "export", "-instr-profile", merged, exe]
    ))
    calls = {}
    for function in report["data"][0]["functions"]:
        name = function["name"].split(":")[-1]
        if name.startswith(("aw_", "ofd_", "test_", "o_")):
            calls[name] = calls.get(name, 0) + function["count"]
    return {"sha256": sha(out), "host_args": args, "calls": calls}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", type=Path, default=ROOT, help="Oil source checkout or archive")
    args = parser.parse_args()
    results = {}
    with tempfile.TemporaryDirectory() as d:
        work = Path(d).resolve()
        fixtures(work)
        for program, exe in hosts(args.tree.resolve(), work):
            for case in (("sum", "tsv") if program == "oawk" else ("allfiles", "find")):
                results[case] = profile(exe, work, case)
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
