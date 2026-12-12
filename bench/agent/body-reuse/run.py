"""Measure single-file checks with and without reuse, using pinned Linux x64 inputs."""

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
from pathlib import Path

from bench import selfhost
from bench.agent.changes import run as client
from bench.agent.regression import compare


SAVED = Path(__file__).with_name("linux-x64.json")
PINS = {
    "before": "6768d6b2906e310f4fa6a7988e3f15abaa4368bc",
    "after": "8892c1904f8ae44b7badb52e7d174c4edc550561",
}
SEED = "bootstrap/seeds/oil-linux-x64"
COMPILER = "bootstrap/oil.oil"
CLIENT = "bench/agent/changes/run.py"
CHECKER = "bootstrap/tools/ocheck"
TOOLS = ("fresh", "before", "after")
PHASES = ("cold", "repeat", "edit", "resize", "error", "repair")
RUNS, WARMUPS, SEED_ORDER = 61, 2, 73547
# Path, body count, expected skips on repeat, original / same-width /
# wider literal edits, broken edit on the resized text and diagnostic.
CASES = {
    "smoke": ("bootstrap/smoke.oil", 2, 2,
              (b"wrap_mul(x, 7)", b"wrap_mul(x, 8)", b"wrap_mul(x, 18)"),
              (b"print(total)", b"pront(total)"), "unknown function"),
    "distance": ("bench/levenshtein/oil/main.oil", 12, 12,
                 (b"if n >= 8 { wave32", b"if n >= 9 { wave32", b"if n >= 10 { wave32"),
                 (b"count, 1)) / 2;", b"count, 1)) / 0;"), "possible division by zero"),
    "opaste": ("bootstrap/tools/opaste/main.oil", 28, 28,
               (b"if size > 8192", b"if size > 4096", b"if size > 16384"),
               (b"op_parallel() }", b"op_parallez() }"), "unknown function"),
    "packet": ("bootstrap/tests/portable/packet.oil", 4, 0,
               (b"packed_set(9, 42)", b"packed_set(9, 43)", b"packed_set(9, 143)"),
               (b"report(decode(packet));", b"report(packet);"), "result argument mismatch"),
}


def edits(name, source):
    _, _, _, (start, edit, resize), (old, bad), _ = CASES[name]
    if source.count(start) != 1 or source.count(old) != 1:
        raise ValueError(f"{name}: edit location changed")
    changed = source.replace(start, edit)
    resized = source.replace(start, resize)
    broken = resized.replace(old, bad)
    if changed == source or len(changed) != len(source) or len(resized) == len(source) or broken == resized:
        raise ValueError(f"{name}: invalid edit sequence")
    return dict(zip(PHASES, (source, source, changed, resized, broken, resized), strict=True))


def skips(name, phase):
    repeated = CASES[name][2]
    if phase == "repeat":
        return repeated
    if phase == "edit":
        return max(0, repeated - 1)
    return None if phase == "error" else 0


def prepare(work):
    hashes = {}
    for side, pin in PINS.items():
        paths = {"bootstrap/SHA256SUMS", SEED, COMPILER, CLIENT, *(case[0] for case in CASES.values())}
        paths.update(f"{CHECKER}/{p}" for p in (
            "build.sh", "builder.oil", "checker.oil", "prepare.oil", "single.oil", "verify.py"
        ))
        if side == "after":
            paths.add(f"{CHECKER}/reuse.oil")
        root = work / side
        selfhost.archive(root, pin, paths)
        hashes[side] = {p: selfhost.sha((root / p).read_bytes()) for p in sorted(paths)}
        manifest = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
        if manifest.count(f"{hashes[side][SEED]}  seeds/oil-linux-x64") != 1:
            raise ValueError(f"{side}: seed checksum mismatch")
        if (root / CLIENT).read_bytes() != Path(client.__file__).read_bytes():
            raise ValueError("timing client changed")
    for path, digest in hashes["before"].items():
        if not path.startswith(CHECKER + "/") and hashes["after"][path] != digest:
            raise ValueError(f"source differs between revisions: {path}")
    sources = {key: edits(key, (work / "after" / spec[0]).read_bytes()) for key, spec in CASES.items()}
    frames = {key: {phase: {"bytes": len(text), "sha256": selfhost.sha(text), "skipped": skips(key, phase)}
                    for phase, text in seq.items()} for key, seq in sources.items()}
    return sources, {"revisions": PINS, "sha256": hashes, "frames": frames}


