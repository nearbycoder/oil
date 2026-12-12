"""Time freestanding Oil tools from two trusted local commits against native tools."""

import argparse
import fnmatch
import hashlib
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from bench import freestanding, gaps, selfhost
from bootstrap.tests.targets.check_elf import check_elf

SEED = 73547
WARMUPS = 2
SIDES = ("before", "after")
ENV = {"LC_ALL": "C", "TZ": "UTC"}
# Each Oil command and its native reference get identical arguments.
CASES = {
    "ofd": ("fd", ["-j", "1", "-H", "-I", "-t", "f", "-g", "*.rs", "."], None),
    "ogrep": ("rg", ["-Eutf-8", "-Fc", "needle"], "source"),
    "oawk": ("awk", ["{s+=$3} END{print s}"], "table"),
    "ojq": ("jq", [".ok"], "events"),
    "odu": ("du", ["-skl", "--exclude=*.r?", "."], None),
}
TREE_SIDE = 128
ROWS = 150_000


def resolve(revision):
    return subprocess.check_output(
        [
            "git",
            "--no-replace-objects",
            "rev-parse",
            "--verify",
            "--end-of-options",
            revision + "^{commit}",
        ],
        cwd=selfhost.ROOT,
        text=True,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    ).strip()


def build(dest, revision):
    """Only execute the manifest-checked seed and outputs of the trusted revision."""
    files = {"SHA256SUMS", "seeds/oil-linux-x64", "oil.oil"}
    for name in CASES:
        files.update(freestanding.SOURCES[name])
    selfhost.archive(dest, revision, {"bootstrap/" + f for f in files})
    root = dest / "bootstrap"
    seed = root / "seeds/oil-linux-x64"
    digest = selfhost.sha(seed.read_bytes())
    manifest = (root / "SHA256SUMS").read_text().splitlines()
    checksums = [line.split() for line in manifest]
    if [h for h, p in checksums if p == "seeds/oil-linux-x64"] != [digest]:
        raise ValueError(f"{revision}: seed checksum mismatch")
    seed.chmod(0o700)
    compiler = dest / "oil"
    subprocess.run(
        [seed, "build", "oil.oil", "-o", compiler], check=True, cwd=root, env={}
    )
    if compiler.read_bytes() != seed.read_bytes():
        raise ValueError(f"{revision}: compiler did not reproduce the seed")
    sources = {}
    for tool in CASES:
        paths = freestanding.SOURCES[tool]
        sources[tool] = {p: selfhost.sha((root / p).read_bytes()) for p in paths}
        subprocess.run(
            [compiler, "build", *paths, "-o", dest / tool], check=True, cwd=root, env={}
        )
        check_elf((dest / tool).read_bytes(), "linux-x64")
    return {"compiler_sha256": digest, "source_sha256": sources}


def allocated(tree):
    blocks = 0
    for directory, _, files in os.walk(tree):
        blocks += os.stat(directory).st_blocks
        for name in files:
            if not fnmatch.fnmatchcase(name, "*.r?"):
                blocks += os.stat(os.path.join(directory, name)).st_blocks
    return f"{(blocks + 1) // 2}\t.\n".encode()


