"""Freeze a multi-agent roster and recheck private trial evidence without executing submissions."""
import argparse
from collections import Counter
from itertools import chain
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from private import directory, encode, inputs, require, valid_id, verify
from run import COUNTS, checked, decode, digest, read

CONDITIONS = ("suiteId", "guideSha256", "seconds", "maxOutputTokens", "seedSha256", "scorerSha256")
IDENTITY = ("model", "modelSnapshotSha256", "runnerSha256")
UNAVAILABLE = ("failed", "refused", "skipped", "partial")


def children(root):
    require(root.is_dir() and not root.is_symlink(), f"invalid directory {root}")
    paths = sorted(root.iterdir())
    require(paths and all(valid_id(p.name) and not p.is_symlink() and p.is_dir() for p in paths),
            f"expected nonempty ID directories in {root}")
    return paths


def freeze(args):
    agents, runs, ids = {}, {}, set()
    common = None
    for agent in children(args.packages):
        for package in children(agent):
            directory(package / "draft", {"trial.json", "prompts"})
            data = read(package / "draft/trial.json")
            pin = digest(data)
            verify(argparse.Namespace(mode="verify", package=package, trial_sha256=pin,
                                      seed=args.seed, scorer=args.scorer))
            trial = decode(data)
            run, observation = trial["runId"], trial["observationRunId"]
            require(run == package.name, f"run directory mismatch for {run}")
            require(not ids.intersection((run, observation)), f"reused run or observation ID for {run}")
            ids.update((run, observation))
            identity = {key: trial[key] for key in IDENTITY}
            require(agents.setdefault(agent.name, identity) == identity,
                    f"agent identity changed for {agent.name}")
            # Each package has an independent salt. Compare verified files privately,
            # without publishing an unsalted digest or requiring the same task order.
            cases = inputs(package / "oracle/cases", trial["order"], "json")
            conditions = {key: trial[key] for key in CONDITIONS}
            current = (conditions, trial["prompts"], cases)
            if common is None:
                common = current
            require(current == common, f"different conditions, prompts or cases for {run}")
            runs[run] = dict(agentId=agent.name, trialSha256=pin, observationRunId=observation)
    require(len(agents) >= 2, "expected at least two agents")
    conditions, _, cases = common
    sizes = {task: len(decode(data)["cases"]) for task, data in sorted(cases.items())}
    return dict(schema="oil.private.study.v1", studyPolicySha256=digest(read(HERE / "study.py")),
                conditions=conditions, taskCases=sizes, agents=agents, runs=runs)


def evidence(args, study):
    root = args.evidence
    require(root.is_dir() and not root.is_symlink(), "invalid evidence directory")
    index = decode(checked(root / "index.json", args.index_sha256))
    require(index.keys() == {"schema", "studySha256", "reviewer", "runs"}
            and index["schema"] == "oil.private.evidence.v1"
            and index["studySha256"] == args.study_sha256, "invalid evidence index or study pin")
    reviewer = index["reviewer"]
    require(isinstance(reviewer, str) and reviewer.strip() and "\0" not in reviewer, "invalid reviewer")
    reviewer.encode("utf-8")
    rows = index["runs"]
    require(isinstance(rows, dict) and rows.keys() == study["runs"].keys(),
            "expected exactly one disposition for every frozen run")
    collected = set()
    for run, plan in study["runs"].items():
        row = rows[run]
        require(isinstance(row, dict) and row.get("trialSha256") == plan["trialSha256"],
                f"trial mismatch for {run}")
        if row.get("status") == "collected":
            require(row.keys() == {"trialSha256", "status", "reviewSha256", "observationsSha256"},
                    f"expected review and observations pins for {run}")
            collected.add(run)
        else:
            require(row.keys() == {"trialSha256", "status", "reason"} and row["status"] in UNAVAILABLE
                    and valid_id(row["reason"]), f"invalid disposition or reason code for {run}")
    directory(root, {"index.json", *collected})
    return rows


def unavailable(status, sizes):
    # No usable archive. Keep every planned attempt and case without inventing
    # request IDs, replies, measurements or observations.
    tasks = {task: dict(firstCheck=False, firstBehavior=False, totalCases=n,
                        observedCases=0, passedCases=0, failure="run." + status)
             for task, n in sizes.items()}
    totals = dict(attempts=len(tasks), firstCheck=0, firstBehavior=0, falsePositives=0,
                  failedTasks=len(tasks), totalCases=sum(sizes.values()), observedCases=0,
                  passedCases=0, failedCases=sum(sizes.values()))
    measurements = {task: dict.fromkeys(COUNTS) for task in tasks}
    return dict(taskResults=tasks, measurements=measurements, totals=totals)


