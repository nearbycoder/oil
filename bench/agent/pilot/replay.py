"""Rebuild the five pilot prompts and verify the archived score without inference."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AGENT = HERE.parent
ROOT = HERE.parents[2]
REVISION = "cfef96e6bdd37c543a23e25c742086e4d684f006"
REPORT_SHA256 = "57dc2ece759b40e5c7743a346006925982d00b8f6fabb02f89d99a98df769eb0"


def pinned(work, path, executable=False):
    dest = work / Path(path).name
    data = subprocess.check_output(["git", "show", f"{REVISION}:{path}"], cwd=ROOT, timeout=10)
    dest.write_bytes(data)
    if executable:
        dest.chmod(0o700)
    return dest


def run(script, *args):
    return json.loads(subprocess.check_output([sys.executable, "-IB", AGENT / script, *args],
                                              stdin=subprocess.DEVNULL, timeout=280))


def replay(work, args):
    report = (HERE / "trial-report.json").read_bytes()
    if hashlib.sha256(report).hexdigest() != REPORT_SHA256:
        raise ValueError("archived report changed")
    expected = json.loads(report)
    trial = expected["trial"]
    guide = pinned(work, "llms.txt")
    x64 = pinned(work, "bootstrap/seeds/oil-linux-x64", executable=True)
    rebuilt = work / "trial"
    run("trials/prepare.py", rebuilt, "--guide", guide, "--seed", x64,
        "--model", trial["model"], "--order-seed", trial["orderSeed"])
    if (rebuilt / "trial.json").read_bytes() != (HERE / "trial.json").read_bytes():
        raise ValueError("reconstructed trial differs from the saved manifest")
    shutil.copytree(HERE / "first", rebuilt / "first")
    flags = ["--emulator", args.x64_emulator] if args.x64_emulator else []
    actual = run("trials/trial.py", "score", rebuilt, "--seed", x64, *flags)
    expected["evaluation"]["emulator"] = args.x64_emulator
    if actual != expected:
        raise ValueError("x64 replay differs from the archived pilot")
    evaluation = actual["evaluation"]
    summary = {"revision": REVISION, "trialSha256": actual["trialSha256"],
               "totals": evaluation["totals"], "x64Sha256": evaluation["seedSha256"],
               "passedCases": sum(t["passedCases"] for t in evaluation["tasks"].values())}
    if args.arm64_emulator:
        arm = pinned(work, "bootstrap/seeds/oil-linux-arm64", executable=True)
        other = run("tasks/evaluate.py", rebuilt / "first", "--seed", arm,
                    "--emulator", args.arm64_emulator)
        if other != dict(evaluation, emulator=args.arm64_emulator,
                         seedSha256=hashlib.sha256(arm.read_bytes()).hexdigest()):
            raise ValueError("ARM64 outcomes differ from the x64 pilot")
        summary["arm64Sha256"] = other["seedSha256"]
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--x64-emulator", help="run the original x64 seed under this emulator")
    parser.add_argument("--arm64-emulator", help="also compare the pinned ARM64 seed")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as scratch:
        print(json.dumps(replay(Path(scratch), options), indent=2))
