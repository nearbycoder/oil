"""Validate the saved oawk lookup study, replay its outputs or repeat its timing protocol."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import random
import shutil
from statistics import median
import subprocess
import tempfile
import time

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
groups = import_module("bench.updates.oawk-groups.run")
sha = run.selfhost.sha


def fixtures():
    yield from groups.fixtures()
    logs = b"".join(groups.followup.logs(8000))
    for name, program in [
        ("count_records", "{} END{print NR}"),
        ("counter", "{n++} END{print n}"),
        ("counter_map", '{n[$2]++} END{print n["west"]}'),
        ("sum_map", '{s[$2]+=$3} END{print s["west"]}'),
    ]:
        yield name, [program], logs

    for width in (4, 16, 64):
        prefix = "x" * (width - 4)
        for count in (16, 1024):
            data = b"".join(
                f"{prefix}{i * 37 % count:04} {i % 1000}\n".encode() for i in range(16384)
            )
            yield f"key_{width}_{count}", [
                '{s[$1]+=$2} END{print length(s),s["' + prefix + '0000"]}'
            ], data

    for kind, pattern in [("unsigned", "{}"), ("signed", "-{}"), ("decimal", "-{}.25")]:
        data = b"".join(
            f"acct-{i * 37 % 256} {pattern.format(i % 1000)}\n".encode() for i in range(16384)
        )
        yield f"value_{kind}", ['{s[$1]+=$2} END{print length(s),s["acct-0"]}'], data

    # Both columns identify the same groups. Both scripts read through field three.
    for width in (4, 16, 64):
        prefix = "x" * (width - 4)
        data = b"".join(
            f"{prefix}{i * 37 % 1024:04} {i * 37 % 1024:04} {i % 1000}\n".encode()
            for i in range(16384)
        )
        for field in ("1", "2"):
            yield f"length_{width}_use_{field}", [
                "{s[$" + field + "]+=$3} END{for(k in s){sig+=s[k]*s[k]} print length(s),sig}"
            ], data


def schedule(rows, runs):
    rng = random.Random(run.SEED)
    for i in range(run.WARMUPS + runs):
        for name in rng.sample(list(rows), len(rows)):
            blocks = [rng.sample(run.SIDES, 2), ["gawk"]]
            if "bawk_skip" not in rows[name]:
                blocks.append(["bawk"])
            rng.shuffle(blocks)
            phase = "warmups_ns" if i < run.WARMUPS else "samples_ns"
            yield name, phase, [tool for block in blocks for tool in block]


def statistics(samples):
    # Subtract integer nanoseconds first so conversion to ms rounds only once.
    ns = {k: [[s[k]] for s in samples] for k in samples[0]}
    result = {"median_ms": {k: median(t[0] for t in times) / 1e6 for k, times in ns.items()}}
    for peer in ns:
        if peer == "after":
            continue
        pairs = run.gaps.paired_wall(ns["after"], ns[peer])
        result["after_minus_" + peer] = dict(
            median_ms=pairs["median_ms"] / 1e6,
            ci_ms=[x / 1e6 for x in pairs["interval_95_ms"]],
            wins=pairs["wins"], ties=pairs["ties"],
        )
    return result


def table(rows):
    yield "| Workload | Before | After | Change | Paired ms [95% interval] | Wins | GNU awk | bawk |"
    yield "|---|---:|---:|---:|---:|---:|---:|---:|"
    for name, row in rows.items():
        m, p = row["median_ms"], row["after_minus_before"]
        bawk = f"{m['bawk']:.3f}" if "bawk" in m else "—"
        change = 100 * (m["after"] / m["before"] - 1)
        lo, hi = p["ci_ms"]
        yield (f"| {name} | {m['before']:.3f} | {m['after']:.3f} | {change:+.2f}% | "
               f"{p['median_ms']:+.3f} [{lo:+.3f}, {hi:+.3f}] | {p['wins']} | "
               f"{m['gawk']:.3f} | {bawk} |")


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
    prior = json.loads((HERE.parent / "oawk-groups/samples.json").read_bytes())
    for tool in ("before", "gawk", "bawk"):
        reference = prior["build"]["executables"]["after" if tool == "before" else tool]
        if saved["build"][tool]["sha256"] != reference["sha256"]:
            raise ValueError(f"{tool}: executable changed since grouping study")
    rows = saved["cases"]
    if list(inputs) != list(rows) or list(rows)[:12] != list(prior["cases"]):
        raise ValueError("unexpected fixtures or order")
    for name, (args, payload) in inputs.items():
        row = rows[name]
        expected = dict(args=args, records=payload.count(b"\n"), input_bytes=len(payload),
                        input_sha256=sha(payload), arm64_checked=True, **statistics(row["samples_ns"]))
        if name in prior["cases"]:
            expected["expected"] = prior["cases"][name]["expected_stdout"]
        if any(row[k] != v for k, v in expected.items()):
            raise ValueError(f"{name}: fixture or summary mismatch")
        if len(row["samples_ns"]) != saved["runs"] or len(row["warmups_ns"]) != run.WARMUPS:
            raise ValueError(f"{name}: incorrect trial count")
    trials = {(name, phase): iter(row[phase]) for name, row in rows.items()
              for phase in ("warmups_ns", "samples_ns")}
    for name, phase, tools in schedule(rows, saved["runs"]):
        sample = next(trials[name, phase])
        if list(sample) != tools or any(type(n) is not int or n <= 0 for n in sample.values()):
            raise ValueError(f"{name}: invalid sample or execution order")
    if "\n".join(table(rows)) not in (HERE / "README.md").read_text():
        raise ValueError("README table differs from saved results")
    return saved


def build(work, manifest, saved, bawk):
    for label, pin in manifest["archives"].items():
        root = work / label
        run.selfhost.archive(root, pin["revision"], pin["sha256"])
        for path, digest in pin["sha256"].items():
            if sha((root / path).read_bytes()) != digest:
                raise ValueError(f"archive digest mismatch for {label}/{path}")
    root = work / "compiler/bootstrap"
    checks = [line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]
    for name in ("seeds/oil-linux-x64", "seeds/oil-linux-arm64"):
        if [h for h, p in checks if p == name] != [sha((root / name).read_bytes())]:
            raise ValueError(f"seed mismatch for {name}")
    seed = root / "seeds/oil-linux-x64"
    seed.chmod(0o700)
    tools = {"gawk": Path(shutil.which("gawk")).resolve(), "bawk": bawk.resolve()}
    for name in (*run.SIDES, "arm64"):
        target = "linux-arm64" if name == "arm64" else "linux-x64"
        side = "after" if name == "arm64" else name
        tools[name] = work / ("oawk-" + name)
        subprocess.run([seed, "build", *run.freestanding.SOURCES["oawk"], "-o", tools[name],
                        "--target", target], cwd=work / side / "bootstrap", env={}, check=True)
        run.check_elf(tools[name].read_bytes(), target)
    for name, path in tools.items():
        expected = manifest["arm64"] if name == "arm64" else saved["build"][name]
        if dict(bytes=path.stat().st_size, sha256=sha(path.read_bytes())) != expected:
            raise ValueError(f"executable mismatch for {name}")
    return tools


def replay(work, tools, rows, inputs, emulator):
    for name, (args, payload) in inputs.items():
        (work / name).write_bytes(payload)
        for label in ("gawk", "arm64", *run.SIDES, "bawk"):
            command, env = [tools[label], *args], run.ENV
            if label == "arm64":
                command.insert(0, emulator)
                env = {**os.environ, **run.ENV}
            with (work / name).open("rb") as src:
                result = subprocess.run(command, stdin=src, capture_output=True, env=env, timeout=60)
            if label == "bawk" and "bawk_skip" in rows[name]:
                failure = dict(status=result.returncode, stdout=result.stdout.decode(),
                               stderr=result.stderr.decode())
                if rows[name]["bawk_skip"] != failure:
                    raise ValueError(f"{name}: unexpected bawk result")
            else:
                run.validate("oawk", result, rows[name]["expected"].encode())


def measure(work, tools, saved):
    rows = saved["cases"]
    for row in rows.values():
        row["warmups_ns"], row["samples_ns"] = [], []
    saved["loadavg"] = [os.getloadavg()]
    for name, phase, labels in schedule(rows, saved["runs"]):
        row, trial = rows[name], {}
        for label in labels:
            command = [tools[label], *row["args"]]
            with (work / name).open("rb") as src:
                start = time.perf_counter_ns()
                result = subprocess.run(command, stdin=src, capture_output=True, env=run.ENV)
                trial[label] = time.perf_counter_ns() - start
            run.validate("oawk", result, row["expected"].encode())
        row[phase].append(trial)
    saved["loadavg"].append(os.getloadavg())
    for row in rows.values():
        row.update(statistics(row["samples_ns"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="verify saved data and table offline")
    mode.add_argument("--replay", action="store_true", help="also rebuild and check outputs without timing")
    mode.add_argument("--measure", action="store_true", help="also run a fresh study and emit JSON")
    parser.add_argument("--bawk", type=Path, default=shutil.which("bawk"))
    parser.add_argument("--core", type=int, default=13)
    args = parser.parse_args()
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    inputs = {name: (flags, data) for name, flags, data in fixtures()}
    saved = check(manifest, inputs)
    if args.check:
        print("Verified fixtures, execution order, paired statistics and table for all 31 cases.")
        return
    emulator = os.environ.get("QEMU_AARCH64")
    if not emulator or not args.bawk or not shutil.which("gawk"):
        parser.error("set QEMU_AARCH64 and supply the matching gawk and bawk executables")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        tools = build(work, manifest, saved, args.bawk)
        replay(work, tools, saved["cases"], inputs, emulator)
        if args.measure:
            saved["core"] = args.core
            del saved["revision"]
            saved["revisions"] = {k: v["revision"] for k, v in manifest["archives"].items()}
            measure(work, tools, saved)
            print(json.dumps(saved, indent=2))
        else:
            print("Verified all pinned binaries and replayed all 31 cases on x64 and ARM64.")


if __name__ == "__main__":
    main()
