"""Collect a frozen prompt trial with one trusted local process per task."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import tempfile
import time

# Only trust the adjacent importer and its public preparation API, including under -I.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import decode, digest, prepared, read

FILE_LIMIT = 4 * 1024 * 1024
TOKENS = {"inputTokens", "outputTokens"}


def encode(value):
    return (json.dumps(value, indent=2) + "\n").encode()


def limits():
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))


def runner_digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def invoke(runner, prompt, trial, cwd):
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "HOME": str(cwd),
           "TMPDIR": str(cwd), "OIL_MODEL": trial["model"]}
    if trial["maxOutputTokens"] is not None:
        env["OIL_MAX_OUTPUT_TOKENS"] = str(trial["maxOutputTokens"])
    with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as out, \
            tempfile.TemporaryFile() as err:
        source.write(prompt)
        source.seek(0)
        started = time.monotonic_ns()
        deadline = started + trial["seconds"] * 1_000_000_000
        code = None
        try:
            child = subprocess.Popen([runner], stdin=source, stdout=out, stderr=err,
                                     cwd=cwd, env=env, start_new_session=True, preexec_fn=limits)
        except OSError as exc:
            finished = time.monotonic_ns()
            status, reason = "error", f"launch_errno_{exc.errno}"
        else:
            # If startup used the budget, only poll for an already completed exit.
            remaining = max(0, deadline - time.monotonic_ns())
            expired = False
            try:
                code = child.wait(timeout=remaining / 1_000_000_000)
            except subprocess.TimeoutExpired:
                expired = True
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                code = child.wait(timeout=5)
            # wait() may observe an exit after its timeout. Decide before rounding
            # to archive milliseconds, using the same reading for both.
            finished = time.monotonic_ns()
            if expired or finished > deadline:
                status, reason = "timeout", "deadline"
            else:
                status, reason = {0: ("answer", None), 3: ("refusal", None),
                                  4: ("missing", None)}.get(code, ("error", "runner_exit"))
        elapsed = (finished - started) // 1_000_000
        out.seek(0)
        err.seek(0)
        reply, stderr = out.read(), err.read()
    if status != "timeout":
        if max(len(reply), len(stderr)) >= FILE_LIMIT:
            status, reason = "error", "file_limit"
        elif status == "missing" and reply:
            status, reason = "error", "nonempty_missing"
    return reply, stderr, status, reason, code, elapsed


def attempt(args, trial, task, number, prompt):
    logs = args.destination / "logs"
    usage = {}
    with tempfile.TemporaryDirectory() as work:
        cwd = Path(work)
        reply, stderr, status, reason, code, elapsed = invoke(args.runner, prompt, trial, cwd)
        path = cwd / "usage.json"
        if path.exists() or path.is_symlink():
            try:
                sidecar = read(path)
                (logs / f"{task}.usage").write_bytes(sidecar)
                counts = decode(sidecar)
                if not counts.keys() <= TOKENS or any(type(n) is not int or n < 0
                                                       for n in counts.values()):
                    raise ValueError("expected nonnegative token counts")
                usage = counts
            except (OSError, ValueError, RecursionError):
                if status != "timeout":
                    status, reason = "error", "invalid_usage"
        budget = trial["maxOutputTokens"]
        if budget and usage.get("outputTokens", 0) > budget and status != "timeout":
            status, reason = "error", "token_budget"
    row = {"task": task, "runId": args.run_id, "requestId": f"{args.run_id}/{number:02d}",
           "model": trial["model"], "trialSha256": args.trial_sha256, "status": status,
           "promptSha256": digest(prompt), "replySha256": digest(reply), "elapsedMs": elapsed,
           **usage}
    replies = args.destination / "replies"
    (replies / f"{task}.raw").write_bytes(reply)
    (replies / f"{task}.json").write_bytes(encode(row))
    (logs / f"{task}.stderr").write_bytes(stderr)
    outcome = "empty" if status == "answer" and not reply.strip() else status
    return {**row, "outcome": outcome, "exitCode": code, "reason": reason, "promptBytes": len(prompt),
            "replyBytes": len(reply), "stderrBytes": len(stderr)}


def collect(args):
    if args.private:
        from private import load_draft
        trial, prompts = load_draft(args.trial, args.trial_sha256)
    else:
        _, trial, prompts = prepared(args.trial, args.trial_sha256)
    if (args.trial / "first").exists() or (args.trial / "first").is_symlink():
        raise ValueError("expected a preparation without captures")
    if not args.run_id.strip():
        raise ValueError("expected a nonempty run ID")
    for field in ("seconds", "maxOutputTokens"):
        if field == "maxOutputTokens" and trial[field] is None:
            continue
        if type(trial[field]) is not int or trial[field] <= 0:
            raise ValueError(f"prepare a positive {field} budget")
    args.runner = args.runner.resolve(strict=True)
    if not args.runner.is_file() or not os.access(args.runner, os.X_OK):
        raise ValueError("expected an executable runner")
    manifest = {
        "schema": "oil.collection.v1", "runId": args.run_id, "trialSha256": args.trial_sha256,
        "model": trial["model"], "order": trial["order"], "seconds": trial["seconds"],
        "maxOutputTokens": trial["maxOutputTokens"], "fileLimit": FILE_LIMIT,
        "runnerSha256": runner_digest(args.runner), "collectorSha256": digest(read(Path(__file__))),
        "startedUtc": datetime.now(timezone.utc).isoformat(),
    }
    if args.private and (args.run_id != trial["runId"] or
                         manifest["runnerSha256"] != trial["runnerSha256"]):
        raise ValueError("runner or run ID differs from the private commitment")
    root = args.destination
    root.mkdir(mode=0o700)
    (root / "replies").mkdir()
    (root / "logs").mkdir()
    manifest["attempts"] = [attempt(args, trial, task, i, prompts[task])
                            for i, task in enumerate(trial["order"], 1)]
    if runner_digest(args.runner) != manifest["runnerSha256"]:
        raise ValueError("runner changed during collection")
    (root / "collection.json").write_bytes(encode(manifest))
    checks = "".join(f"{digest(read(p))}  {p.relative_to(root)}\n"
                     for p in sorted(root.rglob("*")) if p.is_file()).encode()
    (root / "SHA256SUMS").write_bytes(checks)
    answers = sum(r["outcome"] == "answer" for r in manifest["attempts"])
    print(json.dumps({"checksumsSha256": digest(checks), "attempts": len(prompts),
                      "nonemptyAnswers": answers, "runId": args.run_id}))
    return int(answers != len(prompts))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path, metavar="PREPARED_TRIAL")
    parser.add_argument("destination", type=Path, metavar="NEW_DIR")
    parser.add_argument("--runner", type=Path, required=True)
    parser.add_argument("--trial-sha256", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--private", action="store_true", help="require a private draft package")
    args = parser.parse_args()
    try:
        return collect(args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError,
            subprocess.SubprocessError) as exc:
        print(f"collection error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
