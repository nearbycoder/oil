"""Optional independent check of the emitted JSON, generator and counter traces."""

import json
import platform
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
HOST = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]


def make(directory, program):
    compiler = ROOT.parent / "seeds" / f"oil-{HOST}"
    files = [ROOT / f"{program}.oil"]
    if program != "lease":
        files.append(ROOT / "counter.oil")
    path = Path(directory) / program
    subprocess.run(
        [compiler, "model", *files, "-o", path, "--target", HOST], check=True, timeout=20
    )
    return path


def command(prog, *args):
    r = subprocess.run([prog, *args], check=False, capture_output=True, timeout=20)
    assert not r.stderr, r.stderr
    j = json.loads(r.stdout)
    assert j["schema"] == "oil.model.v1"
    assert r.returncode == (0 if j["ok"] else 1)
    return j


MASK = 2**64 - 1


def splitmix(n):
    while True:
        n = (n + 0x9E3779B97F4A7C15) & MASK
        a = ((n ^ (n >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        b = ((a ^ (a >> 27)) * 0x94D049BB133111EB) & MASK
        yield b ^ (b >> 31)


def events(token):
    assert token.startswith("oil1.Counter.")
    nums = token.split(".", 2)[2]
    assert len(nums) % 5 == 0
    return [
        tuple(map(int, (nums[i : i + 2], nums[i + 2 : i + 4], nums[i + 4])))
        for i in range(0, len(nums), 5)
    ]


def simulate(seq):
    reads = [None, None]
    saved = [0, 0]
    current = count = now = 0
    trace = [{"time": 0, "state": "0", "observed": "0", "expected": "0"}]
    for actor, action, delta in seq:
        now += delta
        if action == 0:
            reads[actor] = current
            saved[actor] = current
        elif reads[actor] is not None:
            current = (reads[actor] + 1) % 256
            count = (count + 1) % 256
            reads[actor] = None
        flags = sum(1 << (8 + k) for k, v in enumerate(reads) if v is not None)
        state = (saved[0] << 10) | (saved[1] << 18) | current | flags
        trace.append(
            {
                "time": now,
                "actor": actor,
                "action": action,
                "state": str(state),
                "observed": str(current | flags),
                "expected": str(count | flags),
            }
        )
        if current != count:
            return False, trace
    return True, trace


def verify(directory):
    bug = make(directory, "bug")
    fixed = make(directory, "fixed")
    lease = make(directory, "lease")
    seeds = [*range(128), 2**63, 2**64 - 1]
    for seed in seeds:
        opts = ["--seed", str(seed)]
        r = command(bug, *opts)
        assert not r["ok"] and r["failure"] == "mismatch" and r["shrinkComplete"]
        seq = events(r["originalReplay"])
        gen = splitmix(seed)
        for run in range(1, 101):
            scheduled = [(next(gen) % 2, next(gen) % 2, next(gen) % 10) for _ in range(32)]
            ok, trace = simulate(scheduled)
            if not ok:
                break
        assert not ok
        assert run == r["runs"] and r["checkedSteps"] == 32 * (run - 1) + len(seq)
        assert scheduled[: len(trace) - 1] == seq
        assert command(bug, "--replay", r["originalReplay"])["trace"] == trace
        short = events(r["replay"])
        ok, trace = simulate(short)
        assert not ok and trace == r["trace"]
        assert all(simulate(short[:i] + short[i + 1 :])[0] for i in range(len(short)))
        assert command(bug, "--replay", r["replay"])["trace"] == trace
        assert command(fixed, "--replay", r["replay"])["ok"]
    print(
        len(seeds),
        "counterexamples generated, independently checked for every transition and single-event minimality, replayed before and after repair",
    )
    for prog in (fixed, lease):
        r = command(prog, "--seed", str(2**64 - 1), "--runs", "4096", "--steps", "256")
        assert r["ok"] and r["checkedSteps"] == 1048576
        print(r["model"], r["checkedSteps"], "max-budget steps passed")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run this verification with Python assertions enabled")
    with TemporaryDirectory() as tmp:
        verify(tmp)
