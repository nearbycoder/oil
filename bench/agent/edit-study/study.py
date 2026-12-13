"""Verify the precommitment or compare reviewed observations. Never execute a submission."""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import random
import re
import sys

HERE = Path(__file__).resolve().parent
PUBLIC = ("plan.json", "tasks.json", "roster.json", "README.md", "study.py", "test.py")
MEASURES = ("inputTokens", "outputTokens", "elapsedMs", "edits", "toolCalls")
CASES = ("legacy", "independent")
STATUSES = ("submitted", "failedPatch", "refused", "missing", "error", "timeout", "limit")
GATES = ("scope", "lock", "check", "test", "build", "timeout", "error", "observed")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    require(not path.is_symlink() and path.is_file(), "expected a regular file")
    return path.read_bytes()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pin(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "invalid digest")


def checked(path, expected):
    pin(expected)
    data = read(path)
    require(sha(data) == expected, "artifact digest mismatch")
    return data


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate field")
    return obj


def decode(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique)


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def fields(obj, *names):
    require(type(obj) is dict and obj.keys() == set(names), "unexpected or missing fields")


def task_ids(plan):
    return {f"e{i:02d}": "common" if i <= plan["tasks"]["common"] else "new"
            for i in range(1, sum(plan["tasks"].values()) + 1)}


def schedule(plan):
    tasks = task_ids(plan)
    rows = []
    for trial in range(1, plan["attemptsPerCell"] + 1):
        # Randomize the pairs within each wave. Opposite leads for A and B
        # give three baseline-first and three candidate-first pairs per task.
        pairs = [(t, a) for t in tasks for a in plan["agents"]]
        for task, agent in sorted(pairs, key=lambda p: sha(canonical([plan["orderSeed"], trial, *p]))):
            flip = (int(task[1:]) + trial + (agent == "b")) % 2
            for condition in plan["conditions"][::-1 if flip else 1]:
                rows.append([f"r{len(rows)+1:03d}", task, agent, trial, condition])
    return rows


def verify(expected=None):
    studied = sha(canonical({name: sha(read(HERE / name)) for name in PUBLIC}))
    require(read(HERE / "study.sha256") == (studied + "\n").encode(), "public freeze changed")
    require(expected is None or expected == studied, "wrong independent study pin")
    plan, tasks, roster = [decode(read(HERE / name)) for name in PUBLIC[:3]]
    require(canonical(roster) == canonical(schedule(plan)), "roster mismatch")
    require(tasks.keys() == task_ids(plan).keys() and not tasks.keys() & set(plan["exclude"]["tasks"]),
            "wrong task set")
    digests = set()
    for task, group in task_ids(plan).items():
        row = tasks[task]
        fields(row, "group", "delivery", "oracle", "control")
        require(row["group"] == group, "wrong stratum")
        for name in ("delivery", "oracle", "control"):
            value = row[name]
            pin(value)
            require(value not in digests, "reused commitment")
            digests.add(value)
    return studied, plan, tasks, roster


def directory(path, names):
    require(not path.is_symlink() and path.is_dir() and
            {p.name for p in path.iterdir()} == set(names), "unexpected package contents")


def manifest(root):
    require(not root.is_symlink() and root.is_dir(), "invalid package directory")
    result = {}
    for path in sorted(root.iterdir()):
        require(not path.is_symlink(), "linked input")
        if path.is_dir():
            for name, value in manifest(path).items():
                result[path.name + "/" + name] = value
        else:
            result[path.name] = sha(read(path))
    require(result, "empty directory")
    return result


def commit_tree(task, name, salt, files):
    require(len(salt) == 32, "wrong salt size")
    return sha(b"oil.edit.v1\0" + salt + canonical([task, name, files]))


def validate_output(row):
    fields(row, "status", "stdoutHex", "stderrHex")
    require(type(row["status"]) is int and 0 <= row["status"] <= 255, "bad exit status")
    for key in ("stdoutHex", "stderrHex"):
        data = row[key]
        require(type(data) is str and len(data) <= 2 * 1048576 and len(data) % 2 == 0 and
                re.fullmatch("[0-9a-f]*", data), "bad stream")


