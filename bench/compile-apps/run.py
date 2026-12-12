"""Compare x64-hosted Oil compilers on pinned application sources."""

import argparse
import io
import json
import os
import random
import statistics
import subprocess
import tarfile
import tempfile
from pathlib import Path

from bench import gaps, selfhost
from bench.language import run as language
from bench.language.workloads import Case

OIL = {
    "before": "56cc08da4080c8060c1c74a2e1f88eb534828881",
    "after": "42c141fb802ee49a345eb1772865084b8089b890",
}
AGENT_OIL = {
    "before": "839622da20ecd6f2ff19231fa87e743e90fe5c65",
    "after": "95d73514a1252f0464d1b56a6b6bf77b866a6ec6",
}
UPDATE_OIL = {
    "before": "07b14d6ead15143dac2b9739de4f89408eaf2653",
    "after": "cfef96e6bdd37c543a23e25c742086e4d684f006",
}
CRUDE = "8675dda365e4e938fcdbba0887f872546142d05a"
OJQ = [
    "bootstrap/lib/ascii.oil",
    "bootstrap/lib/utf8/unicode/category.oil",
    "bootstrap/lib/utf8/unicode/classify.oil",
    "bootstrap/lib/utf8/unicode/fold_data.oil",
    "bootstrap/tools/oawk/number.oil",
    "bootstrap/tools/ojq/scan.oil",
    "bootstrap/tools/ojq/read.oil",
    "bootstrap/tools/ojq/output.oil",
    "bootstrap/tools/ojq/query.oil",
    "bootstrap/tools/ojq/contracts.oil",
    "bootstrap/tools/ojq/builtins.oil",
    "bootstrap/tools/ojq/regex.oil",
    "bootstrap/tools/ojq/stream.oil",
    "bootstrap/tools/ojq/expression.oil",
    "bootstrap/tools/ojq/main.oil",
]
SEED = "bootstrap/seeds/oil-linux-x64"
WARMUPS, RUNS, RANDOM_SEED = 2, 31, 73547


def gallery(root, repo):
    paths = ("src", "examples", "tools")
    archive = subprocess.check_output(
        ["git", "--no-replace-objects", "-C", repo, "archive", CRUDE, "--", *paths],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(root, filter="data")
    # Let the pinned native build resolve the scene hooks and source order.
    # Save dispatch.oil before the script's exit trap removes its temp directory.
    script = r"""
        source "$0" gallery linux-x64
        cp "$d/dispatch.oil" dispatch.oil
        printf '%s\n' "${files[@]//"$d/"/}"
    """
    return subprocess.check_output(
        ["bash", "-c", script, "tools/build-gallery.sh"],
        cwd=root,
        text=True,
        env={"PATH": os.defpath, "OIL_HOME": ".", "TMPDIR": str(root)},
    ).splitlines()


def prepare(work, repo, revisions):
    compilers = {}
    for side, revision in revisions.items():
        root = work / side
        paths = {"bootstrap/SHA256SUMS", SEED}
        if side == "after":
            paths.update(
                OJQ,
                [
                    "bootstrap/oil.oil",
                    "bootstrap/seeds/oil-linux-arm64",
                    "bootstrap/lib/fixed/fixed.oil",
                    "bootstrap/lib/fixed/decimal.oil",
                ],
            )
        selfhost.archive(root, revision, paths)
        manifest = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
        for name in paths:
            if name.startswith("bootstrap/seeds/"):
                digest = selfhost.sha((root / name).read_bytes())
                if f"{digest}  {name.removeprefix('bootstrap/')}" not in manifest:
                    raise ValueError(f"seed checksum mismatch: {side} {name}")
        (root / SEED).chmod(0o700)
        compilers[side] = {
            "revision": revision,
            "sha256": selfhost.sha((root / SEED).read_bytes()),
        }

    root = work / "after"
    sources = {"oil": ["bootstrap/oil.oil"], "ojq": OJQ, "gallery": gallery(root, repo)}
    cases = {}
    for name, files in sources.items():
        contents = {path: (root / path).read_bytes() for path in files}
        if len(contents) != len(files):
            raise ValueError(f"duplicate build input for {name}")
        cases[name] = Case(name, contents, b"")
    return compilers, cases


def measure(work, repo, core, revisions):
    root = work / "after"
    compilers, cases = prepare(work, repo, revisions)
    inputs = {
        name: {
            "files": list(case.files),
            "input_bytes": sum(map(len, case.files.values())),
            "input_sha256": selfhost.sha(b"\n".join(case.files.values())),
        }
        for name, case in cases.items()
    }
    jobs = {
        f"{name}/{target}": (case, target)
        for name, case in cases.items()
        for target in language.MACHINES
    }
    reference = {
        f"oil/{target}": (root / f"bootstrap/seeds/oil-{target}").read_bytes()
        for target in language.MACHINES
    }
    reference["gallery/linux-x64"] = (root / "gallery").read_bytes()
    samples = {key: {side: [] for side in revisions} for key in jobs}
    env = selfhost.host(core)
    env["filesystem"] = subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip()
    rng = random.Random(RANDOM_SEED)
    order = []
    env["loadavg_start"] = os.getloadavg()
    for i in range(WARMUPS + RUNS):
        pairs = []
        for key in rng.sample(list(jobs), len(jobs)):
            case, target = jobs[key]
            sides = rng.sample(list(revisions), 2)
            pairs.append(f"{key}/{sides[0]}")
            for side in sides:
                elapsed, image = language.invoke(work / side / SEED, root, case, target)
                (root / "image").unlink()
                if (
                    image[:6] != b"\x7fELF\x02\x01"
                    or int.from_bytes(image[18:20], "little") != language.MACHINES[target]
                ):
                    raise ValueError(f"wrong ELF architecture for {key}/{side}")
                if image != reference.setdefault(key, image):
                    raise ValueError(f"executable changed for {key}/{side}")
                if i >= WARMUPS:
                    samples[key][side].append(elapsed)
        order.append(pairs)
    env["loadavg_end"] = os.getloadavg()
    results = {}
    for key, data in samples.items():
        ms = {side: [[n / 1e6] for n in series] for side, series in data.items()}
        results[key] = {
            "output_bytes": len(reference[key]),
            "output_sha256": selfhost.sha(reference[key]),
            "samples_ns": data,
            "median_ms": {side: statistics.median(series) / 1e6 for side, series in data.items()},
            "paired_after_minus_before": gaps.paired_wall(ms["after"], ms["before"]),
        }
    return {
        "environment": env,
        "compilers": compilers,
        "crude_revision": CRUDE,
        "inputs": inputs,
        "clock": "perf_counter_ns",
        "random_seed": RANDOM_SEED,
        "warmups": WARMUPS,
        "runs": RUNS,
        "pair_order_first_side": order,
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "crude", type=Path, help="local Git repository with the pinned Crude commit"
    )
    parser.add_argument("--core", type=int, default=12)
    pair = parser.add_mutually_exclusive_group()
    pair.add_argument("--agent", action="store_true",
                        help="compare 839622d with the agent tooling and parser changes at 95d7351")
    pair.add_argument("--updates", action="store_true",
                      help="compare 07b14d6 with record updates and faster compilation at cfef96e")
    args = parser.parse_args()
    if language.HOST != "linux-x64" or args.core not in os.sched_getaffinity(0):
        parser.error("requires a Linux x64 host and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    scratch = selfhost.ROOT / "out/next/app-study"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        revisions = UPDATE_OIL if args.updates else AGENT_OIL if args.agent else OIL
        report = measure(Path(tmp), args.crude, args.core, revisions)
        print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
