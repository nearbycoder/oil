"""Pair two pinned ocheck builds on the same frames, flags and Linux x64 compiler."""

import argparse
import json
import os
import platform
import random
import signal
import struct
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path

from bench import selfhost
from bench.agent.changes import run as client
from bench.agent.regression import compare

study = import_module("bench.agent.body-reuse.run")
SAVED = Path(__file__).with_name("linux-x64.json")
BASE = "8d822e80b956ea03289a95ef103cd54b53533f49"
AFTER = "1f625e79159df3463e4bed782c8ff5211ced0b6c"
# SHA-256 of the sorted, compact JSON map of checker file digests.
# The measured report predates the Git ID for the updated checker.
AFTER_SHA256 = "ed3d0502c4253b86473896303131748c767e9d892a0b58c25cfd5f09d1198b6a"
FILES = ("build.sh", "builder.oil", "checker.oil", "oneshot.oil", "prepare.oil",
         "reuse.oil", "single.oil", "verify.py")
RUNS, WARMUPS, RANDOM_SEED = 101, 2, 73547
NAMES = (*study.CASES, "record", "option")
MODES = {"default": [], "stats": ["--stats"]}
JOBS = [f"{name}/{mode}" for name in NAMES for mode in MODES]
ERROR_SITES = {
    "smoke": ("name", b"pront(total)"),
    "distance": ("range", b"/ 0;"),
    "opaste": ("name", b"op_parallez()"),
    "packet": ("check", b"report(packet)"),
    "record": ("range", b"/00}"),
    "option": ("range", b"/00}"),
}


def ineligible(name):
    """Same 500 small bodies, excluded at the prefix or by a local expression."""
    functions = b"".join(f"fn f{i}()->u64{{{i}/2}}".encode() for i in range(500))
    if name == "record":
        source = b"record R(n:u64);" + functions + b"fn main()->unit{let n=R(f250());}"
    else:
        source = functions + b"fn main()->unit{let n=some(f250());}"
    edit = source.replace(b"{250/2}", b"{250/3}")
    resize = source.replace(b"{250/2}", b"{250/10}")
    error = resize.replace(b"{250/10}", b"{250/00}")
    return dict(zip(study.PHASES, (source, source, edit, resize, error, resize), strict=True))


def skips(name, phase):
    if name in study.CASES:
        return study.skips(name, phase)
    return None if phase == "error" else 0


def prepare(work):
    helpers = (client, study, compare, selfhost)
    helper_paths = [Path(m.__file__).relative_to(selfhost.ROOT).as_posix() for m in helpers]
    common = {"bootstrap/SHA256SUMS", study.COMPILER, study.SEED, *helper_paths,
              *(case[0] for case in study.CASES.values())}
    checker = {f"{study.CHECKER}/{p}" for p in FILES}
    folders = {"before": work / study.CHECKER, "after": work / "bootstrap/tools/after"}
    # Both build scripts resolve ../../oil.oil and ../../seeds relative
    # to their own folder. Place the two checkers beside each other.
    selfhost.archive(work, AFTER, checker)
    folders["before"].rename(folders["after"])
    selfhost.archive(work, BASE, common | checker)
    for path in helper_paths:
        if (work / path).read_bytes() != (selfhost.ROOT / path).read_bytes():
            raise ValueError(f"study helper changed: {path}")
    hashes = {path: selfhost.sha((work / path).read_bytes()) for path in sorted(common)}
    manifest = (work / "bootstrap/SHA256SUMS").read_text().splitlines()
    if manifest.count(f"{hashes[study.SEED]}  seeds/oil-linux-x64") != 1:
        raise ValueError("seed checksum mismatch")
    checker_hashes = {side: {p: selfhost.sha((folder / p).read_bytes()) for p in FILES}
                      for side, folder in folders.items()}
    manifest_bytes = json.dumps(checker_hashes["after"], sort_keys=True, separators=(",", ":")).encode()
    if selfhost.sha(manifest_bytes) != AFTER_SHA256:
        raise ValueError("updated checker source changed")
    sources = {name: study.edits(name, (work / study.CASES[name][0]).read_bytes())
               if name in study.CASES else ineligible(name) for name in NAMES}
    frames = {name: {phase: {"bytes": len(src), "sha256": selfhost.sha(src), "skipped": skips(name, phase)}
                     for phase, src in seq.items()} for name, seq in sources.items()}
    return folders, sources, {"base_commit": BASE, "after_checker_sha256": AFTER_SHA256, "common_sha256": hashes,
                              "checker_sha256": checker_hashes, "frames": frames}


