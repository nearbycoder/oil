"""Compare anchored AWK filters and controls on Linux x64 with 1462112."""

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
CHANGED = "tools/oawk/regex.oil"


def build(work, bawk):
    paths = run.freestanding.SOURCES["oawk"]
    files = {*paths, "SHA256SUMS", "seeds/oil-linux-x64"}
    run.selfhost.archive(work, REVISION, {"bootstrap/" + p for p in files})
    root = work / "bootstrap"
    compiler = root / "seeds/oil-linux-x64"
    digest = run.selfhost.sha(compiler.read_bytes())
    manifest = [line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]
    if [h for h, path in manifest if path == "seeds/oil-linux-x64"] != [digest]:
        raise ValueError("compiler checksum mismatch")
    compiler.chmod(0o700)
    tools = {}
    info = {"revision": REVISION, "compiler_sha256": digest, "sources": {}}
    for label in run.SIDES:
        sources = [
            run.selfhost.ROOT / "bootstrap" / p if label == "after" and p == CHANGED else root / p
            for p in paths
        ]
        info["sources"][label] = {
            p: run.selfhost.sha(s.read_bytes()) for p, s in zip(paths, sources, strict=True)
        }
        tools[label] = work / label
        subprocess.run([compiler, "build", *sources, "-o", tools[label]], env={}, check=True)
        run.check_elf(tools[label].read_bytes(), "linux-x64")
    tools["gawk"] = Path(shutil.which("gawk")).absolute()
    if bawk:
        candidate = Path(bawk).absolute()
        if run.selfhost.sha(candidate.read_bytes()) != run.blood_hashes()["bawk"]:
            raise ValueError("bawk checksum does not match the command study")
        tools["bawk"] = candidate
    info["executables"] = {
        label: {"bytes": path.stat().st_size, "sha256": run.selfhost.sha(path.read_bytes())}
        for label, path in tools.items()
    }
    for label in ("gawk", "bawk"):
        if label in tools:
            info["executables"][label]["version"] = subprocess.check_output(
                [tools[label], "--version"], env=run.ENV, text=True
            ).splitlines()[0]
    return tools, info


def logs(count, padding=0, all_errors=False):
    for i in range(count):
        level = "ERROR" if all_errors or i % 20 == 0 else "WARN" if i % 7 == 0 else "INFO"
        region = ("west", "east", "south")[i % 3]
        amount = (37 * i + 11) % 997
        note = "timeout" if i % 13 == 0 else "retry"
        yield f"{level} {region} {amount} worker-{i % 17} request={i} status={note} {'x' * padding}\n".encode()


def fixtures():
    data = b"".join(logs(8000))
    total = "{s+=$3} END{print s}"
    groups = '{s[$2]+=$3} END{print s["west"],s["east"],s["south"]}'
    yield "records", ["/^ERROR / " + total], data
    yield "long", ["/^ERROR / " + total], b"".join(logs(512, padding=2048))
    yield "grouped", ["/^(ERROR|WARN) / " + groups], data
    yield "field", ["$1 ~ /^(ERROR|WARN)$/ " + groups], data
    yield "all_match", ["/^ERROR / " + total], b"".join(logs(8000, all_errors=True))
    yield "mixed_branches", ["/^ERROR|timeout/ " + total], data
    yield "unfiltered", [groups], data
    yield "packed", run.CASES["oawk"][1], b"".join(
        f"  item{i}  \tgroup{i % 17}\t {i % 1000}   units\n".encode() for i in range(run.ROWS)
    )


def measure(work, tools, runs):
    expected, rows = {}, {}
    for name, args, data in fixtures():
        case = work / name
        (case / "tree").mkdir(parents=True)
        (case / "table").write_bytes(data)
        _, ref = run.invoke(case, "oawk", [tools["gawk"], *args])
        run.validate("oawk", ref, ref.stdout)
        expected[name] = ref.stdout
        skip = None
        if "bawk" not in tools:
            skip = "not installed"
        else:
            _, probe = run.invoke(case, "oawk", [tools["bawk"], *args])
            try:
                run.validate("oawk", probe, ref.stdout)
            except ValueError as err:
                skip = str(err)
        rows[name] = {
            "args": args,
            "records": data.count(b"\n"),
            "input_bytes": len(data),
            "input_sha256": run.selfhost.sha(data),
            "expected_stdout": ref.stdout.decode(),
            "bawk_skip": skip,
            "warmups_ns": [],
            "samples_ns": [],
        }
    rng = random.Random(run.SEED)
    for i in range(runs + run.WARMUPS):
        for name in rng.sample(list(rows), len(rows)):
            row = rows[name]
            groups = [rng.sample(run.SIDES, 2), ["gawk"]]
            if row["bawk_skip"] is None:
                groups.append(["bawk"])
            rng.shuffle(groups)
            trial = {}
            for group in groups:
                for label in group:
                    ns, result = run.invoke(work / name, "oawk", [tools[label], *row["args"]])
                    run.validate("oawk", result, expected[name])
                    trial[label] = ns
            row["warmups_ns" if i < run.WARMUPS else "samples_ns"].append(trial)
    for row in rows.values():
        ms = {k: [[trial[k] / 1e6] for trial in row["samples_ns"]] for k in row["samples_ns"][0]}
        row["median_ms"] = {k: statistics.median(t[0] for t in samples) for k, samples in ms.items()}
        for peer in ms:
            if peer != "after":
                row["after_minus_" + peer] = run.gaps.paired_wall(ms["after"], ms[peer])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--runs", type=int, default=31)
    parser.add_argument("--bawk", type=Path, default=shutil.which("bawk"))
    args = parser.parse_args()
    if args.core not in os.sched_getaffinity(0) or args.runs < 6:
        parser.error("choose an available CPU and at least six rounds")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        tools, info = build(work, args.bawk)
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
