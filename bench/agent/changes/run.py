"""Compare fresh Oil checks with four consecutive requests to a Linux checker."""

import argparse
import json
import os
import platform
import random
import signal
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from bench import gaps, selfhost

PIN = "048f3c538ccd790daed0a18ab886b20e1542025e"
WARMUPS, RANDOM_SEED = 2, 73547
ENV = {"LC_ALL": "C", "TZ": "UTC"}
PHASES = ("cold", "warm", "invalid", "recovery")
LABEL = "edit.oil"
# Apply the successful edit, then introduce one diagnostic and undo it.
CASES = {
    "smoke": ("smoke.oil",
              (b"wrap_mul(x, 7)", b"wrap_add(wrap_mul(x, 7), 1)"),
              (b"print(total);", b"pront(total);"), "unknown function"),
    "packet": ("tests/portable/packet.oil",
               (b"packed_set(9, 42)", b"packed_set(9, sat_sub(42, 1))"),
               (b"report(decode(packet));", b"report(packet);"), "result argument mismatch"),
    "opaste": ("tools/opaste/main.oil",
               (b"packed_read(262144, 65536)", b"packed_read(262144, 65536 / 2)"),
               (b"process_exit(cell(9))", b"process_exit(cell(9)"), ")"),
}


def prepare(work):
    paths = {"SHA256SUMS", "oil.oil", "seeds/oil-linux-x64", *(case[0] for case in CASES.values())}
    for filename in ("build.sh", "builder.oil", "prepare.oil", "single.oil", "checker.oil", "verify.py"):
        paths.add("tools/ocheck/" + filename)
    selfhost.archive(work, PIN, {"bootstrap/" + p for p in paths})
    root = work / "bootstrap"
    hashes = {p: selfhost.sha((root / p).read_bytes()) for p in sorted(paths)}
    seed = root / "seeds/oil-linux-x64"
    manifest = (root / "SHA256SUMS").read_text().splitlines()
    if f"{hashes['seeds/oil-linux-x64']}  seeds/oil-linux-x64" not in manifest:
        raise ValueError("seed checksum mismatch")
    seed.chmod(0o700)
    subprocess.run([seed, "build", root / "oil.oil", "-o", work / "oil"], env=ENV, check=True)
    if (work / "oil").read_bytes() != seed.read_bytes():
        raise ValueError("pinned source did not reproduce its seed")
    checker = root / "tools/ocheck"
    subprocess.run(["bash", checker / "build.sh", work / "ocheck"], env=ENV, check=True)
    # This also tests the 65,536-byte boundary, oversized lengths, partial
    # headers and bodies, and that framing errors never emit another result.
    verified = subprocess.check_output(
        [sys.executable, "-IB", checker / "verify.py", work / "ocheck", seed], env=ENV, timeout=60
    )
    return {"revision": PIN, "bootstrap_sha256": hashes, "protocol_checks": verified.decode().strip(),
            "ocheck_sha256": selfhost.sha((work / "ocheck").read_bytes())}


def scenario(work, name):
    path, edit, error, message = CASES[name]
    cold = (work / "bootstrap" / path).read_bytes()
    warm = cold.replace(*edit)
    invalid = warm.replace(*error)
    if cold == warm or invalid == warm:
        raise ValueError(f"{name} edit did not apply")
    sources = [cold, warm, invalid, warm]
    frames = [struct.pack("<I", len(src)) + src for src in sources]
    oracle = []
    rows = {}
    for phase, source in zip(PHASES, sources, strict=True):
        (work / LABEL).write_bytes(source)
        result = subprocess.run(["./oil", "check", "--json", LABEL], cwd=work, env=ENV,
                                capture_output=True, timeout=10)
        ok = phase != "invalid"
        line = result.stdout
        report = json.loads(line)
        if (result.returncode != (0 if ok else 2) or result.stderr or line.count(b"\n") != 1
                or not line.endswith(b"\n") or report["schema"] != "oil.check.v1" or report["ok"] is not ok):
            raise ValueError((name, phase, result))
        if ok:
            if report["sourceBytes"] != len(source) or report["reused"] != 0 or report["diagnostics"]:
                raise ValueError(report)
        elif report["diagnostics"][0]["message"] != message:
            raise ValueError(report)
        oracle.append(line)
        rows[phase] = {"source_bytes": len(source), "source_sha256": selfhost.sha(source),
                       "response": report, "oneshot_ns": [], "ocheck_ns": []}
    return sources, frames, oracle, {"source": path, "phases": rows}


