"""Collect two balanced Linux x64 command runs at a local commit or audit a saved pair."""

import argparse
from contextlib import contextmanager
from importlib import import_module
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

checked = import_module("bench.agent.commands-checked.replay")
study, lab = checked.study, checked.lab
SOURCES = lab.freestanding.SOURCES
PATHS = {path for files in SOURCES.values() for path in files}
FOCUS = ("compare", "filter", "arithmetic", "usage", "apparent")


def resolve(revision):
    """Expand a commit hash once, without consulting branches or fetching."""
    if not re.fullmatch("[0-9a-f]{7,40}", revision):
        raise ValueError("expected a commit hash")
    full = subprocess.check_output(
        ["git", "--no-replace-objects", "rev-parse", "--verify", revision + "^{commit}"],
        cwd=lab.suite.ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, text=True).strip()
    if not full.startswith(revision):
        raise ValueError("expected a commit hash")
    return full


def pin(revision, rounds):
    # Take image identities from a separate strict build before either run.
    # The archived runner then requires the seed, both compiler stages, the
    # default command builds and fresh strict builds to reproduce their pins.
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        paths = PATHS | {lab.SEED, "SHA256SUMS", "oil.oil"}
        lab.selfhost.archive(root, revision, ["bootstrap/" + p for p in paths])
        boot = root / "bootstrap"
        manifest = (boot / "SHA256SUMS").read_bytes()
        compiler = boot / lab.SEED
        seed = lab.identity(compiler.read_bytes())
        lab.expect([h for h, p in map(str.split, manifest.decode().splitlines()) if p == lab.SEED],
                   [seed["sha256"]], "manifest entry")
        compiler.chmod(0o700)
        build = {"revision": revision, "target": "linux-x64", "manifest_sha256": lab.suite.sha(manifest),
                 "seed": seed, "oil.oil": lab.identity((boot / "oil.oil").read_bytes()),
                 "stage1_and_rebuild": seed}
        sources = {p: lab.suite.sha((boot / p).read_bytes()) for p in sorted(PATHS)}
        images = {}
        for name, files in SOURCES.items():
            args = [*checked.STRICT, *files]
            result = subprocess.check_output([compiler, "check", "--json", "--all", *args],
                                             cwd=boot, env={}, timeout=60)
            report = json.loads(result)
            if not report["ok"] or report["diagnostics"]:
                raise ValueError(f"{name} failed strict checks")
            output = root / name
            subprocess.run([compiler, "build", *args, "-o", output], cwd=boot, env={}, check=True, timeout=60)
            data = output.read_bytes()
            lab.check_elf(data, build["target"])
            lab.expect(len(data), report["imageBytes"], name)
            images[name] = lab.identity(data)
        return dict(build=build, sources=sources, images=images, rounds=rounds)


@contextmanager
def protocol(pins, revision, rounds):
    """Allow only Oil input and image pins and the count of complete blocks to vary."""
    build, images, sources = pins["build"], pins["images"], pins["sources"]
    lab.expect(build["revision"], revision, "revision")
    lab.expect(build["target"], "linux-x64", "target")
    lab.expect(build["stage1_and_rebuild"], build["seed"], "compiler rebuild")
    lab.expect(pins["rounds"], rounds, "round count")
    if set(images) != set(SOURCES) or set(sources) != PATHS:
        raise ValueError("expected precisely the five Oil commands and their ordered source lists")
    for image in [build["seed"], build["oil.oil"], *images.values()]:
        if type(image["bytes"]) is not int or image["bytes"] <= 0:
            raise ValueError("invalid image size")
        study.compare.check_hash(image["sha256"], "image")
    for digest in [build["manifest_sha256"], *sources.values()]:
        study.compare.check_hash(digest, "source")

    with patch.multiple(checked, REVISION=revision, BUILD=build, SOURCES=sources, IMAGES=images), \
            checked.checked_builds(), patch.object(lab, "ROUNDS", rounds):
        plan = lab.protocol()
        baseline = study.read(checked.HERE)[0]["plan"]
        for key in baseline.keys() - {"build", "sources", "images", "rounds"}:
            lab.expect(plan[key], baseline[key], key)
        for name in baseline["images"].keys() - SOURCES.keys():
            lab.expect(plan["images"][name], baseline["images"][name], name)
        for path in (Path(__file__), Path(study.__file__), Path(study.compare.__file__)):
            plan["harness"][str(path.relative_to(lab.suite.ROOT))] = lab.suite.sha(path.read_bytes())
        with patch.object(lab, "protocol", return_value=plan):
            yield plan


def verdict(interval):
    low, high = interval
    if high < 0:
        return "Oil faster"
    if low > 0:
        return "Oil slower"
    return "inconclusive"


