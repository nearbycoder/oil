"""Compare two pinned Linux x64 Oil builds as input delivery changes.

Run from the repository root with TMPDIR=/tmp. The --disk directory
should be on a different filesystem. Timing is supplementary to the
published Blood and coreutils suites.
"""

import argparse
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path

if __package__:
    from . import gaps, run, selfhost, streams
else:
    import gaps
    import run
    import selfhost
    import streams

BEFORE_SEEK = "dd9bb740f4b1d35c7783ce6e2ebdc9bb54f993d4"
REVISIONS = {
    "before": "dcfa2a7754eea9cdbd8ad8c11c7ca5c0583dd059",
    "after": "7f9f3da90a5c30565fbdd03814a6da274a0c41b7",
}
CASES = ("line_count", "byte_count", "cut_field", "cut_bytes", "delete_digits")
# Keep the measured dependency order independent of future tool releases.
BULK = "lib/streams/bulk.oil"
SOURCES = {
    "owc": [BULK, "tools/owc/main.oil"],
    "ocut": [BULK, "lib/utf8/codec.oil", "lib/utf8/packed.oil",
             "tools/ocut/options.oil", "tools/ocut/main.oil"],
    "otr": [BULK, "tools/otr/sets.oil", "tools/otr/delete.oil", "tools/otr/main.oil"],
    "odu": ["lib/time/calendar.oil", "tools/odu/inodes.oil", "tools/odu/zone.oil", "tools/odu/walk.oil"],
}
SEED = 8314


def build(folder):
    images = {}
    for side, revision in REVISIONS.items():
        root = folder / side
        sources = SOURCES
        if side == "before":
            sources = {k: [p for p in v if p != BULK] for k, v in sources.items()}
        paths = {f"bootstrap/{p}" for deps in sources.values() for p in deps}
        paths.update({"bootstrap/seeds/oil-linux-x64", "bootstrap/SHA256SUMS", "bootstrap/oil.oil"})
        selfhost.archive(root, revision, paths)
        boot = root / "bootstrap"
        seed = boot / "seeds/oil-linux-x64"
        digest = run.sha(seed.read_bytes())
        if f"{digest}  seeds/oil-linux-x64" not in (boot / "SHA256SUMS").read_text().splitlines():
            raise ValueError(f"wrong seed for {side}")
        seed.chmod(0o700)
        compiler = root / "oil"
        subprocess.run([seed, "build", "oil.oil", "-o", compiler], cwd=boot, env={}, check=True)
        if compiler.read_bytes() != seed.read_bytes():
            raise ValueError(f"self-build failed for {side}")
        for tool, inputs in sources.items():
            image = root / tool
            subprocess.run([compiler, "build", *inputs, "-o", image], cwd=boot, env={}, check=True)
            images[side, tool] = image
    for tool in SOURCES:
        images["gnu", tool] = Path(shutil.which(tool[1:]))
    return images


def tree(folder):
    for i in range(128):
        child = folder / f"pkg{i:03}"
        child.mkdir()
        for j in range(128):
            ext = ("rs", "md", "oil", "txt")[(i + j) % 4]
            (child / f"part{j:03}.{ext}").write_bytes(b"x" * ((11 * j + i) % 128))
    subprocess.run(["sync", "-f", folder], check=True)
    size = sum(p.stat().st_size for p in folder.glob("*/*"))
    return {"usage": run.allocation_oracle(folder), "apparent": f"{size}\t.\n".encode()}


def study(lab, disk, reader, writer, rounds):
    images = build(lab)
    meter = lab / "meter"
    subprocess.run(["clang", "-O2", run.HERE / "meter.c", "-o", meter], check=True)
    data, expected = streams.fixtures()
    (lab / "input").write_bytes(data)
    jobs = {}
    for mode in ("shared", "split", "file"):
        for case in CASES:
            native, args = streams.CASES[case]
            jobs[mode, case] = ("o" + native, args, expected[case], lab)
    filesystems = {}
    for mode, folder in (("temporary", lab / "tree"), ("disk", disk / "tree")):
        folder.mkdir()
        filesystems[mode] = subprocess.check_output(
            ["stat", "-f", "-c", "%T", folder], text=True
        ).strip()
        for case, answer in tree(folder).items():
            jobs[mode, case] = ("odu", run.CASES[case][2], answer, folder)
    sides = ["before", "after", "gnu"]
    results = {}
    rng = random.Random(SEED)
    # taskset sets the meter's CPU outside its timed fork/exec interval.
    # All three variants use identical pipes, output sinks and affinity.
    for index in range(-3, rounds):
        order = list(jobs)
        rng.shuffle(order)
        for mode, case in order:
            tool, args, answer, folder = jobs[mode, case]
            os.sched_setaffinity(0, {writer if mode == "split" else reader})
            row = results.setdefault(mode, {}).setdefault(case, {
                "args": args, "sha256": run.sha(answer), "tools": {},
            })
            rng.shuffle(sides)
            for side in sides:
                cmd = [images[side, tool], *args]
                check = index == -3
                if not check:
                    cmd = ["taskset", "-c", str(reader), meter, *cmd]
                with (lab / "input").open("rb") as source:
                    kind = {"stdin": source} if mode == "file" else {"input": data}
                    if tool == "odu":
                        kind = {"stdin": subprocess.DEVNULL}
                    child = subprocess.run(
                        cmd, cwd=folder, env=streams.ENV, **kind, stderr=subprocess.PIPE,
                        stdout=subprocess.PIPE if check else subprocess.DEVNULL,
                        check=True, timeout=10,
                    )
                if check:
                    if child.stdout != answer or child.stderr:
                        raise ValueError(f"{mode}/{case}/{side} failed its output check")
                    row["tools"][side] = {"samples": []}
                elif index >= 0:
                    sample = list(map(float, child.stderr.split()))
                    gaps.check_measurements(sample, f"{mode}/{case}/{side}")
                    row["tools"][side]["samples"].append(sample)
    for mode in results.values():
        for row in mode.values():
            for item in row["tools"].values():
                item["median"] = list(map(statistics.median, zip(*item["samples"], strict=True)))
    return {
        "environment": {
            "revisions": REVISIONS, "platform": platform.platform(), "filesystems": filesystems,
            "reader": reader, "writer_when_split": writer, "runs": rounds, "warmups": 2,
            "seed": SEED, "columns": gaps.COLUMNS, "stdin_sha256": run.sha(data),
            "meter_sha256": run.sha((run.HERE / "meter.c").read_bytes()),
            "images": {f"{s}/{t}": run.sha(path.read_bytes()) for (s, t), path in images.items()},
        },
        "results": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader", type=int, required=True)
    parser.add_argument("--writer", type=int, required=True)
    parser.add_argument("--disk", type=Path, default=run.ROOT / "out")
    parser.add_argument("--runs", type=int, default=31)
    parser.add_argument("--before-seek", action="store_true", help="compare the intermediate build")
    args = parser.parse_args()
    if args.before_seek:
        REVISIONS["after"] = BEFORE_SEEK
    cores = {args.reader, args.writer}
    if len(cores) != 2 or not cores <= os.sched_getaffinity(0) or args.runs < 1:
        parser.error("choose two distinct available CPUs and a positive round count")
    args.disk.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory(dir=args.disk) as disk:
        result = study(Path(tmp), Path(disk), args.reader, args.writer, args.runs)
        print(json.dumps(result, allow_nan=False, indent=2))
