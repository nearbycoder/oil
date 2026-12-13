"""Rehearse a second multi-file Oil migration using only public commands."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
SEED = BOOT / "seeds/oil-linux-x64"
PROJECT = BOOT / "tools/oproject/oproject"
TX = BOOT / "tools/otransaction/otransaction"
MIGRATE = BOOT / "tools/omigrate/omigrate"
LOGGER = HERE / "logger"
POLICY = json.loads((HERE / "latest.json").read_bytes())
HOST = "linux-x64"
FLAGS = ["--must-use", "--strict-borrows"]
SOURCES = ["vendor/humidity/monitor.oil", "src/ingest.oil", "src/main.oil"]
TESTS = ["test_full_scale", "test_out_of_range", "test_high_reading", "test_peak_survives_gap"]
SAMPLES = ["-", "0", "69", "70", "71", "42", "100", "101", "0", "999", "-", "101", "7"]


def run(*cmd, request=None, status=0):
    data = json.dumps(request).encode() if request is not None else b""
    p = subprocess.run(cmd, input=data, capture_output=True, timeout=90)
    assert p.returncode == status and not p.stderr, (cmd, p.returncode, p.stdout[:1000], p.stderr)
    return p.stdout


def digest(data):
    return sha256(data).hexdigest()


def compiler(pages, revision):
    data = SEED.read_bytes()
    sha = digest(data)
    assert f"{sha}  seeds/{SEED.name}" in (BOOT / "SHA256SUMS").read_text().splitlines()
    if not pages:
        return sha, None
    raw = (pages / "install.json").read_bytes()
    manifest = json.loads(raw)
    version = re.search(r'^version = "([^"]+)"$', (BOOT.parent / "Cargo.toml").read_text(), re.M)
    assert version and manifest["schema"] == "oil.install.v1" and manifest["version"] == version[1]
    assert manifest["revision"] == revision == (pages / "version.txt").read_text().strip()
    item, = [a for a in manifest["artifacts"] if a["target"] == HOST]
    assert (item["filename"], item["bytes"], item["sha256"]) == (SEED.name, len(data), sha)
    assert data == (pages / SEED.name).read_bytes()
    return sha, digest(raw)


def tree(project):
    return {str(p.relative_to(project)): (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
            for p in project.rglob("*")}


def migrate(command, project, request, refusal=None):
    before = tree(project)
    reply = json.loads(run(MIGRATE, command, project, request=request, status=2 if refusal else 0))
    assert reply["ok"] is (refusal is None), reply
    if refusal or command in ("plan", "validate"):
        assert tree(project) == before, command
    if refusal:
        assert reply["error"]["code"] == refusal, reply
        return refusal
    return reply


def oracle(migrated):
    # Each token records an observation, a gap, or a rejected sample.
    peak, latest = 80, None
    lines = []
    for token in [None] + SAMPLES:
        prefix = ""
        if token == "-":
            latest = None
        elif token is not None:
            n = int(token)
            if n > 100:
                prefix = f"invalid={n} "
            else:
                peak, latest = max(peak, n), n
        reading = latest if migrated else peak
        state = "offline" if reading is None else "normal" if reading < 70 else "alarm"
        field = f" latest={latest if latest is not None else '-'}" if migrated else ""
        lines.append(f"{prefix}peak={peak}{field} {state}\n")
    return "".join(lines).encode()


def suite(project, baseline):
    extra = ["--baseline", baseline] if baseline.exists() else []
    report = run(PROJECT, "test", project, *FLAGS, "--timeout", "5", *extra)
    result = json.loads(report)
    assert result["ok"] and result["locked"] and result["target"] == HOST
    assert result["checks"] == dict(mustUse=True, strictBorrows=True, verified=True)
    tests = result["suite"]["tests"]
    assert [t["name"] for t in tests if t["ok"]] == TESTS and len(tests) == len(TESTS)
    if not extra:
        baseline.write_bytes(report)
    return [dict(file=t["file"], name=t["name"]) for t in tests]


def execute(project, image, target, runner, host_hash):
    report = json.loads(run(PROJECT, "build", project, *FLAGS, "-o", image, "--target", target))
    assert report["ok"] and report["locked"] and report["target"] == target
    sha = digest(image.read_bytes())
    assert sha == report["artifact"]["sha256"]
    if target == HOST:
        assert sha == host_hash
    output = run(*runner, image, *SAMPLES)
    assert run(*runner, image, "bad", status=2) == output.splitlines(keepends=True)[0]
    return dict(sha256=sha, stdout=output.decode(), execution="emulated" if runner else "native")


def verify_state(work, label, project, baseline, tx, phase, targets):
    state = tx[phase]
    assert json.loads(run(TX, "describe", project))["before"] == state
    assert suite(project, baseline) == state["tests"]
    lock = (project / "Oil.lock").read_bytes()
    assert lock == tx["lock"][phase].encode() == run(PROJECT, "lock", project)
    assert digest(lock) == state["lockSha256"]
    result = {}
    for target, runner in targets.items():
        row = execute(project, work / f"{label}-{target}", target, runner, tx["images"][phase])
        assert row["stdout"].encode() == oracle(phase == "after"), (label, target, row)
        result[target] = row
    return result


def controls(work, plan, baseline):
    project = shutil.copytree(LOGGER, work / "control")
    source = project / SOURCES[1]
    original = source.read_bytes()
    source.write_bytes(original + b"// another editor\n")
    lock = migrate("apply", project, plan, "lock")
    source.write_bytes(original)

    invalid = deepcopy(POLICY)
    invalid["changes"].append(dict(file=SOURCES[1], name="ingest", old="n > 100", new="n >= 100"))
    rejected = migrate("plan", project, invalid, "tests")

    # The four inherited tests miss an alarm that starts one point too late.
    wrong = deepcopy(POLICY)
    edit = wrong["changes"][0]
    edit["new"] = edit["new"].replace("n >= m.limit", "n > m.limit")
    proposal = migrate("plan", project, wrong)
    receipt = migrate("apply", project, proposal)
    assert suite(project, baseline) == receipt["tests"]
    case = execute(project, work / "wrong", HOST, [], receipt["images"]["after"])
    observed, expected = case["stdout"].encode(), oracle(True)
    assert observed != expected
    assert observed == expected.replace(b"latest=70 alarm", b"latest=70 normal")
    return dict(staleLock=lock, invalidCeiling=rejected, incorrectThreshold=case)


def verify(work, pages):
    revision = run("git", "rev-parse", "HEAD").decode().strip()
    sha, manifest = compiler(pages, revision)
    targets = {HOST: []}
    if os.environ.get("QEMU_AARCH64"):
        targets["linux-arm64"] = [os.environ["QEMU_AARCH64"]]
    baseline = work / "baseline.json"
    first = shutil.copytree(LOGGER, work / "first")
    original = tree(first)
    tests = suite(first, baseline)
    plan = migrate("plan", first, POLICY)
    tx = plan["transaction"]
    checks = plan["checks"]
    assert checks["compilerSha256"] == sha and checks["target"] == HOST and checks["flags"] == FLAGS
    assert tests == plan["impact"]["tests"] == tx["before"]["tests"] == tx["after"]["tests"]
    assert plan["impact"]["snapshot"] == tx["before"]["snapshot"]
    assert [s["form"] for s in plan["sites"]] == ["update"] + ["positional"] * 3 + ["labeled"]
    assert [f["path"] for f in tx["before"]["files"]] == SOURCES
    before = verify_state(work, "before", first, baseline, tx, "before", targets)
    validation = migrate("validate", first, plan)
    canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    assert validation["planSha256"] == digest(canonical)
    assert validation["changed"] == SOURCES + ["Oil.lock"]
    refusals = controls(work, plan, baseline)

    applied = migrate("apply", first, plan)
    assert applied == dict(validation, command="apply")
    assert applied["images"] == tx["images"] and applied["tests"] == tests
    migrated = tree(first)
    after = verify_state(work, "after", first, baseline, tx, "after", targets)
    refusals["reapply"] = migrate("apply", first, plan, "stale_snapshot")
    rollback = migrate("rollback", first, plan)
    assert rollback == dict(applied, command="rollback", before=applied["after"], after=applied["before"],
                            images=dict(before=tx["images"]["after"], after=tx["images"]["before"]))
    assert tree(first) == original
    assert verify_state(work, "restored", first, baseline, tx, "before", targets) == before

    second = shutil.copytree(LOGGER, work / "second")
    assert tree(second) == original
    assert migrate("apply", second, plan) == applied
    assert tree(second) == migrated
    assert verify_state(work, "second", second, baseline, tx, "after", targets) == after
    assert migrate("rollback", second, plan) == rollback and tree(second) == original
    return dict(schema="oil.release-edit.v1", ok=True, revision=revision, installManifestSha256=manifest,
                samples=SAMPLES, malformed=dict(args=["bad"], exit=2), plan=plan, validation=validation,
                apply=applied, rollback=rollback, controls=refusals, before=before, after=after,
                exactRestoration=True, matchingApplications=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=Path, help="compare the compiler to a local Oil 0.3 Pages stage")
    parser.add_argument("--record", type=Path, metavar="NEW.json", help="save the complete plan and evidence")
    args = parser.parse_args()
    if not __debug__ or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("use Linux x64 and Python without -O")
    if args.record and args.record.exists():
        parser.error(f"report already exists at {args.record}")
    with tempfile.TemporaryDirectory(prefix="oil-release-edit-") as tmp:
        report = verify(Path(tmp), args.pages)
    if args.record:
        with args.record.open("x") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
    print(json.dumps(dict(schema=report["schema"], ok=True, revision=report["revision"],
                          checks=report["plan"]["checks"], targets=list(report["after"]),
                          planSha256=report["apply"]["planSha256"], matchingApplications=2,
                          exactRestoration=True)))
