"""Measure freestanding ojq ordering on Linux x64 after checking both Linux targets."""

import argparse
import json
import os
import random
import shutil
import statistics
import subprocess
import tempfile
import time
from importlib import import_module
from pathlib import Path

from bench.agent.commands import run

prior = import_module("bench.updates.ojq-followup.run")
REVISION = "c4a08aab07568a1df8e7ccb795de5694ee0448f4"
CHANGED = {"tools/ojq/" + p for p in ("builtins.oil", "expression.oil", "output.oil")}
SEED = 89071
sha = run.selfhost.sha


def fixtures():
    original = json.loads(Path(prior.__file__).with_name("samples.json").read_bytes())["cases"]
    for name, args, data in prior.fixtures():
        if sha(data) != original[name]["input_sha256"] or args != original[name]["args"]:
            raise ValueError(f"{name}: changed input or filter since the first ordering study")
        yield name, args, data
    rng = random.Random(29716)
    width, rows = prior.WIDTH, prior.ROWS

    def arrays(make):
        return b"".join(
            b"[" + b",".join(make(i) for i in range(width)) + b"]\n" for _ in range(rows)
        )

    # Ties in the reversed input must preserve descending IDs.
    yield "stable", ["-c", "reverse | sort_by(.time)"], arrays(
        lambda i: b'{"id":%d,"time":%d}' % (i, rng.randrange(5))
    )
    # Equal numeric values have distinct spellings. Some unequal values
    # also agree for nine significant digits, or round to the same double.
    values = (
        b"1 1.0 1.000000000 -0.0 0 0.00 -12.300 -123e-1 9007199254740992 "
        b"9007199254740993 1.2345678901 1.2345678902 1.23456789 1.23456789000"
    ).split()
    yield "precision", ["-c", "unique"], arrays(lambda _: rng.choice(values))
    ids = [rng.randrange(10**7, 10**8) for _ in range(width * rows)]
    yield "large", ["-c", "sort"], json.dumps(ids, separators=(",", ":")).encode() + b"\n"

    # Exercise ordinary structural equality without sorting.
    pairs = (
        b"[0,-0.0]", b"[1.0000,1e0]", b"[9007199254740992,9007199254740993]",
        b'[{"a":1,"b":2},{"b":2,"a":1}]', b'["abcde0","abcde1"]', b"[[1,2],[1,2,0]]",
    )
    yield "equality", ["-c", ".[0] == .[1]"], b"".join(
        rng.choice(pairs) + b"\n" for _ in range(width * rows)
    )


def build(work, blood_dir, emulator):
    paths = run.freestanding.SOURCES["ojq"]
    files = {*paths, "SHA256SUMS", "seeds/oil-linux-x64"}
    run.selfhost.archive(work, REVISION, {"bootstrap/" + p for p in files})
    root = work / "bootstrap"
    compiler = root / "seeds/oil-linux-x64"
    digest = sha(compiler.read_bytes())
    manifest = [line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]
    if [h for h, p in manifest if p == "seeds/oil-linux-x64"] != [digest]:
        raise ValueError("compiler checksum mismatch")
    compiler.chmod(0o700)
    info = {"baseline": REVISION, "compiler_sha256": digest, "sources": {}}
    tools = {}
    for side in run.SIDES:
        sources = {
            p: run.selfhost.ROOT / "bootstrap" / p if side == "after" and p in CHANGED else root / p
            for p in paths
        }
        info["sources"][side] = {p: sha(s.read_bytes()) for p, s in sources.items()}
        for arch in ("linux-x64", "linux-arm64"):
            name = side if arch == "linux-x64" else side + "-arm64"
            tools[name] = work / name
            subprocess.run(
                [compiler, "build", *sources.values(), "-o", tools[name], "--target", arch],
                env={}, check=True,
            )
            run.check_elf(tools[name].read_bytes(), arch)
    tools["jq"] = Path(shutil.which("jq")).resolve()
    tools["bjq"] = (blood_dir / "bjq").resolve()
    if sha(tools["bjq"].read_bytes()) != run.blood_hashes()["bjq"]:
        raise ValueError("bjq differs from the pinned Blood binary")
    info["versions"] = {
        label: subprocess.check_output([binary, "--version"], text=True).splitlines()[0]
        for label, binary in (("jq", tools["jq"]), ("bjq", tools["bjq"]), ("qemu", emulator))
    }
    info["executables"] = {
        k: {"bytes": p.stat().st_size, "sha256": sha(p.read_bytes())}
        for k, p in {**tools, "qemu": emulator}.items()
    }
    return tools, info