def private(root, plan, tasks):
    # Check against the exact suite and pilot manifests, without reading their source files.
    old = plan["exclude"]
    known = {s.split("  ")[0] for s in checked(HERE.parent / "tasks/SHA256SUMS",
                                               old["suiteSha256"]).decode().splitlines()}
    pilot = decode(checked(HERE.parent / "pilot/trial-report.json", old["pilotSha256"]))
    known.update(row["answerSha256"] for row in pilot["responses"].values())
    directory(root, tasks)
    seen, expected = set(), {}
    for task, row in tasks.items():
        base = root / task
        directory(base, ("salt", "delivery", "oracle", "control"))
        salt = read(base / "salt")
        for name in ("delivery", "oracle", "control"):
            files = manifest(base / name)
            require(commit_tree(task, name, salt, files) == row[name], "private commitment mismatch")
            require(not known.intersection(files.values()), "public fixture overlap")
        brief = read(base / "delivery/brief.txt")
        require(brief.strip() and brief not in seen and salt not in seen, "repeated task or salt")
        seen.update((brief, salt))
        cases = decode(read(base / "oracle/expected.json"))
        fields(cases, *CASES)
        for output in cases.values():
            validate_output(output)
        expected[task] = cases
    return expected


def utc(value):
    dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    require(dt.strftime("%Y-%m-%dT%H:%M:%SZ") == value, "invalid UTC time")
    return dt


def binding(data, studied, plan):
    fields(data, "schema", "studySha256", "approvedUtc", "reviewer", "observer", "reviewSha256",
           "isolationSha256", "harnessSha256", "agents", "conditions", "attest")
    require(data["schema"] == "oil.edit.binding.v1" and data["studySha256"] == studied,
            "wrong binding identity")
    utc(data["approvedUtc"])
    for key in ("reviewSha256", "isolationSha256", "harnessSha256"):
        pin(data[key])
    fields(data["attest"], "recordedBeforeCollection", "noPilotReuse", "exposureReviewed",
           "withheld", "independentConfigurations", "controlsVerified", "authorized")
    require(all(v is True for v in data["attest"].values()), "incomplete independent review")
    fields(data["agents"], *plan["agents"])
    people = [data["reviewer"], data["observer"]]
    for agent in data["agents"].values():
        fields(agent, "operator", "modelSha256", "runnerSha256", "settingsSha256")
        people.append(agent["operator"])
    require(all(type(p) is str and re.fullmatch("[a-z][a-z0-9_-]{0,63}", p) for p in people)
            and len(set(people)) == len(people), "expected distinct operator and review IDs")
    for key in ("modelSha256", "runnerSha256", "settingsSha256"):
        values = [a[key] for a in data["agents"].values()]
        for value in values:
            pin(value)
        require(len(set(values)) == len(values), "reused agent identity")
    conditions = data["conditions"]
    fields(conditions, *plan["conditions"])
    for entry in conditions.values():
        fields(entry, "revision", "seedSha256", "workflowSha256")
        require(re.fullmatch("[0-9a-f]{40}", entry["revision"]), "expected full commit")
        pin(entry["seedSha256"])
        pin(entry["workflowSha256"])
    for key in ("revision", "seedSha256"):
        require(conditions["baseline"][key] == plan["baseline"][key], "baseline changed")
    for key in ("revision", "workflowSha256"):
        require(conditions["candidate"][key] != conditions["baseline"][key], "unchanged workflow")


def passes(observation, expected):
    if observation is None:
        return False
    fields(observation, "snapshotSha256", "gate", "outputs")
    pin(observation["snapshotSha256"])
    outputs, gate = observation["outputs"], observation["gate"]
    require(gate in GATES and type(outputs) is dict and outputs.keys() <= expected.keys(),
            "invalid observation")
    require(gate == "observed" or not outputs, "output after failed gate")
    for output in outputs.values():
        validate_output(output)
    return gate == "observed" and outputs == expected