def fixtures(work):
    """Generate independent oracles for the exact inputs, including directory blocks."""
    tree = work / "tree"
    tree.mkdir()
    listing = []
    manifest = hashlib.sha256()
    for i in range(TREE_SIDE):
        folder = tree / f"pkg{i:03}"
        folder.mkdir()
        for j in range(TREE_SIDE):
            ext = ("rs", "md", "oil", "txt", "rs", "rb", "rust", "toml")[(i + j) % 8]
            path = folder / f"part{j:03}.{ext}"
            name = f"./{folder.name}/{path.name}\n".encode()
            contents = hashlib.shake_256(name).digest(4096)
            path.write_bytes(contents)
            manifest.update(name + contents)
            if ext == "rs":
                listing.append(name)
    subprocess.run(["sync", "-f", tree], check=True)
    inputs = {
        "tree": {
            "files": TREE_SIDE**2,
            "bytes": TREE_SIDE**2 * 4096,
            "sha256": manifest.hexdigest(),
        }
    }
    hits = total = 0
    projection = bytearray()
    with (
        (work / "source").open("wb") as source,
        (work / "table").open("wb") as table,
        (work / "events").open("wb") as events,
    ):
        for i in range(ROWS):
            match = i % 1000 == 0
            hits += match
            text = "needle" if match else "café" if i % 97 == 0 else "sample"
            source.write(f"fn item_{i}() {{ check({text}); }}\n".encode())
            value = i % 1000
            total += value
            table.write(f"  item{i}  \tgroup{i % 17}\t {value}   units\n".encode())
            ok = ("true", "false", "null")[i % 3]
            events.write(f'{{"id":{i},"ok":{ok}}}\n'.encode())
            projection.extend((ok + "\n").encode())
    for name in ("source", "table", "events"):
        data = (work / name).read_bytes()
        inputs[name] = {"rows": ROWS, "bytes": len(data), "sha256": selfhost.sha(data)}
    expected = {
        "ofd": b"".join(sorted(listing)),
        "ogrep": f"{hits}\n".encode(),
        "oawk": f"{total}\n".encode(),
        "ojq": bytes(projection),
        "odu": allocated(tree),
    }
    return inputs, expected


def validate(key, result, expected):
    if result.returncode or result.stderr:
        raise ValueError(
            f"{key}: exit {result.returncode}, stderr {result.stderr[:160]!r}"
        )
    out = result.stdout
    if key == "ofd":
        # Preserve duplicates, empty lines and the final newline when sorting.
        if not out.endswith(b"\n"):
            raise ValueError("ofd: unterminated record")
        out = b"\n".join(sorted(out[:-1].split(b"\n"))) + b"\n"
    if out != expected:
        raise ValueError(
            f"{key}: stdout {selfhost.sha(out)} != {selfhost.sha(expected)}"
        )


def invoke(work, tool, command):
    source = CASES[tool][2]
    path = work / source if source else Path(os.devnull)
    cwd = work / "tree"
    with path.open("rb") as stdin:
        start = time.perf_counter_ns()
        result = subprocess.run(
            command, cwd=cwd, stdin=stdin, env=ENV, capture_output=True, check=False
        )
        elapsed = time.perf_counter_ns() - start
    return elapsed, result


def blood_hashes():
    saved = json.loads((selfhost.ROOT / "bench/results/freestanding.json").read_bytes())
    return {
        name: tool["executable_sha256"]
        for row in saved["results"].values()
        for name, tool in row["tools"].items()
        if name.startswith("b")
    }


def participants(work, tool, revisions, expected, blood_dir, pins):
    native, flags, source = CASES[tool]
    blood = "b" + tool[1:]
    tools = {}
    commands = {}

    def add(label, path, args):
        image = path.read_bytes()
        if label in SIDES:
            version = revisions[label]
        else:
            version = subprocess.check_output(
                [path, "--version"], env=ENV, text=True
            ).splitlines()[0]
        commands[label] = [path, *args]
        tools[label] = {
            "command": [path.name, *args],
            "version": version,
            "executable_sha256": selfhost.sha(image),
            "executable_bytes": len(image),
            "samples_ns": [],
            "warmups_ns": [],
        }

    for side in SIDES:
        add(side, work / side / tool, flags)
    ref = shutil.which(native, path=os.defpath) or shutil.which(native)
    if not ref:
        raise ValueError(f"missing native reference {native}")
    add(native, Path(ref).absolute(), flags)
    candidate = shutil.which(blood, path=str(blood_dir) if blood_dir else None)
    reason = None
    if not candidate:
        reason = "not installed"
    elif selfhost.sha(Path(candidate).read_bytes()) != pins[blood]:
        reason = "executable differs from pinned Blood version"
    else:
        args = (
            ["-j", "1", "-skl", "--exclude", "*.r?", "."] if blood == "bdu" else flags
        )
        candidate = Path(candidate).absolute()
        _, probe = invoke(work, tool, [candidate, *args])
        try:
            validate(tool, probe, expected)
        except ValueError as error:
            reason = f"unsupported command or output: {error}"
        else:
            add(blood, candidate, args)
    row = {
        "native": native,
        "blood": blood if blood in tools else None,
        "blood_skip": reason,
        "input": source or "tree",
        "output_bytes": len(expected),
        "output_sha256": selfhost.sha(expected),
        "tools": tools,
    }
    return row, commands