def build(work, folders):
    seed = work / study.SEED
    seed.chmod(0o700)
    subprocess.run([seed, "build", work / study.COMPILER, "-o", work / "fresh"], env=client.ENV, check=True)
    if (work / "fresh").read_bytes() != seed.read_bytes():
        raise ValueError("compiler did not reproduce the seed")
    verified = {}
    for side, folder in folders.items():
        exe = work / side
        subprocess.run(["bash", folder / "build.sh", exe], env=client.ENV, check=True)
        # Both binaries must pass the expanded suite, including stale diagnostics.
        verified[side] = subprocess.check_output(
            [sys.executable, "-IB", folders["after"] / "verify.py", exe, seed], env=client.ENV, timeout=60
        ).decode().strip()
    return {"verified": verified, "binary_sha256": {
        p: selfhost.sha((work / p).read_bytes()) for p in ("fresh", *compare.SIDES)
    }}


def expected_lines(name, sequence, fresh):
    stats = []
    for (phase, src), line in zip(sequence.items(), fresh, strict=True):
        doc = json.loads(line, object_pairs_hook=compare.unique_keys)
        if line.count(b"\n") != 1 or not line.endswith(b"\n") or doc["schema"] != "oil.check.v1":
            raise ValueError("invalid seed response")
        if phase == "error":
            error = study.CASES[name][-1] if name in study.CASES else "possible division by zero"
            code, site = ERROR_SITES[name]
            if src.count(site) != 1:
                raise ValueError("ambiguous error site")
            offset = src.index(site)
            issue = {"code": code, "message": error, "file": client.LABEL, "byte": offset,
                     "combinedByte": offset, "line": 1 + src.count(b"\n", 0, offset),
                     "column": offset - src.rfind(b"\n", 0, offset)}
            if doc["ok"] is not False or doc["diagnostics"] != [issue]:
                raise ValueError("missing or stale fresh diagnostic")
            stats.append(line)
        else:
            count = study.CASES[name][1] if name in study.CASES else 501
            if (doc["ok"] is not True or doc["count"] != count or doc["diagnostics"]
                    or doc["sourceBytes"] != len(src) or line.count(b'"reused":0') != 1):
                raise ValueError("unexpected fresh success")
            stats.append(line.replace(b'"reused":0', f'"reused":{skips(name, phase)}'.encode()))
    if fresh[0] != fresh[1] or fresh[3] != fresh[5]:
        raise ValueError("inconsistent repeated response")
    return {"default": fresh, "stats": stats}


def schedule():
    rng = random.Random(RANDOM_SEED)
    return [[f"{job}/{rng.sample(compare.SIDES, 2)[0]}" for job in rng.sample(JOBS, len(JOBS))]
            for _ in range(WARMUPS + RUNS)]