def invoke(work, command, env=run.ENV):
    return subprocess.run(
        command, cwd=work, stdin=subprocess.DEVNULL, env=env, capture_output=True, check=False
    )


def preflight(work, tools, emulator):
    expected, cases = {}, {}
    guest_env = dict(run.ENV)
    if "LD_LIBRARY_PATH" in os.environ:
        guest_env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
    for name, args, data in fixtures():
        filename = name + ".jsonl"
        (work / filename).write_bytes(data)
        args = [*args, filename]
        oracle = invoke(work, [tools["jq"], *args])
        run.validate("ojq", oracle, oracle.stdout)
        expected[name] = oracle.stdout
        for side in run.SIDES:
            native = invoke(work, [tools[side], *args])
            guest = invoke(work, [emulator, tools[side + "-arm64"], *args], guest_env)
            run.validate("ojq", native, oracle.stdout)
            run.validate("ojq", guest, oracle.stdout)
        probe = invoke(work, [tools["bjq"], *args])
        skip = None
        try:
            run.validate("ojq", probe, oracle.stdout)
        except ValueError as error:
            skip = {
                "reason": str(error), "exit": probe.returncode, "output_bytes": len(probe.stdout),
                "output_sha256": sha(probe.stdout), "stdout_prefix": repr(probe.stdout[:120]),
                "jq_prefix": repr(oracle.stdout[:120]),
            }
        cases[name] = {
            "args": args, "input_bytes": len(data), "input_sha256": sha(data),
            "output_bytes": len(oracle.stdout), "output_sha256": sha(oracle.stdout),
            "bjq_skip": skip, "warmups_ns": [], "samples_ns": [],
        }
    return expected, cases


def measure(work, tools, emulator, rounds):
    expected, cases = preflight(work, tools, emulator)
    rng = random.Random(SEED)
    for i in range(rounds + run.WARMUPS):
        for name in rng.sample(list(cases), len(cases)):
            row = cases[name]
            groups = [rng.sample(run.SIDES, 2), ["jq"]]
            if row["bjq_skip"] is None:
                groups.append(["bjq"])
            rng.shuffle(groups)
            trial = {}
            for group in groups:
                for label in group:
                    command = [tools[label], *row["args"]]
                    start = time.perf_counter_ns()
                    result = invoke(work, command)
                    trial[label] = time.perf_counter_ns() - start
                    run.validate("ojq", result, expected[name])
            row["warmups_ns" if i < run.WARMUPS else "samples_ns"].append(trial)
    for row in cases.values():
        samples = row["samples_ns"]
        ms = {label: [[t[label] / 1e6] for t in samples] for label in samples[0]}
        row["median_ms"] = {k: statistics.median(t[0] for t in v) for k, v in ms.items()}
        row["before_minus_jq"] = run.gaps.paired_wall(ms["before"], ms["jq"])
        for peer in ("before", "jq", "bjq"):
            if peer in ms:
                row["after_minus_" + peer] = run.gaps.paired_wall(ms["after"], ms[peer])
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, default=14)
    parser.add_argument("--runs", type=int, default=31)
    parser.add_argument("--blood-dir", type=Path, required=True)
    parser.add_argument("--qemu", type=Path, default=os.getenv("QEMU_AARCH64"))
    args = parser.parse_args()
    if not args.qemu or args.core not in os.sched_getaffinity(0) or args.runs < 6:
        parser.error("supply QEMU_AARCH64 or --qemu, an available core and at least six rounds")
    os.sched_setaffinity(0, {args.core})
    emulator = args.qemu.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        tools, info = build(work, args.blood_dir, emulator)
        report = {
            "build": info, "host": run.selfhost.host(args.core),
            "filesystem": subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
            "child_environment": run.ENV, "clock": "perf_counter_ns", "random_seed": SEED,
            "runs": args.runs, "warmups": run.WARMUPS,
            "cases": measure(work, tools, emulator, args.runs),
        }
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