def attempt(row, slot, expected, budget):
    run, task, agent, trial, condition = slot
    fields(row, "run", "status", "logSha256", *MEASURES, "first", "final")
    status = row["status"]
    require(row["run"] == run and status in STATUSES, "missing, reordered or invalid attempt")
    pin(row["logSha256"])
    counts = {key: row[key] for key in MEASURES}
    require(all(v is None or (type(v) is int and 0 <= v < 2**63) for v in counts.values()),
            "invalid measurement")
    # A known partial sum can already disqualify an over-budget attempt.
    counts["totalTokens"] = None
    measured = (row["inputTokens"] or 0) + (row["outputTokens"] or 0)
    if None not in (row["inputTokens"], row["outputTokens"]):
        counts["totalTokens"] = measured
    over = measured > budget["totalTokens"] or any(
        (counts[k] or 0) > limit for k, limit in budget.items())
    first = passes(row["first"], expected)
    final = passes(row["final"], expected)
    if status == "submitted":
        require(row["edits"] != 0 and row["inputTokens"] != 0 and row["outputTokens"] != 0,
                "submission without an edit or inference")
        if row["first"] and row["final"]:
            same = row["first"]["snapshotSha256"] == row["final"]["snapshotSha256"]
            require(same or row["edits"] != 1, "two snapshots with one edit")
            require(not same or row["first"] == row["final"], "conflicting observation for one snapshot")
    else:
        require(row["first"] is None and row["final"] is None, "observations for a non-submission")
    return dict(run=run, task=task, agent=agent, trial=trial, condition=condition, status=status,
                firstGate=row["first"]["gate"] if row["first"] else None,
                finalGate=row["final"]["gate"] if row["final"] else None,
                overBudget=over, firstPass=first and not over, verified=final and not over, **counts)


def audit(data, bound, binding_pin, plan, roster, expected):
    fields(data, "schema", "bindingSha256", "reviewer", "reviewSha256", "archiveSha256",
           "observationsSha256", "collectionStartUtc", "fullRosterAudited", "attempts")
    require(data["schema"] == "oil.edit.evidence.v1" and data["bindingSha256"] == binding_pin and
            data["reviewer"] == bound["reviewer"] and data["fullRosterAudited"] is True and
            utc(data["collectionStartUtc"]) > utc(bound["approvedUtc"]), "invalid review")
    for key in ("reviewSha256", "archiveSha256", "observationsSha256"):
        pin(data[key])
    rows = data["attempts"]
    require(type(rows) is list and len(rows) == len(roster), "incomplete roster")
    result = [attempt(row, slot, expected[slot[1]], plan["budget"])
              for slot, row in zip(roster, rows)]
    require(len({row["logSha256"] for row in rows}) == len(rows), "reused run receipt")
    return result


def summary(rows):
    n = len(rows)
    first = sum(r["firstPass"] for r in rows)
    successes = sum(r["verified"] for r in rows)
    usage = {}
    for field in (*MEASURES, "totalTokens"):
        values = [r[field] for r in rows if r[field] is not None]
        usage[field] = dict(observedTotal=sum(values) if values else None, missing=n-len(values))
    # Include the known side of partial usage, but never certify a partial ratio.
    tokens = usage["totalTokens"]
    known = [usage[k]["observedTotal"] for k in ("inputTokens", "outputTokens")
             if usage[k]["observedTotal"] is not None]
    tokens["observedTotal"] = sum(known) if known else None
    measured = None
    if successes and known:
        measured = dict(numerator=sum(known), denominator=successes)
    ratio = None if tokens["missing"] else measured
    return dict(attempts=n, statuses=dict(Counter(r["status"] for r in rows)),
                overBudget=sum(r["overBudget"] for r in rows), firstPass=first,
                firstPassRate=first/n, verified=successes, completionRate=successes/n,
                usage=usage, measuredTokensPerVerified=measured, tokensPerVerified=ratio)