def build(work):
    seed = work / "after" / SEED
    seed.chmod(0o700)
    subprocess.run([seed, "build", work / "after" / COMPILER, "-o", work / "fresh"], env=client.ENV, check=True)
    if (work / "fresh").read_bytes() != seed.read_bytes():
        raise ValueError("seed did not reproduce itself")
    checked = {}
    for side in PINS:
        (work / side / SEED).chmod(0o700)
        folder = work / side / CHECKER
        exe = work / f"check-{side}"
        subprocess.run(["bash", folder / "build.sh", exe], env=client.ENV, check=True)
        checked[side] = subprocess.check_output(
            [sys.executable, "-IB", folder / "verify.py", exe, seed], env=client.ENV, timeout=60
        ).decode().strip()
    return {"verified": checked, "binaries": {
        name: selfhost.sha((work / name).read_bytes()) for name in ("fresh", "check-before", "check-after")
    }}


def oracle(name, phase, source, line):
    """Only the success counter may differ from the complete fresh response."""
    doc = json.loads(line, object_pairs_hook=compare.unique_keys)
    if line.count(b"\n") != 1 or not line.endswith(b"\n") or doc["schema"] != "oil.check.v1":
        raise ValueError("invalid seed response")
    if phase == "error":
        if doc["ok"] is not False or doc["diagnostics"][0]["message"] != CASES[name][-1]:
            raise ValueError(doc)
        return line
    if (doc["ok"] is not True or doc["count"] != CASES[name][1] or doc["diagnostics"]
            or doc["sourceBytes"] != len(source) or line.count(b'"reused":0') != 1):
        raise ValueError(doc)
    return line.replace(b'"reused":0', f'"reused":{skips(name, phase)}'.encode())


def request(work, tool, sources, frames):
    if tool != "fresh":
        command = ["./check-before"] if tool == "before" else ["./check-after", "--stats"]
        return client.responses(work, [*command, client.LABEL], frames, 0)
    times, lines = [], []
    for phase, source in sources.items():
        (work / client.LABEL).write_bytes(source)
        elapsed, output = client.responses(work, ["./fresh", "check", "--json", client.LABEL],
                                           [None], 2 if phase == "error" else 0)
        times.extend(elapsed)
        lines.extend(output)
    return times, lines


def order():
    rng = random.Random(SEED_ORDER)
    return [[f"{key}/{tool}" for key in rng.sample(list(CASES), len(CASES))
             for tool in rng.sample(TOOLS, len(TOOLS))] for _ in range(WARMUPS + RUNS)]


def validate(name, tool, lines, expected):
    for phase, line, wanted in zip(PHASES, lines, expected, strict=True):
        if line != wanted:
            raise ValueError((name, tool, phase, line, wanted))


def collect(work, replay=False):
    sources, inputs = prepare(work)
    report = {"inputs": inputs, **build(work), "fresh_json": {}}
    frames, expected = {}, {}
    for name, seq in sources.items():
        frames[name] = [struct.pack("<I", len(text)) + text for text in seq.values()]
        _, fresh = request(work, "fresh", seq, frames[name])
        stats = [oracle(name, phase, text, line) for (phase, text), line in zip(seq.items(), fresh, strict=True)]
        report["fresh_json"][name] = [line.decode() for line in fresh]
        expected[name] = {"fresh": fresh, "before": fresh, "after": stats}
        for tool in PINS:
            _, lines = request(work, tool, seq, frames[name])
            validate(name, tool, lines, expected[name][tool])
        _, lines = client.responses(work, ["./check-after", client.LABEL], frames[name], 0)
        validate(name, "default", lines, fresh)
    if replay:
        return report

    report.update(runs=RUNS, warmups=WARMUPS, random_seed=SEED_ORDER, order=order(),
                  samples_ns={name: {tool: [] for tool in TOOLS} for name in CASES})
    report["load_before"] = os.getloadavg()
    for jobs in report["order"]:
        for job in jobs:
            name, tool = job.split("/")
            durations, lines = request(work, tool, sources[name], frames[name])
            validate(name, tool, lines, expected[name][tool])
            report["samples_ns"][name][tool].append(durations)
    report["load_after"] = os.getloadavg()
    return report