def responses(work, argv, frames, status):
    """Measure to each complete output line. Keep validation and shutdown outside."""
    replies, times = [], []
    start = time.perf_counter_ns()
    with subprocess.Popen(argv, cwd=work, env=ENV, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            for frame in frames:
                if frame is not None:
                    child.stdin.write(frame)
                    child.stdin.flush()
                line = child.stdout.readline()
                end = time.perf_counter_ns()
                times.append(end - start)
                replies.append(line)
                start = end
            child.stdin.close()
            extra = child.stdout.read()
            error = child.stderr.read()
            if child.wait() != status or extra or error:
                raise ValueError((argv, child.returncode, extra, error))
        finally:
            if child.poll() is None:
                child.kill()
    return times, replies


def session(work, tool, case):
    sources, frames, oracle, row = case
    if tool == "ocheck":
        times, lines = responses(work, ["./ocheck", LABEL], frames, 0)
    else:
        times, lines = [], []
        for phase, source in zip(PHASES, sources, strict=True):
            (work / LABEL).write_bytes(source)
            elapsed, output = responses(work, ["./oil", "check", "--json", LABEL], [None],
                                        2 if phase == "invalid" else 0)
            times.extend(elapsed)
            lines.extend(output)
    for phase, line, expected, ns in zip(PHASES, lines, oracle, times, strict=True):
        if line != expected:
            raise ValueError((row["source"], tool, phase, line, expected))
        row["phases"][phase][tool + "_ns"].append(ns)


def summarize(phase):
    fresh = phase["oneshot_ns"][WARMUPS:]
    stream = phase["ocheck_ns"][WARMUPS:]
    return {
        "median_ms": {"oneshot": statistics.median(fresh) / 1e6, "ocheck": statistics.median(stream) / 1e6},
        "ocheck_minus_oneshot": gaps.paired_wall([[t / 1e6] for t in stream], [[t / 1e6] for t in fresh]),
    }


def measure(work, core, runs):
    report = prepare(work)
    cases = {key: scenario(work, key) for key in CASES}
    cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    rng = random.Random(RANDOM_SEED)
    order = []
    start_load = os.getloadavg()
    for _ in range(WARMUPS + runs):
        jobs = []
        for name in rng.sample(list(cases), len(cases)):
            for tool in rng.sample(["oneshot", "ocheck"], 2):
                jobs.append(f"{name}/{tool}")
                session(work, tool, cases[name])
        order.append(jobs)
    report["environment"] = {"cpu": cpu, "platform": platform.platform(), "python": platform.python_version(),
                             "core": core, "runs": runs, "warmups": WARMUPS, "seed": RANDOM_SEED,
                             "load_before": start_load, "load_after": os.getloadavg()}
    report["order"] = order
    report["results"] = {name: case[3] for name, case in cases.items()}
    for row in report["results"].values():
        # Sum within the same session before taking a median. Work to reset
        # the checker can straddle two adjacent responses.
        totals = {}
        for key in ("oneshot_ns", "ocheck_ns"):
            phases = [phase[key] for phase in row["phases"].values()]
            totals[key] = [sum(times) for times in zip(*phases, strict=True)]
        row["four_responses"] = summarize(totals)
        for phase in row["phases"].values():
            phase.update(summarize(phase))
    return report


def timeout(signum, frame):
    raise TimeoutError("benchmark exceeded its deadline")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, default=16)
    parser.add_argument("--runs", type=int, default=31)
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x64")
    if args.core not in os.sched_getaffinity(0) or args.runs < 1:
        parser.error("select an available core and a positive number of rounds")
    os.sched_setaffinity(0, {args.core})
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(90 + args.runs)
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(measure(Path(folder), args.core, args.runs), indent=2))