def schedule(results, rounds):
    rng = random.Random(SEED)
    order = []
    for _ in range(rounds):
        jobs = []
        for key in rng.sample(list(CASES), len(CASES)):
            row = results[key]
            # The two Oil executions always stay adjacent.
            groups = [rng.sample(SIDES, 2), [row["native"]]]
            if row["blood"]:
                groups.append([row["blood"]])
            rng.shuffle(groups)
            jobs.extend(f"{key}/{label}" for group in groups for label in group)
        order.append(jobs)
    return order


def measure(work, revisions, runs, core, blood_dir=None):
    compilers = {side: build(work / side, rev) for side, rev in revisions.items()}
    inputs, oracles = fixtures(work)
    results, commands = {}, {}
    pins = blood_hashes()
    for name in CASES:
        results[name], commands[name] = participants(
            work, name, revisions, oracles[name], blood_dir, pins
        )
    order = schedule(results, runs + WARMUPS)
    env = selfhost.host(core)
    env["filesystem"] = subprocess.check_output(
        ["stat", "-fc", "%T", work], text=True
    ).strip()
    env["child_environment"] = ENV
    env["loadavg_start"] = os.getloadavg()
    for i, jobs in enumerate(order):
        for job in jobs:
            name, label = job.split("/")
            elapsed, result = invoke(work, name, commands[name][label])
            try:
                validate(name, result, oracles[name])
            except ValueError as exc:
                raise ValueError(f"round {i + 1} {job}: {exc}") from exc
            field = "warmups_ns" if i < WARMUPS else "samples_ns"
            results[name]["tools"][label][field].append(elapsed)
    env["loadavg_end"] = os.getloadavg()
    if allocated(work / "tree") != oracles["odu"]:
        raise ValueError("tree allocation changed during measurement")
    for row in results.values():
        tools = row["tools"]
        for tool in tools.values():
            tool["median_ms"] = statistics.median(tool["samples_ns"]) / 1e6
        before, after = ([[n / 1e6] for n in tools[s]["samples_ns"]] for s in SIDES)
        row["paired_after_minus_before"] = gaps.paired_wall(after, before)
    return {
        "schema": "oil.agent.commands.v1",
        "revisions": revisions,
        "compilers": compilers,
        "environment": env,
        "clock": "perf_counter_ns",
        "random_seed": SEED,
        "runs": runs,
        "warmups": WARMUPS,
        "order": order,
        "inputs": inputs,
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", default="07b14d6ead15143dac2b9739de4f89408eaf2653")
    parser.add_argument("--after", required=True, help="trusted local commit")
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--runs", type=int, default=31)
    parser.add_argument(
        "--blood-dir", type=Path, help="look here for pinned binaries instead of PATH"
    )
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("requires Linux x86-64")
    previous = os.sched_getaffinity(0)
    if args.core not in previous or args.runs < 1:
        parser.error("choose an available CPU and a positive number of runs")
    try:
        revisions = {"before": resolve(args.before), "after": resolve(args.after)}
        os.sched_setaffinity(0, {args.core})
        with tempfile.TemporaryDirectory(prefix="oil-commands-") as tmp:
            report = measure(Path(tmp), revisions, args.runs, args.core, args.blood_dir)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    finally:
        os.sched_setaffinity(0, previous)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
