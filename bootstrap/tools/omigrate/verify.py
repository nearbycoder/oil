"""Drive the public CLI on disposable projects. No migration module imports."""
from copy import deepcopy
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
CLI = HERE / "omigrate"
PROJECT = BOOT / "tools/oproject/oproject"
SPEC = json.loads((HERE / "speed-limit.json").read_bytes())
FLAGS = ["--must-use", "--strict-borrows"]
HOST = {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64",
        ("Darwin", "arm64"): "macos-arm64"}[platform.system(), platform.machine()]
SEED = BOOT / "seeds" / ("oil-" + HOST)
TARGETS = {HOST: []}
if HOST.startswith("linux"):
    other, env = (("linux-arm64", "QEMU_AARCH64") if HOST == "linux-x64"
                  else ("linux-x64", "QEMU_X86_64"))
    if os.environ.get(env):
        TARGETS[other] = [os.environ[env]]


def digest(data):
    return sha256(data).hexdigest()


def tree(project):
    return {str(p.relative_to(project)): (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
            for p in project.rglob("*")}


def check(*args, cwd=None):
    result = subprocess.run(args, cwd=cwd, capture_output=True, timeout=60)
    assert not result.returncode, (args, result.stdout[:1200], result.stderr)
    return result.stdout


def relock(project):
    (project / "Oil.lock").write_bytes(check(PROJECT, "lock", project))


def cli(mode, project, request=None, error=None, *, checked=False):
    original = tree(project)
    data = request if isinstance(request, bytes) else json.dumps(request).encode()
    flags = ["--checked"] if checked else []
    result = subprocess.run([CLI, mode, project, *flags], input=data, capture_output=True, timeout=60)
    assert result.returncode == (2 if error else 0), (mode, error, result.stdout[:800], result.stderr)
    assert not result.stderr and result.stdout.count(b"\n") == 1
    reply = json.loads(result.stdout)
    schema = "oil.migrate.plan.v1" if mode == "plan" else "oil.migrate.report.v1"
    assert reply["schema"] == schema and reply["ok"] is (not error)
    if error or mode in ("plan", "validate"):
        assert original == tree(project)
    if error:
        assert reply["error"]["code"] == error, (error, reply)
    return reply


def reject_edits(work, project, plan):
    def reject(code, **kw):
        cli("plan", project, dict(SPEC, **kw), code)

    cli("plan", project, b'{"schema":"x","schema":"y"}', "invalid_json")
    for key in ("effectChanges", "updates", "missing", "allowApiChange"):
        cli("plan", project, {k: v for k, v in SPEC.items() if k != key}, "invalid_request")
    reject("api", allowApiChange=False)
    reject("policy", missing="some(0)")
    reject("policy", updates="clear")
    reject("field", field="speed")
    reject("check", type="option<bool>")
    velocity, setter = SPEC["changes"]
    reject("tests", changes=[dict(velocity, new="0"), setter])
    reject("ambiguous_caller", changes=[dict(setter, old="Route")])
    reject("old_text", changes=[dict(velocity, old="r.missing")])
    reject("test_edit", changes=[dict(file="src/main.oil", name="test_missing", old="== 12", new="== 0")])
    reject("overlap", changes=[velocity, velocity])
    reject("ambiguous_none", changes=[dict(file="src/main.oil", name="selected", old="Route(id: 8",
                                          new="let none: option<u64> = some(3); Route(id: 8")])
    effect = dict(file="src/main.oil", name="main", old="stdout", new="stdout, stderr")
    reject("effects", changes=[effect])
    delta = dict(file=2, name="main", before=["stdout"], after=["stdout", "stderr"])
    allowed = cli("plan", project, dict(SPEC, changes=[effect], effectChanges=[delta]))
    assert allowed["transaction"]["inverse"]["intent"]["effectChanges"] == [
        dict(delta, before=delta["after"], after=delta["before"])]
    copy = shutil.copytree(project, work / "effects")
    cli("apply", copy, allowed)
    cli("rollback", copy, allowed)
    assert tree(copy) == tree(project)

    tamper = deepcopy(plan)
    tamper["transaction"]["edits"][0]["new"] = ", other: bool"
    cli("apply", project, tamper, "plan_changed")
    cli("apply", project, dict(plan, diff=""), "plan_changed")

    # A real live project can lose a test or exchange names between files
    # without breaking a single assertion. The reviewed plan must expire.
    copy = shutil.copytree(project, work / "stale")
    main, editor = copy / "src/main.oil", copy / "src/editor.oil"
    main.write_bytes(main.read_bytes().replace(b"test_missing", b"hidden"))
    cli("apply", copy, plan, "lock")
    relock(copy)
    cli("apply", copy, plan, "stale_snapshot")
    main.write_bytes(main.read_bytes().replace(b"hidden", b"test_closed"))
    editor.write_bytes(editor.read_bytes().replace(b"test_closed", b"test_missing"))
    relock(copy)
    actual = json.loads(check(PROJECT, "test", copy, *FLAGS, "--timeout", "5"))
    assert actual["suite"]["passed"] == 4
    cli("apply", copy, plan, "stale_snapshot")

    for n, (fn, code) in enumerate([
            ("fn indirect(Route: fn(u64) -> u64) -> u64 { Route(5) }", "ambiguous_caller"),
            ("fn indirect(none: option<u64>) -> Route { Route(5, 2) }", "ambiguous_none")]):
        copy = shutil.copytree(project, work / f"ambiguous{n}")
        with (copy / "src/main.oil").open("ab") as stream:
            stream.write((fn + "\n").encode())
        relock(copy)
        cli("plan", copy, SPEC, code)


def checked_plans(work, project, regular):
    copy = shutil.copytree(project, work / "checked")
    initial = tree(copy)
    flags = ["--checked"]
    cli("apply", copy, regular, "plan_changed", checked=True)
    plan = cli("plan", copy, SPEC, checked=True)
    tx = plan["transaction"]
    assert plan["checks"]["flags"] == tx["flags"] == tx["inverse"]["flags"] == flags
    assert tx["images"] == regular["transaction"]["images"]
    assert cli("validate", copy, plan, checked=True)["flags"] == flags
    # Applying and undoing a checked plan implicitly retain its flags.
    assert cli("apply", copy, plan)["flags"] == flags
    assert cli("rollback", copy, plan)["flags"] == flags
    assert tree(copy) == initial

    with (copy / "src/main.oil").open("a") as stream:
        stream.write("\nfn change(p:u64)->u64 needs{native}{borrow v=packed_slice(14,1);packed_set(p,0)}\n")
    relock(copy)
    cli("plan", copy, SPEC)
    bad = cli("plan", copy, SPEC, "tests", checked=True)
    assert "cannot prove write disjoint from borrowed slice" in bad["error"]["message"]


def generic(work):
    project = work / "generic"
    project.mkdir()
    (project / "Oil.pack").write_text("root p\npackage p\nsource main.oil\n")
    src = project / "main.oil"
    source = """record Parcel<T>(id: u64, value: T, // π )
);
record Other(id: u64);
fn new(id: u64) -> Parcel<bytes> {
    let p: Parcel<bytes> = Parcel(id, "Parcel(1)",);
    Parcel(id: 7, ..p)
}
fn test_value() -> bool {
    let b = Parcel(value: true, id: Other(7).id);
    new(1).id == b.id
}
fn main() -> unit needs { stdout } { print(new(1).value) }"""
    src.write_bytes(source.replace("\n", "\r\n").encode())
    relock(project)
    original = tree(project)
    spec = dict(SPEC, record="p::Parcel", field="ready", type="option<bool>", changes=[],
                reason="Preserve parcels with unknown status")
    plan = cli("plan", project, spec)
    cli("apply", project, plan)
    candidate = src.read_bytes()
    assert b'Parcel(id, "Parcel(1)", none,)' in candidate and b"Other(7).id, ready: none" in candidate
    assert b"value: T, ready: option<bool>, //" in candidate and b"Parcel(id: 7, ..p)" in candidate
    assert candidate.count(b"\r\n") == source.count("\n")
    cli("rollback", project, plan)
    assert tree(project) == original


# Use a test-only process wrapper. The shipped executable has no crash switch.
INTERRUPT = """
import os, runpy, signal, sys
fault, count, cli = sys.argv[1:4]
sys.argv = sys.argv[3:]
sys.path.insert(0, os.path.dirname(cli))
replace = os.replace
def interrupt(src, dst):
    global count
    replace(src, dst)
    if os.path.basename(src) == "prepare" and int(count) == 0:
        os.kill(os.getpid(), signal.SIGKILL)
    if os.path.basename(src) == "stage":
        count = int(count) - 1
        if count == 0:
            if fault == "fail":
                raise OSError("simulated write error")
            os.kill(os.getpid(), signal.SIGKILL)
os.replace = interrupt
runpy.run_path(cli,run_name="__main__")
"""


def interrupt(project, mode, plan, count, fault="kill"):
    cmd = [sys.executable, "-IB", "-c", INTERRUPT, fault, str(count), CLI, mode, project]
    result = subprocess.run(cmd, input=json.dumps(plan).encode(), capture_output=True, timeout=60)
    if fault == "kill":
        assert result.returncode == -signal.SIGKILL and (project / ".omigrate/pending").is_file(), result
    else:
        assert result.returncode == 2 and json.loads(result.stdout)["error"]["code"] == "driver"


def interruptions(project, plan):
    before = tree(project)
    fd = os.open(project, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        cli("apply", project, plan, "busy")
        cli("recover", project, error="busy")
    finally:
        os.close(fd)
    interrupt(project, "apply", plan, 2, "fail")
    assert tree(project) == before
    recovered = []
    for count in range(5):
        interrupt(project, "apply", plan, count)
        assert tree(project) != before
        cli("apply", project, plan, "recovery_required")
        if count == 1:
            pending = project / ".omigrate/pending"
            payload = pending.read_bytes()
            pending.write_bytes(payload[:-1])
            cli("recover", project, error="journal")
            pending.write_bytes(payload)
        if count == 2:
            model = project / "vendor/routes/model.oil"
            saved = model.read_bytes()
            model.write_bytes(saved + b"// intervening writer\n")
            cli("recover", project, error="conflict")
            model.write_bytes(saved)
        if count == 3:
            interrupt(project, "recover", None, 1)
        receipt = cli("recover", project)
        assert tree(project) == before and cli("recover", project)["restored"] == []
        recovered.append(dict(interruptedAfter=count, recoveryInterrupted=count == 3,
                              restored=receipt["restored"]))
    return recovered


def oracle():
    # Independent model: the schedule stays at 12. Only the cap can change.
    lines = []

    def observe(route, limit):
        lines.extend([route, 12, "absent" if limit is None else limit,
                      12 if limit is None else min(12, limit)])

    limit = None
    observe(5, limit)
    for route, value in [(5, None), (5, 0), (8, None), (8, 17), (8, 7), (8, 2**64 - 1), (8, 16)]:
        if value is not None and value > 16:
            lines.extend(["InvalidSpeed", value])
        else:
            lines.append("ok")
            if value is not None:
                limit = value
        observe(route, limit)
    observe(5, None)
    return "".join(str(n) + "\n" for n in lines).encode()


def wrong_behavior(work):
    # A speed of 16 should cap travel, never accelerate a 12-speed route.
    # The original project has no assertion for that case.
    bad = shutil.copytree(HERE / "route", work / "bad")
    spec = deepcopy(SPEC)
    velocity = spec["changes"][0]
    velocity["new"] = velocity["new"].replace("if limit < r.speed { limit } else { r.speed }", "limit")
    cli("apply", bad, cli("plan", bad, spec))
    image = work / "bad-observer"
    files = [bad / "vendor/routes/model.oil", bad / "src/editor.oil", HERE / "observe.oil"]
    check(SEED, "check", "--json", "--all", *FLAGS, *files)
    check(SEED, "build", *FLAGS, *files, "-o", image)
    observed = check(image)
    assert observed != oracle()
    assert observed == oracle().replace(b"8\n12\n16\n12\n", b"8\n12\n16\n16\n")


def artifacts(work, before, after, plan):
    tx = plan["transaction"]
    result = {}
    paths = [f["path"] for f in tx["before"]["files"]]
    files = [after / paths[0], after / paths[1], HERE / "observe.oil"]
    check(SEED, "check", "--json", "--all", *FLAGS, *files)
    for target, runner in TARGETS.items():
        evidence = dict(execution="emulated" if runner else "native")
        for label, project, expected in [("before", before, b"12\n16\n"), ("after", after, b"12\n12\n")]:
            image = work / (label + target)
            report = json.loads(check(PROJECT, "build", project, *FLAGS, "-o", image, "--target", target))
            actual = check(*runner, image)
            sha = digest(image.read_bytes())
            assert actual == expected and sha == report["artifact"]["sha256"]
            if target == HOST:
                assert sha == tx["images"][label]
            evidence[label] = dict(sha256=sha, stdout=actual.decode())
        sites = work / ("sites" + target)
        check(HERE / "build.sh", sites, target)
        observed = json.loads(check(*runner, sites, "Route", *paths, cwd=before))
        assert observed["calls"] == plan["sites"] and observed["sessionSnapshot"] == tx["before"]["sessionSnapshot"]
        evidence["sitesSha256"] = digest(sites.read_bytes())
        image = work / ("observe" + target)
        suffix = ["--target", target] if target != HOST else []
        check(SEED, "build", *FLAGS, *files, "-o", image, *suffix)
        actual = check(*runner, image)
        assert actual == oracle(), (target, actual)
        evidence["observer"] = dict(sha256=digest(image.read_bytes()), stdout=actual.decode())
        result[target] = evidence
    return result


def verify(work):
    project = shutil.copytree(HERE / "route", work / "route project")
    (project / "src/main.oil").chmod(0o640)
    original = tree(project)
    plan = cli("plan", project, SPEC)
    tx = plan["transaction"]
    assert (plan["invalidation"] is not None) == (BOOT / "tools/oinvalidate/oinvalidate").is_file()
    assert plan["checks"]["compilerSha256"] == digest(SEED.read_bytes())
    assert plan["checks"]["flags"] == FLAGS and plan["checks"]["target"] == HOST
    assert tx["before"]["tests"] == tx["after"]["tests"] == plan["impact"]["tests"]
    assert len(tx["before"]["tests"]) == 4 and len(tx["edits"]) == 6
    assert [site["form"] for site in plan["sites"]] == [
        "positional", "update", "update", "labeled", "update", "positional"]
    assert len({site["owner"] for site in plan["sites"]}) == 5
    assert "+++ b/Oil.lock" in plan["diff"] and "speed_limit: some(value)" in plan["diff"]
    assert [d["id"] for d in plan["impact"]["declarations"] if d["name"] == "selected"] == [7, 10]
    validation = cli("validate", project, plan)
    reject_edits(work, project, plan)
    checked_plans(work, project, plan)
    generic(work)
    wrong_behavior(work)
    recovered = interruptions(project, plan)
    applied = cli("apply", project, plan)
    canonical = json.dumps(plan, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode()
    assert applied["planSha256"] == validation["planSha256"] == digest(canonical)
    assert (project / "Oil.lock").read_bytes() == check(PROJECT, "lock", project)
    assert (project / "src/main.oil").stat().st_mode & 0o777 == 0o640
    cli("apply", project, plan, "stale_snapshot")
    outputs = artifacts(work, HERE / "route", project, plan)
    migrated = tree(project)
    interrupt(project, "rollback", plan, 2)
    rollback_recovery = cli("recover", project)
    assert tree(project) == migrated
    rolled = cli("rollback", project, plan)
    assert rolled["after"] == applied["before"] and rolled["before"] == applied["after"]
    assert tree(project) == original
    cli("rollback", project, plan, "stale_snapshot")
    report = dict(schema="oil.migrate.verification.v1", ok=True, checks=plan["checks"],
                  field=plan["policy"], lockSha256={k: tx[k]["lockSha256"] for k in ("before", "after")},
                  invalidation=plan["invalidation"] is not None, sites=plan["sites"],
                  validation=validation, apply=applied, rollback=rolled, targets=outputs,
                  interruptedApply=recovered, interruptedRollback=rollback_recovery,
                  exactRestoration=True, incorrectCapDetected=True)
    if len(sys.argv) == 2:
        dest = Path(sys.argv[1])
        dest.mkdir()
        (dest / "plan.json").write_bytes(canonical + b"\n")
        (dest / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("Verified field planning, conflicts, recovery, inverse replay and route behavior on",
          ", ".join(t + " (" + row["execution"] + ")" for t, row in outputs.items()))


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit("usage: verify.sh [NEW_EVIDENCE_DIRECTORY]")
    with tempfile.TemporaryDirectory() as tmp:
        # SIGKILL also interrupts cleanup of the driver's private build paths.
        scratch = Path(tmp) / "scratch"
        scratch.mkdir()
        os.environ["TMPDIR"] = str(scratch)
        verify(Path(tmp))