def markdown(records):
    samples = study.verify(records)
    plan = records[0]["plan"]
    n = plan["rounds"]
    yield f'# Linux x64 command comparisons at `{plan["build"]["revision"]}`'
    yield ""
    yield (f"Wall times in ms, with {n} pairs per comparison and {n // 2} in each relative launch order. "
           "Differences are Oil minus peer. Oil is faster when the entire paired 95% sign interval "
           "falls below zero, slower when it lies above zero and inconclusive otherwise.")
    wins = 0
    for i, (record, tasks) in enumerate(zip(records, samples, strict=True), 1):
        start, end = record["rounds"][0], record["end"]
        load = [row["loadavg"][0] for row in [*record["rounds"], end]]
        yield ""
        yield f"## Run {i}"
        yield ""
        yield (f"{study.stamp(start)} to {study.stamp(end)} UTC including warmups. "
               f"One-minute load ranged from {min(load):.2f} to {max(load):.2f}.")
        for side, peer in (("B", "Blood"), ("N", "Native")):
            yield ""
            yield f"### {peer}"
            yield ""
            yield ("| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | "
                   "Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |")
            yield "|---|---|---:|---:|---:|---:|---:|---:|---|"
            for task, trials in tasks.items():
                name = Path(plan["cases"][task]["commands"][side][0]).name
                row = study.paired(trials, side)
                before, after = row["order"]
                outcome = verdict(row["interval"])
                wins += task in FOCUS and outcome == "Oil faster"
                yield (f'| {task} | {name} | {row["oil"] / 1e6:.4f} | {row["peer"] / 1e6:.4f} '
                       f'| {row["wins"]} / {row["ties"]} / {row["losses"]} '
                       f'| {row["gap"] / 1e6:+.4f} {study.bounds(row["interval"])} '
                       f'| {before / 1e6:+.4f} / {after / 1e6:+.4f} '
                       f'| {study.bounds(row["blocks"])} | {outcome} |')
    total = len(FOCUS) * len(samples) * 2
    yield ""
    yield (f"**{'PASS' if wins == total else 'FAIL'}** — {wins} of {total} intervals favor Oil "
           f"for {', '.join(FOCUS)} across both peers and both runs.")


def save(path, data):
    with path.open("x") as out:
        print(json.dumps(data, separators=(",", ":"), allow_nan=False), file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True, help="local commit hash")
    parser.add_argument("--directory", type=Path, help="pair directory, omit for standalone replay")
    parser.add_argument("--rounds", type=int, default=lab.ROUNDS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", type=Path, metavar="BLOOD_DIR")
    mode.add_argument("--replay", type=Path, metavar="BLOOD_DIR", help="untimed build and output checks")
    args = parser.parse_args()
    if args.rounds < 36 or args.rounds % len(lab.ORDERS):
        parser.error("--rounds must be a multiple of six, at least 36")
    out = args.directory
    if not out and not args.replay:
        parser.error("--directory is required for collection and verification")
    if args.collect and any((out / name).exists() for name in ("pins.json", "run-1.json", "run-2.json")):
        parser.error("choose a fresh output directory")
    if not (args.collect or args.replay) and len(args.revision) == 40:
        # A saved pair can be checked in a shallow checkout with the full hash.
        revision = args.revision
        study.compare.check_hash(revision, "revision", 40)
    else:
        revision = resolve(args.revision)
    if args.collect or not out:
        pins = pin(revision, args.rounds)
    else:
        pins = json.loads((out / "pins.json").read_bytes(), object_pairs_hook=study.compare.unique_keys)
    with protocol(pins, revision, args.rounds) as plan:
        if args.collect:
            out.mkdir(parents=True, exist_ok=True)
            save(out / "pins.json", pins)
            for i, seed in enumerate(lab.SEEDS, 1):
                save(out / f"run-{i}.json", lab.collect(args.collect, seed))
        if out:
            records = study.read(out)
            table = "\n".join(markdown(records))
        if args.replay:
            replay = lab.collect(args.replay)
            lab.expect(replay["rounds"], [], "untimed replay")
            lab.expect(replay["affinity"], [lab.CORE], "affinity")
            outputs = {name: dict.fromkeys("OBN", case["stdout"]["sha256"])
                       for name, case in plan["cases"].items()}
            for key in ("preflight", "postflight"):
                lab.expect(replay[key], outputs, key)
            if out:
                for key in ("plan", "host", "affinity", "preflight", "postflight"):
                    lab.expect(replay[key], records[0][key], f"replay {key}")
        print(table if out else f"{revision} passed strict builds and both untimed output checks.")


if __name__ == "__main__":
    main()