def collect(work, replay=False):
    folders, sources, inputs = prepare(work)
    report = {"inputs": inputs, **build(work, folders), "fresh_json": {}}
    frames, expected = {}, {}
    for name, sequence in sources.items():
        frames[name] = [struct.pack("<I", len(src)) + src for src in sequence.values()]
        _, fresh = study.request(work, "fresh", sequence, frames[name])
        expected[name] = expected_lines(name, sequence, fresh)
        report["fresh_json"][name] = [line.decode() for line in fresh]

    def session(job, side):
        name, mode = job.split("/")
        command = [f"./{side}", *MODES[mode], client.LABEL]
        times, lines = client.responses(work, command, frames[name], 0)
        study.validate(job, side, lines, expected[name][mode])
        return times

    if replay:
        for job in JOBS:
            for side in compare.SIDES:
                session(job, side)
        return report

    samples = {job: {side: [] for side in compare.SIDES} for job in JOBS}
    report.update(runs=RUNS, warmups=WARMUPS, random_seed=RANDOM_SEED, clock="perf_counter_ns",
                  pair_order_first_side=schedule(), samples_ns=samples, load_before=os.getloadavg())
    for pairs in report["pair_order_first_side"]:
        for pair in pairs:
            job, first = pair.rsplit("/", 1)
            second = "before" if first == "after" else "after"
            for side in (first, second):
                samples[job][side].append(session(job, side))
    report["load_after"] = os.getloadavg()
    return report


def analyze(report, replay=False):
    if (report["runs"], report["warmups"], report["random_seed"]) != (RUNS, WARMUPS, RANDOM_SEED):
        raise ValueError("unexpected schedule parameters")
    compare.check_schedule(report, JOBS)
    host = report["environment"]
    if type(host["core"]) is not int or host["core"] < 0 or host["affinity"] != [host["core"]]:
        raise ValueError("invalid CPU affinity")
    with tempfile.TemporaryDirectory() as folder:
        if replay:
            for k, v in collect(Path(folder), True).items():
                if report[k] != v:
                    raise ValueError(f"replay mismatch: {k}")
        else:
            _, sources, inputs = prepare(Path(folder))
            if report["inputs"] != inputs:
                raise ValueError("input or reuse count mismatch")
            for name, sequence in sources.items():
                expected_lines(name, sequence, [line.encode() for line in report["fresh_json"][name]])
    if report["binary_sha256"]["fresh"] != report["inputs"]["common_sha256"][study.SEED]:
        raise ValueError("fresh compiler mismatch")
    for side in compare.SIDES:
        compare.check_hash(report["binary_sha256"][side], side)
    if set(report["samples_ns"]) != set(JOBS):
        raise ValueError("incomplete job matrix")
    results = {}
    for job, pair in report["samples_ns"].items():
        if set(pair) != set(compare.SIDES):
            raise ValueError("incomplete pair")
        for side, samples in pair.items():
            if len(samples) != RUNS + WARMUPS:
                raise ValueError("missing rounds")
            for session in samples:
                compare.check_times(session, len(study.PHASES), side)
        results[job] = {}
        for i, phase in enumerate((*study.PHASES, "total")):
            series = [[sum(s) if phase == "total" else s[i] for s in pair[side][WARMUPS:]]
                      for side in compare.SIDES]
            results[job][phase] = compare.compare(*series, margin=5)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--measure", action="store_true")
    action.add_argument("--replay", action="store_true")
    parser.add_argument("--core", type=int, default=28)
    parser.add_argument("report", nargs="?", type=Path, default=SAVED)
    args = parser.parse_args()
    if args.measure or args.replay:
        if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
            parser.error("building requires Linux x64")
        signal.signal(signal.SIGALRM, client.timeout)
        signal.alarm(180)
    if args.measure:
        if args.core not in os.sched_getaffinity(0):
            parser.error("select an available CPU")
        os.sched_setaffinity(0, {args.core})
        with tempfile.TemporaryDirectory() as folder, args.report.open("x") as out:
            topology = Path(f"/sys/devices/system/cpu/cpu{args.core}/topology")
            environment = {
                **selfhost.host(args.core), "affinity": sorted(os.sched_getaffinity(0)),
                "siblings": (topology / "thread_siblings_list").read_text().strip(),
                "utc": datetime.now(timezone.utc).isoformat(),
                "filesystem": subprocess.check_output(["stat", "-fc", "%T", folder], text=True).strip(),
            }
            json.dump({"environment": environment, **collect(Path(folder))}, out, allow_nan=False, indent=2)
            out.write("\n")
    report = json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys)
    print(json.dumps(analyze(report, args.replay), allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
