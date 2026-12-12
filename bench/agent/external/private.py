"""Commit private CLI tasks and score independent observations without running code."""
import argparse
import json
from pathlib import Path
import re
import secrets
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run import FILES, TRIALS, checked, decode, digest, read

PINS = {"seedSha256", "scorerSha256", "runnerSha256", "modelSnapshotSha256"}
PLAN = PINS | {"suiteId", "runId", "observationRunId", "model", "order", "seconds", "maxOutputTokens"}
POLICIES = {"auditSha256": "audit.py", "policySha256": "observations.py"}
INTRO = b"""Write a complete single-file Oil program including main. Use no imports or tools.
Submit only your first, untested source bytes, without Markdown or explanation.

## Guide

"""
TASK_HEADER = b"\n\n## Task\n\n"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def directory(root, names):
    require(not root.is_symlink() and root.is_dir(), "expected an unlinked directory")
    require({p.name for p in root.iterdir()} == set(names), f"unexpected contents in {root.name}")


def valid_id(name):
    return isinstance(name, str) and re.fullmatch("[a-z][a-z0-9_-]{0,63}", name)


def validate_plan(plan):
    require(set(plan) == PLAN, "incomplete or unexpected plan fields")
    require(valid_id(plan["suiteId"]) and valid_id(plan["runId"]), "invalid suite or run ID")
    require(valid_id(plan["observationRunId"]) and plan["observationRunId"] != plan["runId"],
            "expected distinct collection and observation run IDs")
    require(plan["runnerSha256"] != plan["scorerSha256"], "expected distinct runner artifacts")
    order = plan["order"]
    require(isinstance(order, list) and order and all(valid_id(t) for t in order)
            and len(order) == len(set(order)) and not set(order).intersection(FILES),
            "expected unique private task IDs distinct from the public suite")
    require(isinstance(plan["model"], str) and plan["model"].strip() and "\0" not in plan["model"],
            "missing model identity")
    plan["model"].encode("utf-8")
    for key in ("seconds", "maxOutputTokens"):
        require(type(plan[key]) is int and plan[key] > 0, f"missing {key} budget")
    for key in PINS:
        require(re.fullmatch("[0-9a-f]{64}", plan[key]), f"invalid {key}")
    return order


def inputs(root, order, extension):
    directory(root, (f"{task}.{extension}" for task in order))
    return {task: read(root / f"{task}.{extension}") for task in order}


def text(data):
    require(data.strip() and b"\x00" not in data, "empty or NUL-containing prompt or guide")
    data.decode("utf-8")
    return data


def oracle(salt, files):
    require(len(salt) == 32, "invalid private salt")
    for task, data in files.items():
        spec = decode(data)
        require(spec.keys() == {"task", "cases"} and spec["task"] == task
                and isinstance(spec["cases"], list) and spec["cases"], f"invalid cases for {task}")
        ids = set()
        for case in spec["cases"]:
            require(set(case) == {"id", "args", "stdinHex", "stdoutHex", "stderrHex", "status"},
                    f"invalid case fields for {task}")
            require(valid_id(case["id"]) and case["id"] not in ids, f"invalid or duplicate case in {task}")
            ids.add(case["id"])
            require(type(case["status"]) is int and 0 <= case["status"] <= 255, f"invalid status in {task}")
            require(isinstance(case["args"], list), f"invalid arguments in {task}")
            for arg in case["args"]:
                require(isinstance(arg, str) and "\0" not in arg, f"invalid argument in {task}")
                arg.encode("utf-8")
            for key in ("stdinHex", "stdoutHex", "stderrHex"):
                require(re.fullmatch("(?:[0-9a-f]{2})*", case[key]), f"invalid {key} in {task}")
    # Keep the salt private so small expected values cannot be guessed from published hashes.
    return digest(b"oil.private.cases.v1\0" + salt + encode({k: digest(v) for k, v in files.items()}))


def prompt_info(prompts):
    require(len(set(prompts.values())) == len(prompts), "duplicate prompts")
    return {k: {"bytes": len(text(v)), "sha256": digest(v)} for k, v in prompts.items()}


def versions():
    return {"schema": "oil.private.trial.v1", "tools": "none",
            "prepareSha256": digest(read(HERE / "private.py")),
            "controllerSha256": digest(read(HERE / "run.py")),
            "trialHelperSha256": digest(read(TRIALS / "prepare.py")),
            "collectorSha256": digest(read(HERE / "collect.py"))}