def analyze(report, replay=False):
    if (report["runs"], report["warmups"], report["random_seed"], report["order"]) != (
            RUNS, WARMUPS, SEED_ORDER, order()):
        raise ValueError("incorrect run schedule")
    host = report["environment"]
    if host["affinity"] != [host["core"]] or type(host["core"]) is not int or host["core"] < 0:
        raise ValueError("invalid CPU affinity")
    with tempfile.TemporaryDirectory() as tmp:
        if replay:
            for field, expected in collect(Path(tmp), replay=True).items():
                if report[field] != expected:
                    raise ValueError(f"replay mismatch for {field}")
        else:
            sources, inputs = prepare(Path(tmp))
            if report["inputs"] != inputs:
                raise ValueError("pinned inputs or expected reuse changed")
            for name, seq in sources.items():
                lines = report["fresh_json"][name]
                for (phase, source), line in zip(seq.items(), lines, strict=True):
                    oracle(name, phase, source, line.encode())
                if lines[0] != lines[1] or lines[3] != lines[5]:
                    raise ValueError("inconsistent repeated response")
    if report["binaries"]["fresh"] != report["inputs"]["sha256"]["after"][SEED]:
        raise ValueError("fresh compiler mismatch")
    for tool in ("check-before", "check-after"):
        compare.check_hash(report["binaries"][tool], tool)
    if report["samples_ns"].keys() != CASES.keys():
        raise ValueError("incomplete source matrix")
    rows = {}
    for name, times in report["samples_ns"].items():
        if set(times) != set(TOOLS):
            raise ValueError("incomplete comparison")
        for tool, sessions in times.items():
            if len(sessions) != WARMUPS + RUNS:
                raise ValueError("missing rounds")
            for session in sessions:
                compare.check_times(session, len(PHASES), tool)
        rows[name] = {}
        for i, phase in enumerate((*PHASES, "total")):
            samples = {tool: [sum(v) if phase == "total" else v[i] for v in series[WARMUPS:]]
                       for tool, series in times.items()}
            rows[name][phase] = {tool: compare.compare(samples[tool], samples["after"], 5)
                                 for tool in ("fresh", "before")}
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--measure", action="store_true", help="collect new samples in a new report file")
    action.add_argument("--replay", action="store_true", help="rebuild all tools and verify the responses")
    parser.add_argument("--core", type=int, default=27)
    parser.add_argument("report", type=Path, nargs="?", default=SAVED)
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
        with tempfile.TemporaryDirectory() as tmp, args.report.open("x") as out:
            cpu = Path(f"/sys/devices/system/cpu/cpu{args.core}")
            environment = {
                **selfhost.host(args.core),
                "utc": datetime.now(timezone.utc).isoformat(),
                "siblings": (cpu / "topology/thread_siblings_list").read_text().strip(),
                "affinity": sorted(os.sched_getaffinity(0)),
                "filesystem": subprocess.check_output(["stat", "-fc", "%T", tmp], text=True).strip(),
            }
            report = {"environment": environment, **collect(Path(tmp))}
            json.dump(report, out, allow_nan=False, indent=2)
            out.write("\n")
    report = json.loads(args.report.read_bytes(), object_pairs_hook=compare.unique_keys)
    print(json.dumps(analyze(report, args.replay), allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
