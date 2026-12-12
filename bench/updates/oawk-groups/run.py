"""Measure freestanding oawk grouping and the original filter controls on Linux x64."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import random
import shutil
import statistics
import subprocess
import tempfile

from bench.agent.commands import run

REVISION = "c4a08aab07568a1df8e7ccb795de5694ee0448f4"
CHANGED = {"tools/oawk/" + name + ".oil" for name in ("records", "engine", "main")}
followup = import_module("bench.updates.oawk-followup.run")


def build(work, bawk, qemu):
    paths = run.freestanding.SOURCES["oawk"]
    files = {*paths, "SHA256SUMS", "seeds/oil-linux-x64"}
    run.selfhost.archive(work, REVISION, {"bootstrap/" + p for p in files})
    root = work / "bootstrap"
    seed = root / "seeds/oil-linux-x64"
    digest = run.selfhost.sha(seed.read_bytes())
    manifest = [line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]
    if [h for h, path in manifest if path == "seeds/oil-linux-x64"] != [digest]:
        raise ValueError("compiler checksum mismatch")
    seed.chmod(0o700)
    info = {"revision": REVISION, "compiler_sha256": digest, "sources": {}}
    tools = {}
    for label in run.SIDES:
        if label == "after":
            for path in CHANGED:
                shutil.copyfile(run.selfhost.ROOT / "bootstrap" / path, root / path)
        info["sources"][label] = {p: run.selfhost.sha((root / p).read_bytes()) for p in paths}
        tools[label] = work / label
        subprocess.run([seed, "build", *paths, "-o", tools[label]], cwd=root, env={}, check=True)
        run.check_elf(tools[label].read_bytes(), "linux-x64")
    if qemu:
        image = work / "arm64"
        subprocess.run([seed, "build", *paths, "-o", image, "--target", "linux-arm64"],
                       cwd=root, env={}, check=True)
        run.check_elf(image.read_bytes(), "linux-arm64")
        info["arm64_probe"] = {
            "sha256": run.selfhost.sha(image.read_bytes()),
            "bytes": image.stat().st_size,
            "runner": subprocess.check_output([qemu, "--version"], text=True).splitlines()[0],
        }
    tools["gawk"] = Path(shutil.which("gawk")).absolute()
    if bawk:
        path = Path(bawk).absolute()
        if run.selfhost.sha(path.read_bytes()) != run.blood_hashes()["bawk"]:
            raise ValueError("bawk differs from the pinned command study binary")
        tools["bawk"] = path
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


def fixtures():
    yield from followup.fixtures()
    entries = [(f"acct-{31 * i % 1024}", (37 * i + 7) % 211 - 100, f"consumer-{i % 13}", i % 19)
               for i in range(16384)]
    data = b"".join(f"{key} {value} {user} {code}\n".encode() for key, value, user, code in entries)
    yield "many_keys", ['{s[$1]+=$2} END{for(k in s){n++; sig+=s[k]*s[k]} print n,sig}'], data
    yield "nested", [
        '{s[$1][$3]+=$2} END{for(i in s)for(j in s[i]){n++; sig+=s[i][j]} print n,sig}'
    ], data
    yield "delimited", [
        "-F,", '{s[$1]+=$2; n[$1]++} END{for(k in s){t+=s[k]*n[k]} print t,s["acct-0"],n["acct-31"]}'
    ], b"".join(f"{key},{value / 4:.2f},{user},{code}\n".encode() for key, value, user, code in entries)
    yield "wide", ['{s[$1]+=$NF} END{print s["x0"],s["x5"],s["x7"]}'], b"".join(
        f"x{i % 8} ".encode() + b"1 " * 126 + f"{i % 199}\n".encode() for i in range(4096)
    )


def measure(work, tools, runs, qemu):
    expected, rows = {}, {}
    for name, args, data in fixtures():
        case = work / name
        (case / "tree").mkdir(parents=True)
        (case / "table").write_bytes(data)
        _, ref = run.invoke(case, "oawk", [tools["gawk"], *args])
        run.validate("oawk", ref, ref.stdout)
        expected[name] = ref.stdout
        if qemu:
            with (case / "table").open("rb") as src:
                probe = subprocess.run([qemu, work / "arm64", *args], stdin=src, capture_output=True,
                                       cwd=case / "tree", env={**os.environ, **run.ENV}, timeout=60)
            run.validate("oawk", probe, ref.stdout)
        skip = "not installed"
        if "bawk" in tools:
            _, probe = run.invoke(case, "oawk", [tools["bawk"], *args])
            try:
                run.validate("oawk", probe, ref.stdout)
                skip = None
            except ValueError as err:
                skip = str(err)
        rows[name] = {
            "args": args, "records": data.count(b"\n"), "input_bytes": len(data),
            "input_sha256": run.selfhost.sha(data), "expected_stdout": ref.stdout.decode(),
            "bawk_skip": skip, "warmups_ns": [], "samples_ns": [],
        }
    rng = random.Random(run.SEED)
    load = os.getloadavg()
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
        trials = row["samples_ns"]
        ms = {k: [[trial[k] / 1e6] for trial in trials] for k in trials[0]}
        row["median_ms"] = {k: statistics.median(t[0] for t in samples) for k, samples in ms.items()}
        for peer in ms:
            if peer != "after":
                row["after_minus_" + peer] = run.gaps.paired_wall(ms["after"], ms[peer])
    return {"loadavg": [load, os.getloadavg()], "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--runs", type=int, default=51)
    parser.add_argument("--bawk", type=Path, default=shutil.which("bawk"))
    args = parser.parse_args()
    if args.core not in os.sched_getaffinity(0) or args.runs < 6:
        parser.error("choose an available CPU and at least six rounds")
    os.sched_setaffinity(0, {args.core})
    qemu = os.environ.get("QEMU_AARCH64")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        tools, info = build(work, args.bawk, qemu)
        report = {
            "build": info,
            "host": run.selfhost.host(args.core),
            "filesystem": subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
            "child_environment": run.ENV,
            "random_seed": run.SEED,
            "runs": args.runs,
            "warmups": run.WARMUPS,
            **measure(work, tools, args.runs, qemu),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
