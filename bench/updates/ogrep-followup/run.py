"""Measure freestanding ogrep short literals against 1462112 and ripgrep on Linux x64."""

import argparse
import json
import os
import random
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path

from bench.agent.commands import run

REVISION = "1462112ec78cf6fb10185046fe16157f439fb0ae"
ROWS = 300_000
RG_FLAGS = ["--no-config", "-j1"]


def build(work):
    paths = run.freestanding.SOURCES["ogrep"]
    files = {*paths, "SHA256SUMS", "seeds/oil-linux-x64"}
    run.selfhost.archive(work, REVISION, {"bootstrap/" + p for p in files})
    root = work / "bootstrap"
    compiler = root / "seeds/oil-linux-x64"
    digest = run.selfhost.sha(compiler.read_bytes())
    manifest = [line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]
    if [h for h, path in manifest if path == "seeds/oil-linux-x64"] != [digest]:
        raise ValueError("compiler checksum mismatch")
    compiler.chmod(0o700)
    info = {"revision": REVISION, "compiler_sha256": digest, "sources": {}}
    tools = {}
    for label in run.SIDES:
        # Only the scanner comes from the working tree in the second build.
        sources = {p: root / p for p in paths}
        if label == "after":
            scanner = "tools/ogrep/main.oil"
            sources[scanner] = run.selfhost.ROOT / "bootstrap" / scanner
        info["sources"][label] = {p: run.selfhost.sha(s.read_bytes()) for p, s in sources.items()}
        tools[label] = work / label
        subprocess.run([compiler, "build", *sources.values(), "-o", tools[label]], env={}, check=True)
        run.check_elf(tools[label].read_bytes(), "linux-x64")
    tools["rg"] = Path(shutil.which("rg"))
    info["rg"] = subprocess.check_output([tools["rg"], "--version"], text=True).strip()
    info["executables"] = {
        key: {"bytes": exe.stat().st_size, "sha256": run.selfhost.sha(exe.read_bytes())}
        for key, exe in tools.items()
    }
    return tools, info


def fixtures():
    for stride in (1009, 17, 2):
        data = bytearray()
        for i in range(ROWS):
            if i % stride:
                line = f"    let offset_{i}: usize = size.saturating_sub(window.len());\n"
            else:
                line = f"pub fn record_{i}(x: usize) -> usize {{ x + 1 }} // fn alias\n"
            data.extend(line.encode())
        cases = [("-Fc", "fn "), ("-F", "--count-matches", "fn "), ("-Fvc", "fn ")]
        if stride == 1009:
            cases += [
                ("-Fc", "xy"), ("-Fc", "offset_Z"), ("-Fn", "offset_Z"),
                ("-F", "--count-matches", "offset_Z"), ("-F", "--count-matches", "xy"),
                ("-Foc", "Z"), ("-Fo", "fn "), ("-Fn", "fn "),
                ("-F", "--count-matches", "Xet"),  # common final pair, absent first pair
            ]
        yield str(stride), bytes(data), cases

    # Mirror the original agent command study, including its UTF-8 conversion.
    data = bytearray()
    for i in range(run.ROWS):
        text = "needle" if i % 1000 == 0 else "café" if i % 97 == 0 else "sample"
        data.extend(f"fn item_{i}() {{ check({text}); }}\n".encode())
    yield "utf8", bytes(data), [tuple(run.CASES["ogrep"][1])]


def oracle(data, args):
    mode, pattern = args[-2], args[-1].encode()
    if mode == "-Fn":
        out = b"".join(
            f"{i}:".encode() + line
            for i, line in enumerate(data.splitlines(keepends=True), 1) if pattern in line
        )
    elif mode == "-Fo":
        out = (pattern + b"\n") * data.count(pattern)
    else:
        if mode in ("-Fc", "-Fvc"):
            count = sum((pattern in line) != (mode == "-Fvc") for line in data.splitlines())
        elif mode in ("--count-matches", "-Foc"):
            count = data.count(pattern)
        else:
            raise ValueError(args)
        out = f"{count}\n".encode() if count else b""
    return (0 if out else 1), out, b""


def measure(work, tools, runs):
    expected, rows = {}, {}
    for fixture, data, cases in fixtures():
        case = work / fixture
        (case / "tree").mkdir(parents=True)
        (case / "source").write_bytes(data)
        digest = run.selfhost.sha(data)
        for args in cases:
            name = f"{fixture}/{args[-2]}/{args[-1].rstrip()}"
            expected[name] = oracle(data, args)
            status, stdout, _ = expected[name]
            rows[name] = {
                "fixture": fixture, "args": args, "status": status,
                "input_bytes": len(data), "input_sha256": digest,
                "stdout_bytes": len(stdout), "stdout_sha256": run.selfhost.sha(stdout),
                "warmups_ns": [], "samples_ns": [],
            }

    rng = random.Random(run.SEED)
    for i in range(runs + run.WARMUPS):
        for name in rng.sample(list(rows), len(rows)):
            row = rows[name]
            groups = [rng.sample(run.SIDES, 2), ["rg"]]
            rng.shuffle(groups)
            trial = {}
            for group in groups:
                for label in group:
                    flags = RG_FLAGS if label == "rg" else []
                    command = [tools[label], *flags, *row["args"]]
                    ns, result = run.invoke(work / row["fixture"], "ogrep", command)
                    if (result.returncode, result.stdout, result.stderr) != expected[name]:
                        raise ValueError(
                            (name, label, result.returncode, result.stdout[:80], result.stderr[:80])
                        )
                    trial[label] = ns
            row["warmups_ns" if i < run.WARMUPS else "samples_ns"].append(trial)
    for row in rows.values():
        ms = {k: [[trial[k] / 1e6] for trial in row["samples_ns"]] for k in tools}
        row["median_ms"] = {k: statistics.median(t[0] for t in samples) for k, samples in ms.items()}
        for peer in ("before", "rg"):
            row["after_minus_" + peer] = run.gaps.paired_wall(ms["after"], ms[peer])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--runs", type=int, default=51)
    args = parser.parse_args()
    if args.core not in os.sched_getaffinity(0) or args.runs < 6:
        parser.error("choose an available CPU and at least six rounds")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        tools, info = build(work)
        report = {
            "build": info,
            "host": run.selfhost.host(args.core),
            "filesystem": subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
            "child_environment": run.ENV,
            "rg_flags": RG_FLAGS,
            "random_seed": run.SEED,
            "runs": args.runs,
            "warmups": run.WARMUPS,
            "cases": measure(work, tools, args.runs),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
