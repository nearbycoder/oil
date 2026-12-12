"""Standalone Apple silicon collector for a trusted, prepared suite (Python 3.9+)."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import signal
from statistics import median
import struct
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
WARMUPS = 2
DEFAULT_SEED = 44577
SCHEMA = "oil.apple-tools.v1"
ENV = {"LC_ALL": "C"}


def identity(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def verify_files(root, plan):
    for path, expected in plan["files"].items():
        if identity((root / path).read_bytes()) != expected:
            raise ValueError(f"bundle file changed: {path}")


def schedule(jobs, runs, seed):
    """Stable across Python versions. Balance who runs first within each job."""
    if type(runs) is not int or not 6 <= runs <= 1001:
        raise ValueError("expected 6 to 1001 measured rounds")
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("expected a 32-bit unsigned shuffle seed")
    rng = random.Random(seed)
    jobs = sorted(jobs)

    def shuffle(items):
        return sorted(items, key=lambda _: rng.random())

    first = {}
    for name in jobs:
        sides = ["oil", "native"]
        measured = sides * (runs // 2)
        if runs % 2:
            measured.append(shuffle(sides)[0])
        first[name] = shuffle(sides) + shuffle(measured)
    for i in range(WARMUPS + runs):
        yield [(name, first[name][i]) for name in shuffle(jobs)]


def signed(path):
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path],
                   check=True, timeout=30)


def build(compiler, root, sources, output):
    proc = subprocess.run([compiler, "build", *sources, "-o", output],
                          cwd=root / "src", env={}, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=60)
    if proc.returncode or proc.stdout or proc.stderr:
        raise ValueError(f"{output.name} build exited {proc.returncode}, "
                         f"stdout {proc.stdout[:200]!r}, stderr {proc.stderr[:200]!r}")


def native_tools(root, work, plan):
    compiler = root / "oil-macos"
    signed(compiler)
    for tool, spec in plan["tools"].items():
        image = work / tool
        build(compiler, root, spec["sources"], image)
        if identity(image.read_bytes()) != spec["image"]:
            raise ValueError(f"{tool}: native image differs from cross-build")
        signed(image)


def has_arm64(data):
    # Darwin can transparently run Intel executables. Require an ARM64 slice
    # even for system peers, including universal binaries with arm64e.
    if data[:4] == b"\xcf\xfa\xed\xfe":
        return struct.unpack_from("<I", data, 4)[0] == 0x0100000C
    stride = {b"\xca\xfe\xba\xbe": 20, b"\xca\xfe\xba\xbf": 32}.get(data[:4])
    if not stride:
        return False
    count, = struct.unpack_from(">I", data, 4)
    return any(struct.unpack_from(">I", data, 8 + stride * i)[0] == 0x0100000C
               for i in range(count))


def system_tools(plan):
    peers = {}
    for tool in plan["tools"]:
        path = Path("/usr/bin") / tool[1:]
        if tool == "ojq" and not path.exists():
            peers[str(path)] = None
            continue
        data = path.read_bytes()
        if not has_arm64(data):
            raise ValueError(f"{path} has no native ARM64 slice")
        peers[str(path)] = identity(data)
    return peers


def jobs_for(plan, peers):
    return [name for name, spec in plan["cases"].items() if peers[spec["native"][0]]]


def summarize(cases, raw):
    """Invert the two-sided sign test on within-pair changes in elapsed time."""
    measured = raw[WARMUPS:]
    n = len(measured)
    if n < 6:
        raise ValueError("need six pairs for a finite 95% interval")
    tail = 0
    for rank in range(n):
        tail += math.comb(n, rank)
        if 40 * tail > 2**n:  # First binomial tail over 2.5%.
            break

    def interval(values):
        ordered = sorted(values)
        return [ordered[rank - 1], ordered[-rank]]

    pairs = {name: [] for name in cases}
    for row in measured:
        for name, _, oil, native in row:
            pairs[name].append((oil, native))
    results = {}
    for name, times in pairs.items():
        if not times:
            results[name] = {"status": "unavailable"}
            continue
        oil, native = zip(*times)
        changes = [100 * (a - b) / b for a, b in times]
        low, high = interval(changes)
        results[name] = {
            "oil_ms": median(oil) / 1e6, "native_ms": median(native) / 1e6,
            "paired_median_pct": median(changes), "interval_95_pct": [low, high],
            "wins": sum(a < b for a, b in times), "ties": changes.count(0),
            "losses": sum(a > b for a, b in times),
            "status": "faster" if high < 0 else "slower" if low > 0 else "inconclusive",
        }
    return results


def timeout(signum, frame):
    raise TimeoutError("tool exceeded 30 seconds")


def invoke(root, work, spec, side, *, wc_stdout=None):
    command = spec[side]
    if side == "oil":
        command = [work / command[0], *command[1:]]
    # Regular files on both sides. Open and validate outside the timer. Use
    # blocking waitpid, avoiding Python's polling backoff for timed waits.
    with (root / spec["stdin"]).open("rb") as source, \
            tempfile.TemporaryFile(dir=work) as out, tempfile.TemporaryFile(dir=work) as err:
        signal.alarm(30)
        try:
            start = time.perf_counter_ns()
            result = subprocess.run(command, stdin=source, stdout=out, stderr=err,
                                    cwd=work, env=ENV)
            elapsed = time.perf_counter_ns() - start
        finally:
            signal.alarm(0)
        out.seek(0)
        err.seek(0)
        output = out.read()
        diagnostic = err.read(200)
    actual = identity(output)
    expected = [spec["stdout"]]
    flag = None
    if wc_stdout is not None and side == "native" and command in (
            ["/usr/bin/wc", "-l"], ["/usr/bin/wc", "-c"]):
        # Preflight pins one allowed raw identity per flag. Even a change
        # between two legal padding widths must fail on subsequent runs.
        flag = command[1]
        expected = [wc_stdout[flag]] if flag in wc_stdout else spec["wc_stdout"]
    if result.returncode or diagnostic or actual not in expected:
        raise ValueError(f"{command} exited {result.returncode}, stderr {diagnostic!r}, "
                         f"stdout {actual} vs {expected}, prefix {output[:100]!r}")
    if flag:
        wc_stdout[flag] = actual
    return elapsed


def collect(root, runs, seed):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("requires native Apple silicon Python")
    plan = json.loads((root / "plan.json").read_bytes())
    verify_files(root, plan)
    peers = system_tools(plan)
    jobs = jobs_for(plan, peers)
    order = list(schedule(jobs, runs, seed))
    cpu = subprocess.check_output(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
                                  text=True, timeout=10).strip()
    host = {"machine": platform.machine(), "system": platform.system(), "cpu": cpu,
            "macos": platform.mac_ver()[0], "kernel": platform.release(),
            "python": platform.python_version()}
    raw = []
    wc_stdout = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        native_tools(root, work, plan)
        # Always verify the Oil side, even without an installed system jq.
        for name, spec in plan["cases"].items():
            invoke(root, work, spec, "oil")
            if name in jobs:
                invoke(root, work, spec, "native", wc_stdout=wc_stdout)
        for pairs in order:
            row = []
            for name, first in pairs:
                sides = ("oil", "native") if first == "oil" else ("native", "oil")
                times = {side: invoke(root, work, plan["cases"][name], side, wc_stdout=wc_stdout)
                         for side in sides}
                row.append([name, first, times["oil"], times["native"]])
            raw.append(row)
    verify_files(root, plan)
    if peers != system_tools(plan):
        raise ValueError("system tools changed during run")
    return {"schema": SCHEMA, "host": host, "plan": plan, "peers": peers, "wc_stdout": wc_stdout,
            "clock": "perf_counter_ns", "warmups": WARMUPS, "runs": runs, "seed": seed,
            "summary": summarize(plan["cases"], raw),
            "columns": ["case", "first", "oil_ns", "native_ns"], "rounds": raw}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=31)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    signal.signal(signal.SIGALRM, timeout)
    try:
        print(json.dumps(collect(HERE, args.rounds, args.seed), indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.error(str(error))
