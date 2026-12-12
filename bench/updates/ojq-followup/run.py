"""Compare freestanding ojq ordering with b7478b0 and jq on Linux x64."""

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

REVISION = "b7478b0e605b759a37538315e47a0d26633a641c"
CHANGED = {"tools/ojq/output.oil", "tools/ojq/query.oil"}
ROWS, WIDTH = 100, 200


def build(work):
    # Keep the compiler and all other sources fixed across both images.
    paths = run.freestanding.SOURCES["ojq"]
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
        sources = [
            run.selfhost.ROOT / "bootstrap" / p if label == "after" and p in CHANGED else root / p
            for p in paths
        ]
        info["sources"][label] = {
            p: run.selfhost.sha(s.read_bytes()) for p, s in zip(paths, sources, strict=True)
        }
        tools[label] = work / label
        subprocess.run([compiler, "build", *sources, "-o", tools[label]], env={}, check=True)
        run.check_elf(tools[label].read_bytes(), "linux-x64")
    tools["jq"] = Path(shutil.which("jq"))
    info["jq"] = subprocess.check_output([tools["jq"], "--version"], text=True).strip()
    info["executables"] = {
        key: {"bytes": exe.stat().st_size, "sha256": run.selfhost.sha(exe.read_bytes())}
        for key, exe in tools.items()
    }
    return tools, info


def fixtures():
    rng = random.Random(10581)
    n = rng.randrange
    for name, query, make in (
        ("ids", "sort", lambda: n(10**7, 10**8)),
        ("wide", "sort", lambda: n(-10**21, 10**21)),
        ("prices", "sort", lambda: n(-3000000, 3000000) / 100),
        ("exponents", "sort", lambda: rng.random() * 1e-16),
        ("scores", "unique", lambda: n(50)),
        ("paths", "sort", lambda: f"/api/regions/{n(100)}/records/{n(100000)}"),
        ("hashes", "sort", lambda: f"{n(2**128):032x}"),
        ("entries", "sort_by(.time)", lambda: {"id": n(10**6), "time": n(10**5)}),
    ):
        yield name, ["-c", query], b"".join(
            json.dumps([make() for _ in range(WIDTH)], separators=(",", ":")).encode() + b"\n"
            for _ in range(ROWS)
        )
    # Match the existing command study's packed projection control.
    values = ("true", "false", "null")
    yield "projection", run.CASES["ojq"][1], b"".join(
        f'{{"id":{i},"ok":{values[i % 3]}}}\n'.encode() for i in range(run.ROWS)
    )


def measure(work, tools, runs):
    expected, rows = {}, {}
    for name, args, data in fixtures():
        case = work / name
        (case / "tree").mkdir(parents=True)
        (case / "events").write_bytes(data)
        _, ref = run.invoke(case, "ojq", [tools["jq"], *args])
        run.validate("ojq", ref, ref.stdout)
        expected[name] = ref.stdout
        rows[name] = {
            "args": args,
            "input_bytes": len(data),
            "input_sha256": run.selfhost.sha(data),
            "output_sha256": run.selfhost.sha(ref.stdout),
            "warmups_ns": [],
            "samples_ns": [],
        }
    rng = random.Random(run.SEED)
    for i in range(runs + run.WARMUPS):
        for name in rng.sample(list(rows), len(rows)):
            row = rows[name]
            groups = [rng.sample(run.SIDES, 2), ["jq"]]
            rng.shuffle(groups)
            trial = {}
            for group in groups:
                for label in group:
                    command = [tools[label], *row["args"]]
                    ns, result = run.invoke(work / name, "ojq", command)
                    run.validate("ojq", result, expected[name])
                    trial[label] = ns
            row["warmups_ns" if i < run.WARMUPS else "samples_ns"].append(trial)
    for row in rows.values():
        ms = {k: [[trial[k] / 1e6] for trial in row["samples_ns"]] for k in tools}
        row["median_ms"] = {k: statistics.median(t[0] for t in samples) for k, samples in ms.items()}
        for peer in ("before", "jq"):
            row["after_minus_" + peer] = run.gaps.paired_wall(ms["after"], ms[peer])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--runs", type=int, default=31)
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
            "random_seed": run.SEED,
            "runs": args.runs,
            "warmups": run.WARMUPS,
            "cases": measure(work, tools, args.runs),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