def comparison(by_task, rule):
    # Each cluster contains both workflows, both agents and all three tries.
    # Recompute ratios of totals after sampling, never average task ratios.
    pairs = []
    incomplete = False
    for pair in by_task.values():
        a, b = pair["baseline"], pair["candidate"]
        if any(s["usage"][k]["missing"] for s in (a, b) for k in MEASURES):
            incomplete = True
        ta, tb = a["usage"]["totalTokens"], b["usage"]["totalTokens"]
        pairs.append((a["attempts"], a["verified"], b["verified"],
                      ta["observedTotal"] or 0, tb["observedTotal"] or 0,
                      ta["missing"] + tb["missing"]))

    def estimate(sample):
        n, a, b, ta, tb, missing = map(sum, zip(*sample))
        ratio = None if missing or not a or not b or not ta else (tb*a)/(ta*b)
        return (b-a)/n, ratio

    delta, ratio = estimate(pairs)
    rng = random.Random(rule["seed"])
    draws = rule["draws"]
    deltas, ratios = [], []
    for _ in range(draws):
        d, r = estimate(rng.choices(pairs, k=len(pairs)))
        deltas.append(d)
        if r is not None:
            ratios.append(r)

    def interval(values):
        if len(values) != draws:
            return None
        ordered = sorted(values)
        tail = round(draws * (1-rule["confidence"]) / 2)
        return [ordered[tail], ordered[draws-1-tail]]

    dc, rc = interval(deltas), interval(ratios)
    decision = "inconclusive"
    if rc is not None and ratio is not None and not incomplete:
        if dc[0] >= rule["minCompletionDifference"] and rc[1] <= rule["maxCostRatio"]:
            decision = "meetsTarget"
        elif dc[1] < rule["minCompletionDifference"] or rc[0] > rule["maxCostRatio"]:
            decision = "missesTarget"
    return dict(tasks=len(pairs), completionDifference=delta, completionInterval=dc,
                costRatio=ratio, costRatioInterval=rc, undefinedCostDraws=draws-len(ratios),
                incompleteMeasurements=incomplete, decision=decision)


def report(rows, plan):
    def split(group):
        return {c: summary([r for r in group if r["condition"] == c]) for c in plan["conditions"]}
    strata = {}
    ids = task_ids(plan)
    for group in plan["tasks"]:
        selected = [r for r in rows if ids[r["task"]] == group]
        tasks = {t: split([r for r in selected if r["task"] == t])
                 for t in ids if ids[t] == group}
        agents = {a: split([r for r in selected if r["agent"] == a]) for a in plan["agents"]}
        strata[group] = dict(byTask=tasks, byAgent=agents, totals=split(selected),
                             firstTrial=split([r for r in selected if r["trial"] == 1]))
        if group == plan["analysis"]["primary"]:
            strata[group]["comparison"] = comparison(tasks, plan["analysis"])
    return dict(strata=strata, attempts=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("verify", "bind", "score"):
        cmd = modes.add_parser(mode)
        cmd.add_argument("--private", type=Path, required=mode != "verify")
        cmd.add_argument("--study-sha256", required=mode != "verify")
        if mode != "verify":
            cmd.add_argument("--binding", type=Path, required=True)
            cmd.add_argument("--binding-sha256", required=True)
        if mode == "score":
            cmd.add_argument("--evidence", type=Path, required=True)
            cmd.add_argument("--evidence-sha256", required=True)
    args = parser.parse_args()
    try:
        studied, plan, tasks, roster = verify(args.study_sha256)
        result = dict(schema="oil.edit.report.v1", studySha256=studied, mode=args.mode,
                      planned=len(roster), tasks=plan["tasks"], privateVerified=False, scored=False)
        if args.private:
            expected = private(args.private, plan, tasks)
            result["privateVerified"] = True
        if args.mode != "verify":
            bound = decode(checked(args.binding, args.binding_sha256))
            binding(bound, studied, plan)
            result["bindingSha256"] = args.binding_sha256
        if args.mode == "score":
            evidence = decode(checked(args.evidence, args.evidence_sha256))
            rows = audit(evidence, bound, args.binding_sha256, plan, roster, expected)
            result.update(scored=True, evidenceSha256=args.evidence_sha256, **report(rows, plan))
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError):
        # Avoid echoing paths, keys and private values in command logs.
        print('{"decision":"rejected","scored":false}')
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
