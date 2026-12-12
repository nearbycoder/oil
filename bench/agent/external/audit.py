"""Check an externally reviewed collection without importing or executing submissions."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import signal
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run import COUNTS, SUITE_SHA256, TRIALS, checked, decode, digest, prepared, read, validate

PILOT_SHA256 = "57dc2ece759b40e5c7743a346006925982d00b8f6fabb02f89d99a98df769eb0"
PINS = ("runnerSha256", "modelSnapshotSha256", "trialSha256", "checksumsSha256")
CLAIMS = ("isolatedContexts", "automaticFirstReplies", "toolsDisabled")
LIMIT = 4 * 1024 * 1024
TOKENS = {"inputTokens", "outputTokens"}
ARCHIVE = {"schema", "runnerSha256", "runId", "trialSha256", "collectorSha256", "startedUtc",
           "order", "model", "seconds", "maxOutputTokens", "fileLimit", "attempts"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def review_file(args, extra_claims=()):
    doc = decode(checked(args.review, args.review_sha256))
    require(doc.get("schema") == "oil.external.review.v1", "expected an external review")
    require(doc.get("origin") == "independent", "internal runs and controls are excluded")
    for field in ("reviewer", "runId"):
        require(isinstance(doc.get(field), str) and doc[field].strip() and "\0" not in doc[field],
                f"missing or invalid {field}")
        doc[field].encode("utf-8")
    for field in PINS:
        require(re.fullmatch("[a-f0-9]{64}", doc.get(field, "")), f"missing or invalid {field}")
    for field in (*CLAIMS, *extra_claims):
        require(doc.get(field) is True, f"unverified {field}")
    require(doc.keys() == {"schema", "origin", "reviewer", "runId", *PINS, *CLAIMS, *extra_claims},
            "unexpected review fields")
    return doc


def collection(root, checksum, tasks):
    # Derive every allowed path locally. Never open a path from an incoming checksum list.
    for folder in (root, root / "logs", root / "replies"):
        require(not folder.is_symlink() and folder.is_dir(), f"invalid directory {folder.name}")
    require({p.name for p in root.iterdir()} == {"SHA256SUMS", "collection.json", "logs", "replies"},
            "unexpected collection contents")
    values = checked(root / "SHA256SUMS", checksum)
    paths = [root / "collection.json"]
    for subdir, extensions in (("logs", ("stderr", "usage")), ("replies", ("json", "raw"))):
        folder = root / subdir
        allowed = {f"{task}.{ext}" for task in tasks for ext in extensions}
        for p in folder.iterdir():
            require(p.name in allowed, f"unexpected {subdir} entry")
            paths.append(p)
    lines = []
    for path in sorted(paths):
        require(not path.is_symlink() and path.stat().st_size <= LIMIT, "linked or oversized file")
        lines.append(f"{digest(read(path))}  {path.relative_to(root)}\n")
    require(values == "".join(lines).encode(), "collection checksums do not match files")
    return decode(read(root / "collection.json"))


def known_answers():
    # Read pinned hashes only. No reference source or private cases enter a prompt.
    suite = checked(HERE.parent / "tasks/SHA256SUMS", SUITE_SHA256)
    known = {}
    for line in suite.decode().splitlines():
        sha, path = line.split("  ")
        if path.startswith("private/answers/"):
            known[sha] = "reference"
        if path.endswith("/solution.oil"):
            known[sha] = "starter"
    pilot = decode(checked(HERE.parent / "pilot/trial-report.json", PILOT_SHA256))
    for response in pilot["responses"].values():
        known[response["answerSha256"]] = "pilot"
    return known


def audit(args):
    review = review_file(args)
    _, trial, prompts = prepared(args.trial, review["trialSha256"])
    first = args.trial / "first"
    require(not first.exists() and not first.is_symlink(), "expected a preparation without captures")
    require(trial["prepareSha256"] == digest(read(TRIALS / "prepare.py")), "preparer mismatch")
    for field in ("seconds", "maxOutputTokens"):
        require(type(trial[field]) is int and trial[field] > 0, f"missing {field} budget")
    for field in ("seedSha256", "guideSha256"):
        require(re.fullmatch("[a-f0-9]{64}", trial[field]), f"invalid {field}")
    return check_collection(args, trial, prompts, review)


def check_usage(path, row):
    # A killed runner may leave a truncated sidecar. The collector retains it
    # without reporting counts, and preserves the timeout over a usage error.
    counts = {key: row[key] for key in TOKENS if key in row}
    if not path.exists():
        require(not counts and row["status"] != "answer", f"missing {path.name}")
        return "absent"
    data = read(path)
    try:
        usage = decode(data)
    except (ValueError, RecursionError):
        usage = None
    if usage is None or usage.keys() - TOKENS or any(type(n) is not int or n < 0 for n in usage.values()):
        require(not counts, f"reported counts from invalid {path.name}")
        return "invalid"
    require(counts == usage, f"inconsistent {path.name}")
    if row["status"] == "answer":
        require(counts.keys() == TOKENS, f"incomplete {path.name}")
    return "valid"


def check_outcome(event, row, trial, logs):
    task, status = row["task"], row["status"]
    code, reason = event["exitCode"], event["reason"]
    usage = check_usage(logs / f"{task}.usage", row)
    deadline = trial["seconds"] * 1000
    size = max(event["replyBytes"], event["stderrBytes"])
    if code is None:
        require(status == "error" and re.fullmatch("launch_errno_[1-9][0-9]*", reason)
                and not size and usage == "absent", f"invalid launch failure for {task}")
        return
    require(type(code) is int and -signal.NSIG < code <= 255, f"invalid exit code for {task}")
    if status == "timeout":
        # A process can exit between expiry and killpg, so the code need not be -9.
        require(reason == "deadline" and row["elapsedMs"] >= deadline,
                f"missing timeout evidence for {task}")
        return
    # Reconstruct the collector's precedence, including overrides of runner exits.
    # An unreadable sidecar is an invalid_usage error with no archived file.
    if usage == "invalid" or (usage == "absent" and reason == "invalid_usage"):
        expected = ("error", "invalid_usage")
    elif row.get("outputTokens", 0) > trial["maxOutputTokens"]:
        expected = ("error", "token_budget")
    elif size == LIMIT:
        expected = ("error", "file_limit")
    elif code == 4 and event["replyBytes"]:
        expected = ("error", "nonempty_missing")
    else:
        expected = {0: ("answer", None), 3: ("refusal", None),
                    4: ("missing", None)}.get(code, ("error", "runner_exit"))
    require((event["status"], reason) == expected, f"exit mismatch for {task}")
    if status == "answer":
        require(row["elapsedMs"] <= deadline, f"time budget exceeded for {task}")


def check_collection(args, trial, prompts, review):
    # The public and private loaders have already checked the task IDs and prompt hashes.
    args.run_id = review["runId"]
    args.trial_sha256 = review["trialSha256"]
    args.source = args.collection / "replies"
    archive = collection(args.collection, review["checksumsSha256"], prompts)
    require(archive.keys() == ARCHIVE, "missing or unexpected collection fields")
    require(archive["schema"] == "oil.collection.v1"
            and type(archive["fileLimit"]) is int and archive["fileLimit"] == LIMIT,
            "unexpected collection version or file limit")
    started = datetime.fromisoformat(archive["startedUtc"])
    require(started.tzinfo == timezone.utc and started.isoformat() == archive["startedUtc"],
            "invalid collection start time")
    for field in ("runnerSha256", "runId", "trialSha256"):
        require(archive[field] == review[field], f"review mismatch for {field}")
    for field in ("order", "model", "seconds", "maxOutputTokens"):
        require(type(archive[field]) is type(trial[field]) and archive[field] == trial[field],
                f"trial mismatch for {field}")
    require(archive["collectorSha256"] == digest(read(HERE / "collect.py")), "collector mismatch")
    require(isinstance(archive["attempts"], list) and len(archive["attempts"]) == len(prompts),
            "expected every attempt")
    replies = validate(args, trial, prompts)
    known = known_answers()
    matches, outcomes, measurements = {}, {}, {}
    logs = args.collection / "logs"
    for i, task in enumerate(trial["order"]):
        event = archive["attempts"][i]
        row, raw = replies[task]
        # validate() normalizes whitespace answers to empty. The collector keeps
        # the original status alongside that outcome. Compare JSON types too
        # because Python treats true, 1 and 1.0 as equal.
        expected = dict(row, outcome=row["status"], replyBytes=len(raw), promptBytes=len(prompts[task]),
                        stderrBytes=len(read(logs / f"{task}.stderr")))
        if row["status"] == "empty":
            expected["status"] = "answer"
        require(type(row["elapsedMs"]) is int and row["requestId"] == f"{args.run_id}/{i + 1:02d}"
                and event.keys() == expected.keys() | {"exitCode", "reason"}
                and all(type(event[k]) is type(v) and event[k] == v for k, v in expected.items()),
                f"event mismatch for {task}")
        check_outcome(event, row, trial, logs)
        outcomes[task] = row["status"]
        # Only expose counts after checking the event and any usage sidecar.
        measurements[task] = {key: row.get(key) for key in COUNTS}
        if row["replySha256"] in known:
            matches[task] = known[row["replySha256"]]
    return {"decision": "quarantine" if matches else "reviewable", "fixtureMatches": matches,
            "outcomes": outcomes, "measurements": measurements,
            "attempts": len(outcomes), "runId": args.run_id,
            "replyHashes": {k: row["replySha256"] for k, (row, _) in replies.items()},
            "collectorSha256": archive["collectorSha256"], "prepareSha256": trial["prepareSha256"],
            "reviewSha256": args.review_sha256, **{k: review[k] for k in PINS},
            **{k: trial[k] for k in ("model", "suiteSha256", "seedSha256", "guideSha256")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path, metavar="PREPARED")
    parser.add_argument("collection", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("--review-sha256", required=True)
    options = parser.parse_args()
    try:
        report = audit(options)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        report = {"decision": "rejected", "reason": str(exc)}
    print(json.dumps({"schema": "oil.external.audit.v1", "heldOut": False,
                      "scope": "public-suite-v1", **report}, indent=2))
    sys.exit({"reviewable": 0, "quarantine": 1, "rejected": 2}[report["decision"]])
