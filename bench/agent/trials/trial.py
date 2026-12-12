"""Record a raw first response once, or score a complete offline trial."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
EVALUATOR = ROOT / "bench/agent/tasks/evaluate.py"
TASKS = ("batches", "slug", "parcel", "stamp", "frames")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked_file(path, checksum):
    data = path.read_bytes()
    if path.is_symlink() or digest(data) != checksum:
        raise ValueError(f"changed artifact {path}")
    return data


def capture(args, directory, info):
    if any(n is not None and n < 0 for n in (args.elapsed_ms, args.input_tokens, args.output_tokens)):
        raise ValueError("negative resource count")
    answer = None if args.missing else sys.stdin.buffer.read()
    receipt = {
        **info, "answerSha256": None if answer is None else digest(answer),
        "bytes": 0 if answer is None else len(answer), "missing": args.missing,
        "elapsedMs": args.elapsed_ms, "inputTokens": args.input_tokens,
        "outputTokens": args.output_tokens,
    }
    directory.mkdir(parents=True)
    if answer is not None:
        (directory / "solution.oil").write_bytes(answer)
    data = (json.dumps(receipt, indent=2) + "\n").encode()
    (directory / "receipt.json").write_bytes(data)
    print(json.dumps({"task": args.task, "receiptSha256": digest(data)}))


def score(args, trial, trial_hash, info):
    cpu = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine())
    seed = args.seed or ROOT / "bootstrap/seeds" / f"oil-linux-{cpu}"
    checked_file(seed, trial["seedSha256"])
    first = args.trial / "first"
    receipts = {}
    for name, expected in info.items():
        folder = first / name
        if folder.is_symlink() or not (folder / "receipt.json").is_file():
            raise ValueError(f"capture an answer or mark {name} missing before scoring")
        data = (folder / "receipt.json").read_bytes()
        receipt = json.loads(data)
        if any(receipt[k] != v for k, v in expected.items()):
            raise ValueError(f"receipt does not match trial for {name}")
        source = folder / "solution.oil"
        if receipt["missing"]:
            if source.exists() or source.is_symlink() or receipt["answerSha256"] is not None:
                raise ValueError(f"unexpected answer for {name}")
        else:
            checked_file(source, receipt["answerSha256"])
        receipts[name] = dict(receipt, receiptSha256=digest(data))
    cmd = [sys.executable, "-IB", EVALUATOR, first, "--seed", seed]
    if args.emulator:
        cmd.extend(["--emulator", args.emulator])
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=270)
    if result.returncode not in (0, 1) or not result.stdout:
        raise ValueError("evaluation failed")
    report = json.loads(result.stdout)
    for field in ("seedSha256", "suiteSha256"):
        if report[field] != trial[field]:
            raise ValueError(f"evaluator reported a different {field}")
    for name, receipt in receipts.items():
        if report["tasks"][name].get("draftSha256") != receipt["answerSha256"]:
            raise ValueError(f"evaluator scored different bytes for {name}")
    print(json.dumps({"schema": "oil.trial.report.v1", "trialSha256": trial_hash,
                      "trial": trial, "responses": receipts, "evaluation": report}, indent=2))
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    record = modes.add_parser("capture", help="read one unchanged solution.oil on stdin")
    record.add_argument("trial", type=Path)
    record.add_argument("task", choices=TASKS)
    record.add_argument("--missing", action="store_true", help="close an unanswered task")
    record.add_argument("--input-tokens", type=int)
    record.add_argument("--output-tokens", type=int)
    record.add_argument("--elapsed-ms", type=int)
    evaluate = modes.add_parser("score", help="execute only in an isolated scoring environment")
    evaluate.add_argument("trial", type=Path)
    evaluate.add_argument("--seed", type=Path)
    evaluate.add_argument("--emulator")
    args = parser.parse_args()
    data = (args.trial / "trial.json").read_bytes()
    trial = json.loads(data)
    if trial["schema"] != "oil.trial.v1" or sorted(trial["order"]) != sorted(TASKS):
        parser.error("expected one frozen five-task trial")
    info = {}
    for name in trial["order"]:
        prompt_hash = trial["prompts"][name]["sha256"]
        checked_file(args.trial / "prompts" / (name + ".txt"), prompt_hash)
        info[name] = {"trialSha256": digest(data), "task": name, "promptSha256": prompt_hash}
    if args.mode == "capture":
        return capture(args, args.trial / "first" / args.task, info[args.task])
    return score(args, trial, digest(data), info)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"trial error: {exc}")