def pack(source, dest):
    directory(source, {"plan.json", "guide.txt", "prompts", "cases"})
    plan = decode(read(source / "plan.json"))
    order = validate_plan(plan)
    guide = text(read(source / "guide.txt"))
    tasks = inputs(source / "prompts", order, "txt")
    prompts = {k: INTRO + guide + TASK_HEADER + text(v) for k, v in tasks.items()}
    cases = inputs(source / "cases", order, "json")
    salt = secrets.token_bytes(32)
    policy = {k: digest(read(HERE / file)) for k, file in POLICIES.items()}
    trial = {**plan, **versions(), **policy, "suiteSha256": oracle(salt, cases),
             "prompts": prompt_info(prompts), "guideBytes": len(guide), "guideSha256": digest(guide)}
    data = encode(trial)
    require(source.resolve() not in dest.resolve().parents, "keep the package outside its source")
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        package = Path(scratch) / "package"
        (package / "draft/prompts").mkdir(parents=True)
        package.chmod(0o700)
        (package / "oracle/cases").mkdir(parents=True)
        (package / "draft/trial.json").write_bytes(data)
        (package / "oracle/salt").write_bytes(salt)
        for task in order:
            (package / "draft/prompts" / f"{task}.txt").write_bytes(prompts[task])
            (package / "oracle/cases" / f"{task}.json").write_bytes(cases[task])
        require(not dest.exists() and not dest.is_symlink(), "destination exists")
        package.rename(dest)
    return {"decision": "packed", "trialSha256": digest(data), "suiteId": plan["suiteId"],
            "runId": plan["runId"], "tasks": len(order)}


def load_draft(folder, trial_hash):
    directory(folder, {"trial.json", "prompts"})
    trial = decode(checked(folder / "trial.json", trial_hash))
    version = versions()
    fields = PLAN | version.keys() | POLICIES.keys() | {"suiteSha256", "guideBytes", "guideSha256", "prompts"}
    require(set(trial) == fields
            and all(trial[k] == v for k, v in version.items()), "private protocol or tool mismatch")
    order = validate_plan({k: trial[k] for k in PLAN})
    for key in ("suiteSha256", "guideSha256", *POLICIES):
        require(re.fullmatch("[0-9a-f]{64}", trial[key]), f"invalid {key}")
    prompts = inputs(folder / "prompts", order, "txt")
    require(prompt_info(prompts) == trial["prompts"]
            and all(type(trial["prompts"][task]["bytes"]) is int for task in order), "changed prompts")
    # The guide or a task can itself contain a Task heading. Use the committed
    # byte length to check the exact shared prefix without splitting on text.
    size = trial["guideBytes"]
    require(type(size) is int and size > 0, "invalid guide length")
    guide = prompts[order[0]][len(INTRO):len(INTRO) + size]
    require(len(guide) == size and digest(text(guide)) == trial["guideSha256"], "guide mismatch")
    prefix = INTRO + guide + TASK_HEADER
    for prompt in prompts.values():
        require(prompt.startswith(prefix), "inconsistent prompt instructions or guide")
        text(prompt[len(prefix):])
    return trial, prompts


def verify(args):
    directory(args.package, {"draft", "oracle"})
    trial, prompts = load_draft(args.package / "draft", args.trial_sha256)
    private = args.package / "oracle"
    directory(private, {"salt", "cases"})
    cases = inputs(private / "cases", trial["order"], "json")
    require(oracle(read(private / "salt"), cases) == trial["suiteSha256"], "private cases changed")
    checked(args.seed, trial["seedSha256"])
    checked(args.scorer, trial["scorerSha256"])
    for key, filename in POLICIES.items():
        checked(HERE / filename, trial[key])
    result = {"decision": "verified", "trialSha256": args.trial_sha256, "suiteId": trial["suiteId"],
              "observationRunId": trial["observationRunId"], **{k: trial[k] for k in POLICIES},
              "runId": trial["runId"], "tasks": len(prompts), "scorerSha256": trial["scorerSha256"]}
    if args.mode in ("audit", "score"):
        from audit import check_collection, review_file
        review = review_file(args, ("commitmentRecordedBeforeCollection", "casesWithheld"))
        for key in ("runId", "runnerSha256", "modelSnapshotSha256"):
            require(review[key] == trial[key], f"review mismatch for {key}")
        require(review["trialSha256"] == args.trial_sha256, "review mismatch for precollection pin")
        result.update(check_collection(args, trial, prompts, review))
        if args.mode == "score" and result["decision"] == "reviewable":
            from observations import score
            observations = checked(args.observations, args.observations_sha256)
            result.update(score(decode(observations), trial, cases, result))
            result["observationsSha256"] = args.observations_sha256
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    freeze = commands.add_parser("pack")
    freeze.add_argument("source", type=Path)
    freeze.add_argument("destination", type=Path)
    for mode in ("verify", "audit", "score"):
        command = commands.add_parser(mode)
        command.add_argument("package", type=Path)
        command.add_argument("--trial-sha256", required=True)
        command.add_argument("--seed", type=Path, required=True)
        command.add_argument("--scorer", type=Path, required=True)
        if mode in ("audit", "score"):
            command.add_argument("collection", type=Path)
            command.add_argument("review", type=Path)
            command.add_argument("--review-sha256", required=True)
        if mode == "score":
            command.add_argument("observations", type=Path)
            command.add_argument("--observations-sha256", required=True)
    args = parser.parse_args()
    try:
        result = pack(args.source, args.destination) if args.mode == "pack" else verify(args)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        result = {"decision": "rejected", "reason": str(exc)}
    scored = result["decision"] == "scored"
    schema = "oil.private.score.v1" if args.mode == "score" else "oil.private.intake.v1"
    print(json.dumps({"schema": schema, "scored": scored, **result}, indent=2))
    if scored:
        return int(result["totals"]["firstBehavior"] != result["totals"]["attempts"])
    return {"rejected": 2, "quarantine": 1}.get(result["decision"], 0)


if __name__ == "__main__":
    sys.exit(main())
