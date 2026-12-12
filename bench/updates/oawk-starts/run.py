"""Check, replay or repeat the 50-case freestanding oawk regex study."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
lookup = import_module("bench.updates.oawk-lookup.run")
sha = run.selfhost.sha

GROUPS = {
    "mixed_totals": "^ERROR|timeout",
    "branches_totals": "ERROR|WARN|timeout",
    "shared_totals": "ERROR|time|timeout|^WARN",
    "nullable_totals": "ERROR|time|t?x",
    "group_totals": "^(ERROR|WARN)|timeout",
}
SUMS = {
    "branches": "ERROR|WARN|timeout",
    "shared": "ERROR|time|timeout|^WARN",
    "tail": "ERROR$|status=timeout",
    "prefix": "status=(retry|timeout)",
    "empty": "^(ERROR|WARN)|$",
    "class": "^WARN|[tu]imeout",
    "allanchors": "^ERROR|^WARN",
    "case": "^error|tIMEOUT",
    "disagree": "^ERROR|timeout|tx",
    "any_suffix": "^WARN|t|timeout",
    "rare": "^WARN|rejected|overdue",
    "word": r"^WARN|timeout\y",
}


def fixtures():
    yield from lookup.fixtures()
    data = b"".join(lookup.groups.followup.logs(8000))
    groups = '{s[$2]+=$3} END{print s["west"],s["east"],s["south"]}'
    for name, pattern in GROUPS.items():
        yield name, [f"/{pattern}/ " + groups], data
    for name, pattern in SUMS.items():
        flags = ["-v", "IGNORECASE=1"] if name == "case" else []
        yield name, [*flags, f"/{pattern}/ " + "{s+=$3} END{print s+0}"], data
    yield "dense", ["/abc|^x/ {n++} END{print n+0}"], (b"abd" * 32 + b"!\n") * 1000
    yield "dynamic", [
        '{p=NR%2 ? "^WARN|timeout" : "^ERROR|retry"; if (match($0,p)) s+=$3} END{print s}'
    ], data


def reference(name, data):
    """Compute expected output for the 19 additional cases without an awk executable."""
    if name == "dense":
        return f"{sum(b'abc' in line or line.startswith(b'x') for line in data.splitlines())}\n"
    if name == "dynamic":
        patterns = (re.compile(b"^ERROR|retry"), re.compile(b"^WARN|timeout"))
    else:
        # Only existence matters here. GNU awk's word boundary is \y.
        pattern = (GROUPS.get(name) or SUMS[name]).replace(r"\y", r"\b")
        patterns = (re.compile(pattern.encode(), re.I if name == "case" else 0),)
    totals = {b"west": 0, b"east": 0, b"south": 0}
    for nr, line in enumerate(data.splitlines(), 1):
        if patterns[nr % len(patterns)].search(line):
            _, region, amount, _ = line.split(maxsplit=3)
            totals[region] += int(amount)
    if name in GROUPS:
        return " ".join(map(str, totals.values())) + "\n"
    return f"{sum(totals.values())}\n"


def binary_table(build):
    yield "| Executable | Bytes | SHA-256 |"
    yield "|---|---:|---|"
    for key in ("before", "after", "before-arm64", "after-arm64", "gawk", "bawk"):
        yield f"| `{key}` | {build[key]['bytes']:,} | `{build[key]['sha256']}` |"


def check(manifest, inputs):
    data = (HERE / "samples.json").read_bytes()
    if sha(data) != manifest["samples_sha256"]:
        raise ValueError("saved sample digest mismatch")
    saved = json.loads(data)
    for key, value in dict(revision=manifest["measured_checkout"], seed=run.SEED, env=run.ENV,
                           core=13, warmups=run.WARMUPS, runs=51).items():
        if saved[key] != value:
            raise ValueError(f"unexpected {key}")
    for path, digest in manifest["archives"]["before"]["sha256"].items():
        if path.startswith("bench/") and sha((run.selfhost.ROOT / path).read_bytes()) != digest:
            raise ValueError(f"prior fixture changed at {path}")
    prior = json.loads((lookup.HERE / "samples.json").read_bytes())
    for tool in ("before", "gawk", "bawk"):
        if saved["build"][tool] != prior["build"]["after" if tool == "before" else tool]:
            raise ValueError(f"{tool}: executable changed since the lookup study")

    rows = saved["cases"]
    if len(rows) != 50 or list(rows) != list(inputs) or list(rows)[:31] != list(prior["cases"]):
        raise ValueError("unexpected fixtures or order")
    excluded = {
        "nested": prior["cases"]["nested"]["bawk_skip"],
        "case": dict(status=0, stdout="0\n", stderr=""),
        "word": dict(status=0, stdout="538809\n", stderr=""),
    }
    for name, (args, payload) in inputs.items():
        row = rows[name]
        if len(row["samples_ns"]) != saved["runs"] or len(row["warmups_ns"]) != run.WARMUPS:
            raise ValueError(f"{name}: incorrect trial count")
        expected = dict(args=args, records=payload.count(b"\n"), input_bytes=len(payload),
                        input_sha256=sha(payload))
        if name in prior["cases"]:
            old = prior["cases"][name]
            if any(old[key] != value for key, value in expected.items()):
                raise ValueError(f"{name}: prior fixture mismatch")
            expected["expected"] = old["expected"]
        else:
            expected["expected"] = reference(name, payload)
        if name in excluded:
            expected["bawk_skip"] = excluded[name]
        if row != dict(expected, samples_ns=row["samples_ns"], warmups_ns=row["warmups_ns"],
                       **lookup.statistics(row["samples_ns"])):
            raise ValueError(f"{name}: fixture, exclusion, output or summary mismatch")

    trials = {(name, phase): iter(row[phase]) for name, row in rows.items()
              for phase in ("warmups_ns", "samples_ns")}
    for name, phase, tools in lookup.schedule(rows, saved["runs"]):
        trial = next(trials[name, phase])
        if list(trial) != tools or any(type(n) is not int or n <= 0 for n in trial.values()):
            raise ValueError(f"{name}: invalid sample or execution order")
    readme = (HERE / "README.md").read_text()
    for table in (lookup.table(rows), binary_table(saved["build"])):
        if "\n".join(table) not in readme:
            raise ValueError("README table differs from saved data")
    return saved


def build(work, manifest, saved, bawk):
    for label, pin in manifest["archives"].items():
        folder = work / label
        run.selfhost.archive(folder, pin["revision"], pin["sha256"])
        for path, digest in pin["sha256"].items():
            if sha((folder / path).read_bytes()) != digest:
                raise ValueError(f"archive digest mismatch for {label}/{path}")
    root = work / "compiler/bootstrap"
    checks = [line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]
    for name in ("seeds/oil-linux-x64", "seeds/oil-linux-arm64"):
        if [h for h, p in checks if p == name] != [sha((root / name).read_bytes())]:
            raise ValueError(f"seed mismatch for {name}")
    seed = root / "seeds/oil-linux-x64"
    seed.chmod(0o700)
    tools = {"gawk": Path(shutil.which("gawk")).resolve(), "bawk": bawk.resolve()}
    for side in run.SIDES:
        for cpu in ("x64", "arm64"):
            label = side if cpu == "x64" else side + "-arm64"
            target = f"linux-{cpu}"
            tools[label] = work / ("oawk-" + label)
            subprocess.run([seed, "build", *run.freestanding.SOURCES["oawk"], "-o", tools[label],
                            "--target", target], cwd=work / side / "bootstrap", env={}, check=True)
            run.check_elf(tools[label].read_bytes(), target)
    for label, path in tools.items():
        if dict(bytes=path.stat().st_size, sha256=sha(path.read_bytes())) != saved["build"][label]:
            raise ValueError(f"executable mismatch for {label}")
    return tools


def replay(work, tools, rows, inputs, emulator):
    for name, (args, payload) in inputs.items():
        (work / name).write_bytes(payload)
        for label, tool in tools.items():
            command, env = [tool, *args], run.ENV
            if label.endswith("-arm64"):
                command.insert(0, emulator)
                env = {**os.environ, **run.ENV}
            with (work / name).open("rb") as src:
                result = subprocess.run(command, stdin=src, capture_output=True, env=env, timeout=60)
            if label == "bawk" and "bawk_skip" in rows[name]:
                failure = dict(status=result.returncode, stdout=result.stdout.decode(),
                               stderr=result.stderr.decode())
                if failure != rows[name]["bawk_skip"]:
                    raise ValueError(f"{name}: unexpected bawk result")
            else:
                run.validate("oawk", result, rows[name]["expected"].encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="verify saved evidence offline")
    mode.add_argument("--replay", action="store_true", help="also rebuild and replay without timing")
    mode.add_argument("--measure", action="store_true", help="also repeat the study and emit JSON")
    parser.add_argument("--bawk", type=Path, default=shutil.which("bawk"))
    parser.add_argument("--core", type=int, default=13, help="logical CPU for --measure")
    args = parser.parse_args()
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    inputs = {name: (flags, data) for name, flags, data in fixtures()}
    saved = check(manifest, inputs)
    if args.check:
        print("Verified 50 fixtures and outputs, exclusions, trial orders, statistics and tables.")
        return
    emulator = os.environ.get("QEMU_AARCH64")
    if not emulator or not args.bawk or not shutil.which("gawk"):
        parser.error("set QEMU_AARCH64 and supply the matching gawk and bawk executables")
    if args.measure:
        os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        tools = build(work, manifest, saved, args.bawk)
        replay(work, tools, saved["cases"], inputs, emulator)
        if args.measure:
            saved["core"] = args.core
            del saved["revision"]
            saved["revisions"] = {k: v["revision"] for k, v in manifest["archives"].items()}
            lookup.measure(work, tools, saved)
            print(json.dumps(saved, indent=2))
        else:
            print("Verified six executables and replayed 50 cases on Linux x64 and ARM64.")


if __name__ == "__main__":
    main()