def costs(rows, totals):
    # Charge every measured attempt, even when it failed or has no observation.
    measured, sums = Counter(), Counter()
    for row in rows:
        for key in COUNTS:
            if row[key] is not None:
                measured[key] += 1
                sums[key] += row[key]
    result = {}
    successes = totals["firstBehavior"]
    for key in COUNTS:
        missing = totals["attempts"] - measured[key]
        ratio = None
        if missing:
            status = "incomplete"
        elif not successes:
            status = "noSuccesses"
        else:
            status = "complete"
            # Keep the exact ratio, including for large integer counts.
            ratio = dict(numerator=sums[key], denominator=successes)
        result[key] = dict(measuredAttempts=measured[key], missingAttempts=missing,
                           observedTotal=sums[key] if measured[key] else None,
                           status=status, perSuccess=ratio)
    return result


def score_run(args, run, plan, row):
    root = args.evidence / run
    directory(root, {"collection", "review.json", "observations.json"})
    return verify(argparse.Namespace(
        mode="score", package=args.packages / plan["agentId"] / run,
        trial_sha256=plan["trialSha256"], seed=args.seed, scorer=args.scorer,
        collection=root / "collection", review=root / "review.json", review_sha256=row["reviewSha256"],
        observations=root / "observations.json", observations_sha256=row["observationsSha256"]))


def score(args, study):
    rows = evidence(args, study)
    results, matches = {}, {}
    agents = {agent: Counter() for agent in study["agents"]}
    measurements = {agent: [] for agent in agents}
    totals = Counter()
    for run, plan in study["runs"].items():
        row = rows[run]
        if row["status"] == "collected":
            try:
                report = score_run(args, run, plan, row)
            except ValueError as exc:
                raise ValueError(f"run {run}: {exc}") from exc
            if report["decision"] == "quarantine":
                matches[run] = report["fixtureMatches"]
                continue
            require(report["decision"] == "scored", f"unscored run {run}")
            result = {k: report[k] for k in ("checksumsSha256", "outcomes", "replyHashes",
                                              "measurements", "taskResults", "totals")}
        else:
            result = unavailable(row["status"], study["taskCases"])
        counts = result["totals"]
        passed = counts["firstBehavior"] == counts["attempts"]
        agent = plan["agentId"]
        attempts = result["measurements"].values()
        measurements[agent].extend(attempts)
        results[run] = {**row, **result, "passed": passed, "costs": costs(attempts, counts)}
        for summary in (agents[agent], totals):
            summary.update(counts)
            summary.update(plannedRuns=1, passedRuns=int(passed), failedRuns=int(not passed))
    if matches:
        return dict(decision="quarantine", fixtureMatches=matches)
    return dict(decision="scored", runResults=results, agentTotals=agents, totals=totals,
                agentCosts={agent: costs(measurements[agent], agents[agent]) for agent in agents},
                costs=costs(chain.from_iterable(measurements.values()), totals))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("freeze", "score"):
        command = modes.add_parser(mode)
        command.add_argument("packages", type=Path)
        command.add_argument("--seed", required=True, type=Path)
        command.add_argument("--scorer", required=True, type=Path)
        if mode == "score":
            command.add_argument("evidence", type=Path)
            command.add_argument("--study-sha256", required=True)
            command.add_argument("--index-sha256", required=True)
    args = parser.parse_args()
    try:
        study = freeze(args)
        pin = digest(encode(study))
        result = dict(decision="frozen", studySha256=pin, study=study)
        if args.mode == "score":
            require(pin == args.study_sha256, "study differs from precollection pin")
            result.update(score(args, study), indexSha256=args.index_sha256)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        result = dict(decision="rejected", reason=str(exc))
    scored = result["decision"] == "scored"
    print(json.dumps(dict(schema="oil.private.study.report.v1", scored=scored, **result), indent=2))
    if scored:
        return int(result["totals"]["failedRuns"] != 0)
    return {"rejected": 2, "quarantine": 1}.get(result["decision"], 0)


if __name__ == "__main__":
    sys.exit(main())
