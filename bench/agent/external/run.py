"""Import one local batch of first replies, or score it in an offline sandbox."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

TRIALS = Path(__file__).resolve().parents[1] / "trials"
# Use the trusted controller beside this script even under python -I.
sys.path.insert(0, str(TRIALS))
from prepare import FILES, SUITE_SHA256, digest

FIELDS = {"task", "trialSha256", "promptSha256", "model", "runId", "requestId",
          "status", "replySha256"}
COUNTS = {"elapsedMs": "--elapsed-ms", "inputTokens": "--input-tokens",
          "outputTokens": "--output-tokens"}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def decode(data):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(obj, dict):
        raise ValueError("expected a JSON object")
    return obj


def read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular file at {path}")
    return path.read_bytes()


def checked(path, sha256):
    data = read(path)
    if digest(data) != sha256:
        raise ValueError(f"changed artifact {path}")
    return data


def prepared(directory, trial_hash):
    data = checked(directory / "trial.json", trial_hash)
    trial = decode(data)
    if (trial["schema"] != "oil.trial.v1" or trial["suiteSha256"] != SUITE_SHA256
            or trial["tools"] != "none" or not isinstance(trial["order"], list)
            or sorted(trial["order"]) != sorted(FILES)
            or trial["prompts"].keys() != FILES.keys() or not trial["model"].strip()):
        raise ValueError("expected a frozen tool-free five-task trial")
    prompts = {}
    if (directory / "prompts").is_symlink():
        raise ValueError("linked prompts directory")
    for task in trial["order"]:
        prompt = read(directory / "prompts" / f"{task}.txt")
        if trial["prompts"][task] != {"sha256": digest(prompt), "bytes": len(prompt)}:
            raise ValueError(f"changed prompt for {task}")
        if not prompt or prompt in prompts.values():
            raise ValueError(f"empty or duplicate prompt for {task}")
        prompts[task] = prompt
    return data, trial, prompts


def records(source, tasks):
    if source.is_symlink():
        raise ValueError("linked reply source")
    if source.is_dir():
        expected = {f"{name}.{suffix}" for name in tasks for suffix in ("json", "raw")}
        if {p.name for p in source.iterdir()} != expected:
            raise ValueError("expected one .json and .raw file for each task")
        for task in tasks:
            row = decode(read(source / f"{task}.json"))
            if row["task"] != task:
                raise ValueError(f"task does not match filename for {task}")
            yield row, read(source / f"{task}.raw")
    else:
        for line in read(source).splitlines():
            row = decode(line)
            text = row.pop("reply")
            if not isinstance(text, str):
                raise ValueError("expected reply text")
            yield row, text.encode("utf-8")


def validate(args, trial, tasks=FILES):
    replies = {}
    requests = set()
    for row, raw in records(args.source, tasks):
        if not FIELDS <= row.keys() <= FIELDS | COUNTS.keys():
            raise ValueError("missing or unexpected reply fields")
        task = row["task"]
        if task not in tasks or task in replies:
            raise ValueError(f"unknown or duplicate task {task!r}")
        for key, expected in (("runId", args.run_id), ("model", trial["model"]),
                              ("trialSha256", args.trial_sha256), ("replySha256", digest(raw)),
                              ("promptSha256", trial["prompts"][task]["sha256"])):
            if row[key] != expected:
                raise ValueError(f"{key} mismatch for {task}")
        request = row["requestId"]
        if not isinstance(request, str) or not request.strip() or request in requests:
            raise ValueError(f"invalid or duplicate requestId for {task}")
        requests.add(request)
        for key in COUNTS:
            count = row.get(key)
            if count is not None and (type(count) is not int or count < 0):
                raise ValueError(f"invalid {key} for {task}")
        status = row["status"]
        if status not in ("answer", "refusal", "timeout", "error", "missing"):
            raise ValueError(f"invalid status for {task}")
        if status == "missing" and raw:
            raise ValueError(f"unexpected reply for missing task {task}")
        if status == "answer" and not raw.strip():
            row["status"] = "empty"
        replies[task] = row, raw
    if replies.keys() != set(tasks):
        raise ValueError("incomplete batch, record unanswered tasks explicitly")
    return replies


def controller(mode, *args, data=b""):
    scoring = mode == "score"
    result = subprocess.run([sys.executable, "-IB", TRIALS / "trial.py", mode, *args],
                            input=data, stdout=subprocess.PIPE, timeout=280 if scoring else 10)
    if not result.stdout or result.returncode not in ((0, 1) if scoring else (0,)):
        raise ValueError(f"trial {mode} failed")
    return decode(result.stdout), result.returncode


def capture(bundle, row, raw):
    task = row["task"]
    flags = []
    for key, flag in COUNTS.items():
        if row.get(key) is not None:
            flags.extend([flag, str(row[key])])
    if row["status"] == "answer":
        receipt, _ = controller("capture", bundle, task, *flags, data=raw)
    else:
        receipt, _ = controller("capture", bundle, task, "--missing", *flags)
        (bundle / "first" / task / "reply.raw").write_bytes(raw)
    return {"requestId": row["requestId"], "status": row["status"], "bytes": len(raw),
            "replySha256": row["replySha256"], "receiptSha256": receipt["receiptSha256"]}


def import_batch(args):
    if not args.run_id.strip():
        raise ValueError("expected a nonempty run ID")
    data, trial, prompts = prepared(args.trial, args.trial_sha256)
    first = args.trial / "first"
    if first.exists() or first.is_symlink():
        raise ValueError("prepare a fresh trial without existing captures")
    replies = validate(args, trial)
    # Publish only after every capture has succeeded.
    with tempfile.TemporaryDirectory(dir=args.destination.parent) as scratch:
        bundle = Path(scratch) / "trial"
        bundle.mkdir(mode=0o700)
        (bundle / "trial.json").write_bytes(data)
        (bundle / "prompts").mkdir()
        for task, prompt in prompts.items():
            (bundle / "prompts" / f"{task}.txt").write_bytes(prompt)
        attempts = {task: capture(bundle, *replies[task]) for task in trial["order"]}
        record = {"schema": "oil.external.v1", "trialSha256": args.trial_sha256,
                  "runId": args.run_id, "attempts": attempts}
        manifest = (json.dumps(record, indent=2) + "\n").encode()
        (bundle / "external.json").write_bytes(manifest)
        if args.destination.exists() or args.destination.is_symlink():
            raise ValueError(f"destination exists: {args.destination}")
        bundle.rename(args.destination)
    print(json.dumps({"importSha256": digest(manifest), **record}, indent=2))


def score(args):
    bundle = args.bundle
    record = decode(checked(bundle / "external.json", args.import_sha256))
    if record["schema"] != "oil.external.v1" or record["attempts"].keys() != FILES.keys():
        raise ValueError("expected a complete external import")
    prepared(bundle, record["trialSha256"])
    for task, attempt in record["attempts"].items():
        folder = bundle / "first" / task
        if folder.parent.is_symlink() or folder.is_symlink():
            raise ValueError(f"linked capture directory for {task}")
        receipt = decode(checked(folder / "receipt.json", attempt["receiptSha256"]))
        answer = attempt["status"] == "answer"
        if receipt["missing"] != (not answer):
            raise ValueError(f"receipt disagrees with status for {task}")
        filename = "solution.oil" if answer else "reply.raw"
        checked(folder / filename, attempt["replySha256"])
    flags = []
    if args.seed:
        flags.extend(["--seed", args.seed])
    if args.emulator:
        flags.extend(["--emulator", args.emulator])
    report, status = controller("score", bundle, *flags)
    if (report["trialSha256"] != record["trialSha256"]
            or report["evaluation"]["tasks"].keys() != FILES.keys()
            or report["evaluation"]["totals"]["attempts"] != len(FILES)):
        raise ValueError("scored a different trial or incomplete task set")
    for task, attempt in record["attempts"].items():
        if report["responses"][task]["receiptSha256"] != attempt["receiptSha256"]:
            raise ValueError(f"scored a different receipt for {task}")
    print(json.dumps({"schema": "oil.external.report.v1", "importSha256": args.import_sha256,
                      "external": record, "report": report}, indent=2))
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(required=True)
    collect = modes.add_parser("import", help="validate raw replies without executing them")
    collect.add_argument("trial", type=Path, metavar="PREPARED_TRIAL")
    collect.add_argument("source", type=Path, metavar="JSONL_OR_DIR")
    collect.add_argument("destination", type=Path, metavar="NEW_DIR")
    collect.add_argument("--trial-sha256", required=True)
    collect.add_argument("--run-id", required=True)
    collect.set_defaults(run=import_batch)
    evaluate = modes.add_parser("score", help="execute only in an isolated scoring environment")
    evaluate.add_argument("bundle", type=Path)
    evaluate.add_argument("--import-sha256", required=True)
    evaluate.add_argument("--seed", type=Path)
    evaluate.add_argument("--emulator")
    evaluate.set_defaults(run=score)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError,
            subprocess.TimeoutExpired) as exc:
        print(f"external error: {exc}", file=sys.stderr)
        sys.exit(2)
