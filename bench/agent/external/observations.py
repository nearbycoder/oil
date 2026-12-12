"""Compare a pinned observer log to the audited package. No subprocesses or source evaluation."""
from collections import Counter
import re

from run import decode

HEADER = {"suiteId", "runId", "observationRunId", "trialSha256", "reviewSha256",
          "checksumsSha256", "seedSha256", "scorerSha256"}
TASK = {"task", "replySha256", "check", "build", "cases"}
CASE = {"id", "args", "stdinHex", "outcome", "status", "stdoutHex", "stderrHex"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def index(rows, key, allowed, fields):
    require(isinstance(rows, list), f"expected a list of observations by {key}")
    result = {}
    for row in rows:
        require(isinstance(row, dict) and row.keys() == fields, f"invalid {key} observation fields")
        name = row[key]
        require(name in allowed and name not in result, f"unknown or repeated {key} observation")
        result[name] = row
    return result


def compare(expected, actual):
    if actual is None:
        return ["missing"]
    require(all(expected[k] == actual[k] for k in ("args", "stdinHex")), "case input mismatch")
    for field in ("stdoutHex", "stderrHex"):
        require(re.fullmatch("(?:[0-9a-f]{2})*", actual[field]), f"invalid observed {field}")
    outcome, status = actual["outcome"], actual["status"]
    if outcome in ("error", "timeout"):
        require(status is None, "unexpected exit status for interrupted case")
        return [outcome]
    require(outcome == "exit" and type(status) is int and 0 <= status <= 255, "invalid observed exit")
    return [k for k in ("status", "stdoutHex", "stderrHex") if actual[k] != expected[k]]


def task_score(outcome, reply_hash, expected, observed):
    row = {"firstCheck": False, "firstBehavior": False, "totalCases": len(expected),
           "observedCases": 0, "passedCases": 0}
    if outcome != "answer":
        require(observed is None, "cannot credit observations to a non-answer")
        return dict(row, failure="collection." + outcome)
    if observed is None:
        return dict(row, failure="missingObservation")
    require(observed["replySha256"] == reply_hash, "observed different source bytes")
    check, build = observed["check"], observed["build"]
    stages = ("ok", "error", "timeout")
    require(check in stages and (build in stages if check == "ok" else build == "skipped"),
            "invalid check and build outcomes")
    row["firstCheck"] = check == "ok"
    if build != "ok":
        require(observed["cases"] == [], "cases supplied without a successful build")
        return dict(row, failure="build." + build if check == "ok" else "check." + check)
    cases = index(observed["cases"], "id", {c["id"] for c in expected}, CASE)
    row["observedCases"] = len(cases)
    failures = Counter()
    for case in expected:
        differences = compare(case, cases.get(case["id"]))
        if differences:
            failures.update(differences)
        else:
            row["passedCases"] += 1
    if failures:
        return dict(row, failure="cases", caseFailures=dict(failures))
    return dict(row, firstBehavior=True)


def score(log, trial, cases, audit):
    require(log.keys() == HEADER | {"schema", "tasks"}
            and log["schema"] == "oil.private.observations.v1", "invalid observer log")
    for field in sorted(HEADER):
        require(log[field] == audit[field], f"observer mismatch for {field}")
    observed = index(log["tasks"], "task", trial["order"], TASK)
    # Drive both denominators from the committed plan, even if the log is empty.
    rows = {}
    for name in trial["order"]:
        rows[name] = task_score(audit["outcomes"][name], audit["replyHashes"][name],
                                decode(cases[name])["cases"], observed.get(name))
    totals = {key: sum(r[key] for r in rows.values())
              for key in ("firstCheck", "firstBehavior", "totalCases", "observedCases", "passedCases")}
    totals.update(attempts=len(rows), failedTasks=len(rows) - totals["firstBehavior"],
                  falsePositives=totals["firstCheck"] - totals["firstBehavior"],
                  failedCases=totals["totalCases"] - totals["passedCases"])
    return {"decision": "scored", "taskResults": rows, "totals": totals}
