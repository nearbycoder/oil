#!/usr/bin/env python3
"""Repair the locked mixer example. Pass a new directory to keep the reports."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PROJECT = HERE / "project"
HEAL = ROOT / "tools/oheal/oheal"
OPROJECT = ROOT / "tools/oproject/oproject"
TARGET = {"Linux x86_64": "linux-x64", "Linux aarch64": "linux-arm64"}
STRICT = ("--must-use", "--strict-borrows")
VOLUME, MAIN = "vendor/volume.oil", "src/main.oil"
CALL = b'volume_byte("42", "true")'


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def run(*args, cwd=None, status=0, save=None):
    p = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    if save:
        save.write_bytes(p.stdout)
    if p.returncode != status:
        raise SystemExit(f"{args} exited {p.returncode}, expected {status}\n"
                         + (p.stdout + p.stderr).decode(errors="replace"))
    return p.stdout


def report(path, schema, *args, status=0, cwd=None):
    raw = run(*args, status=status, cwd=cwd, save=path)
    data = json.loads(raw)
    require(data["schema"] == schema and data["ok"] is (status == 0), f"invalid report: {path}")
    return data


def files(app):
    return {str(p.relative_to(app)): p.read_bytes() for p in app.rglob("*") if p.is_file()}


def diagnose(work, app, name):
    data = report(work / name, "oil.heal.v1", HEAL, "diagnose", app)
    require(data["status"] == "repairable", data)
    issue, = data["diagnosis"]["remaining"]["diagnostics"]
    require(issue["code"] == "call.type" and issue["file"] == MAIN
            and issue["declaration"]["file"] == VOLUME, issue)
    return data


def repair(work, app, name, token, status=0):
    before = files(app)
    patch = work / (name + ".diff")
    data = report(work / (name + ".json"), "oil.heal.v1", HEAL, "repair", app,
                  "--snapshot", token, "--max-edits", "2", "--timeout", "5",
                  "-o", patch, status=status)
    require(files(app) == before, "repair changed its input")
    if status:
        require(data["status"] == "rejected" and not os.path.lexists(patch)
                and "patchSha256" not in data and "fix" not in data, data)
    return data


def rejected_repairs(work, token):
    # A different request still has a valid lock. The old diagnosis is stale.
    changed = shutil.copytree(PROJECT, work / "changed")
    source = changed / MAIN
    source.write_bytes(source.read_bytes().replace(CALL, b'volume_byte("43", "true")'))
    (changed / "Oil.lock").write_bytes(run(OPROJECT, "lock", changed))
    drift = repair(work, changed, "drift", token, status=2)
    require(drift["stage"] == "snapshot" and drift["snapshot"] != token, drift)

    # A fresh diagnosis permits repair, but 43 with mute set gives 171.
    fresh = diagnose(work, changed, "changed.json")
    require(fresh["snapshot"] == drift["snapshot"], "changed project drifted again")
    failure = repair(work, changed, "rollback", fresh["snapshot"], status=2)
    require(failure["stage"] == "test" and failure["after"]["locked"] and not failure["after"]["ok"], failure)
    suite = failure["after"]["suite"]
    failed, = [row for row in suite["tests"] if not row["ok"]]
    require(suite["passed"] == 2 and suite["failed"] == 1 and failed["name"] == "test_startup"
            and failed["diagnostic"]["code"] == "E081", suite)
    return drift["stage"], failed["diagnostic"]["code"]


def replay(source, edits):
    # Report positions are byte offsets in the original file, highest first.
    expected = source.replace(CALL, b"volume_byte(42, true)")
    limit = len(source)
    require(len(edits) == 2, edits)
    for edit in edits:
        start, end = edit["byte"], edit["endByte"]
        require(edit["file"] == MAIN and 0 <= start < end <= limit
                and source[start:end] == edit["expected"].encode(), edit)
        source = source[:start] + edit["replacement"].encode() + source[end:]
        limit = start
    require(source == expected, "only the two startup literals may change")
    return source


def review(work, diagnosis, original):
    data = repair(work, PROJECT, "repair", diagnosis["snapshot"])
    patch = work / "repair.diff"
    require(data["stage"] == "publish" and data["status"] == "repaired" and data["fix"]["ok"]
            and data["snapshot"] == diagnosis["snapshot"] and data["diagnosis"] == diagnosis["diagnosis"]
            and data["before"]["stage"] == "check" and data["after"]["locked"], data)
    require(sha256(patch.read_bytes()).hexdigest() == data["patchSha256"], "patch digest mismatch")
    require(data["membership"] == dict(ok=True, required=3, discovered=3, missing=[], added=[]), data)

    # The journal, the reviewed change and the actual diff must all agree.
    expected = original.copy()
    expected[MAIN] = replay(original[MAIN], data["fix"]["patch"])
    candidate = shutil.copytree(PROJECT, work / "candidate")
    run("git", "apply", "--check", patch, cwd=candidate)
    run("git", "apply", patch, cwd=candidate)
    expected["Oil.lock"] = run(OPROJECT, "lock", candidate)
    require(files(candidate) == expected, "unexpected source, manifest or lock change")
    return candidate, data, expected


def cycle(work):
    # Keep git apply local to the copy even if work is in a checkout.
    os.environ["GIT_CEILING_DIRECTORIES"] = str(work)
    target = TARGET.get(run("uname", "-sm").decode().strip())
    require(target, "Linux x64 or ARM64 required")
    seed = ROOT / "seeds" / ("oil-" + target)
    original = files(PROJECT)
    require(original[MAIN].count(CALL) == 1, "expected one broken startup call")
    diagnosis = diagnose(work, PROJECT, "diagnosis.json")
    drift, rollback = rejected_repairs(work, diagnosis["snapshot"])
    candidate, repair_data, expected = review(work, diagnosis, original)

    # Check both locked modules in dependency order. Use the same flags and
    # inputs for the final build.
    check = report(work / "strict.json", "oil.check.v1", seed, "check", *STRICT,
                   "--json", VOLUME, MAIN, cwd=candidate)
    require(not check["diagnostics"], check)
    vis = work / "ovis"
    run(ROOT / "tools/ovis/build.sh", vis, target)
    policy = report(work / "visibility.json", "oil.vis.v1", vis, "check",
                    "--public-needs", "pure", candidate)
    require(policy["publicNeeds"] == "pure" and policy["violations"] == 0
            and [(m["path"], m["exports"]) for m in policy["modules"]] ==
            [(VOLUME, ["volume_byte"]), (MAIN, [])], policy)

    # The original cannot compile. Use the full passing report from oheal
    # as the baseline for a second, independent run on the applied patch.
    baseline = work / "baseline.json"
    baseline.write_text(json.dumps(repair_data["after"]) + "\n")
    tests = report(work / "tests.json", "oil.project.v1", OPROJECT, "test", candidate,
                   "--locked", "--timeout", "5", "--baseline", baseline)
    require(tests["locked"] and tests["baseline"] == repair_data["membership"]
            and tests["suite"] == repair_data["after"]["suite"]
            and tests["suite"]["passed"] == 3 and tests["suite"]["failed"] == 0, tests)
    image = work / "mixer"
    run(seed, "build", *STRICT, VOLUME, MAIN, "-o", image, cwd=candidate)
    output = run(image)
    require(output == b'{"volumeByte":170}\n', output)
    require(files(PROJECT) == original and files(candidate) == expected, "project changed during review")
    candidate.rename(work / "accepted")
    result = {
        "status": "accepted", "drift": drift, "rollback": rollback,
        "edits": [edit["rule"] for edit in repair_data["fix"]["patch"]],
        "strict": STRICT, "publicNeeds": policy["publicNeeds"],
        "passed": tests["suite"]["passed"], "output": json.loads(output),
    }
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, help="new directory for keeping the run")
    destination = parser.parse_args().directory
    if destination:
        require(not os.path.lexists(destination), "choose a new output directory")
        require(PROJECT not in destination.resolve().parents, "keep output outside the fixture")
        destination.mkdir(mode=0o700)
        cycle(destination.resolve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            cycle(Path(tmp).resolve())
