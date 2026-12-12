"""Carry a locked suite through a repair, a rename and subsequent edits."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

BOOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BOOT / "tests"))
from generics.verify import hosts

STOCK, RECEIPT, MAIN = "vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"
CHECKS = ("--must-use", "--strict-borrows")
POLICY = dict(mustUse=True, strictBorrows=True)
EXTRA = b"""
fn test_no_stock() -> bool {
    match order(0, 1) {
        Order.Filled(left) { false }
        Order.Short(missing) { missing == 1 }
    }
}
"""
NEW_TEST = dict(name="test_no_stock", file=STOCK)
IMPACT = ["test_shortfall", "test_remaining"]
FULL = ["test_exact_stock", NEW_TEST["name"], *IMPACT]
RETAINED = dict(ok=True, required=4, discovered=4, missing=[], added=[])


def guest_tools(work, env, target, emulator):
    # The Bash drivers launch the helper and test binaries themselves. Run
    # those under QEMU but keep the application images raw for oagent's cmp.
    for name in ("oagent", "oheal", "opack", "oproject", "orepair", "ofix"):
        shutil.copytree(BOOT / "tools" / name, work / "tools" / name)
    for name in ("lib", "targets", "tools/oindex", "tools/olint"):
        (work / name).symlink_to(BOOT / name)
    cpu = {"linux-arm64": "aarch64", "linux-x64": "x86_64"}[target]
    bindir = work / "bin"
    bindir.mkdir()
    uname = bindir / "uname"
    uname.write_text(f"#!/bin/sh\necho Linux {cpu}\n")
    uname.chmod(0o700)
    seed = work / "seeds" / f"oil-{target}"
    seed.parent.mkdir()
    env.update(PATH=str(bindir) + os.pathsep + env["PATH"],
               GUEST_SEED=str(BOOT / "seeds" / seed.name), EMULATOR=emulator)
    seed.write_text(r"""#!/usr/bin/env bash
set -euo pipefail
if [[ $1 != build ]]; then exec "$EMULATOR" "$GUEST_SEED" "$@"; fi
"$EMULATOR" "$GUEST_SEED" "$@"
while [[ $1 != -o ]]; do shift; done
case $2 in
    *.image|*/image) exit 0 ;;
esac
mv "$2" "$2.elf"
printf '#!/bin/sh\n# %s\nexec "$EMULATOR" "$0.elf" "$@"\n' "$(sha256sum <"$2.elf")" >"$2"
chmod +x "$2"
""")
    seed.chmod(0o700)
    return work / "tools"


def files(app):
    return {str(p.relative_to(app)): p.read_bytes() for p in app.rglob("*") if p.is_file()}


def edit(app, path, old, new):
    source = app / path
    data = source.read_bytes()
    assert data.count(old) == 1, (source, old)
    source.write_bytes(data.replace(old, new))


def verify(work, target, runner):
    env = dict(os.environ, TMPDIR=str(work), GIT_CEILING_DIRECTORIES=str(work))
    tools = guest_tools(work, env, target, *runner) if runner else BOOT / "tools"
    project = tools / "oproject/oproject"
    heal = tools / "oheal/oheal"
    agent = tools / "oagent/oagent"

    def run(*args, cwd=work, code=0):
        p = subprocess.run(args, cwd=cwd, env=env, input=b"", capture_output=True, timeout=60)
        assert p.returncode == code, p
        if not code:
            assert not p.stderr, p
        return p.stdout

    def relock(app):
        (app / "Oil.lock").write_bytes(run(project, "lock", app))

    def call(tool, command, app, *args, stage, code=0, save=None):
        before = files(app)
        raw = run(tool, command, app, *args, code=code)
        assert files(app) == before, (command, app)
        data = json.loads(raw)
        assert data["schema"] == f"oil.{tool.name[1:]}.v1" and data["ok"] is (code == 0), data
        assert data["stage"] == stage, data
        if tool != agent or not code:
            assert data["target"] == target, data
        if tool == heal:
            assert data["checks"] == POLICY, data
            if code:
                assert data["status"] == "rejected" and "fix" not in data, data
        if code and "-o" in args:
            assert "patchSha256" not in data and not os.path.lexists(args[args.index("-o") + 1]), data
        if save:
            save.write_bytes(raw)
        return data

    def test(app, *args, stage="test", **options):
        data = call(project, "test", app, "--locked", *CHECKS, "--timeout", "5", *args,
                    stage=stage, **options)
        assert data["locked"] and data["checks"] == dict(POLICY, verified=stage == "test"), data
        if stage != "test":
            assert "suite" not in data, data
        return data

    def apply(app, patch, result, expected):
        assert result["patchSha256"] == sha256(patch.read_bytes()).hexdigest(), result
        copy = shutil.copytree(app, work / patch.stem)
        run("git", "apply", "--check", patch, cwd=copy)
        run("git", "apply", patch, cwd=copy)
        assert files(copy) == {**expected, "Oil.lock": run(project, "lock", copy)}, patch
        return copy

    # Add a test outside the rename's impact set in the same revision as
    # the bad call. Only the newer full report can protect that addition.
    good = shutil.copytree(BOOT / "examples/project", work / "good")
    prior = work / "prior.json"
    original = test(good, save=prior)
    assert [r["name"] for r in original["suite"]["tests"]] == ["test_exact_stock", *IMPACT]
    broken = shutil.copytree(good, work / "broken")
    expected = files(good)
    expected[STOCK] += EXTRA
    (broken / STOCK).write_bytes(expected[STOCK])
    edit(broken, RECEIPT, b"order(2, 7)", b'order("2", "7")')
    relock(broken)
    guard = (*CHECKS, "--baseline", prior)
    diagnosis = call(heal, "diagnose", broken, *guard, stage="diagnose")
    assert diagnosis["status"] == "repairable", diagnosis
    assert diagnosis["baseline"] == dict(RETAINED, required=3, added=[NEW_TEST]), diagnosis
    token = diagnosis["snapshot"]
    changed = work / "reformatted.json"
    changed.write_bytes(prior.read_bytes() + b"\n")
    call(heal, "repair", broken, *CHECKS, "--baseline", changed, "--snapshot", token,
         "-o", work / "outdated.diff", stage="snapshot", code=2)
    patch = work / "repaired.diff"
    repair = call(heal, "repair", broken, *guard, "--snapshot", token, "-o", patch, stage="publish")
    assert repair["status"] == "repaired" and repair["snapshot"] == token, repair
    assert repair["baseline"] == diagnosis["baseline"] and repair["membership"] == RETAINED, repair
    assert repair["before"]["stage"] == "check" and len(repair["fix"]["patch"]) == 2, repair
    repaired = apply(broken, patch, repair, expected)
    assert test(repaired) == repair["after"], repair
    baseline = work / "repaired.json"
    baseline.write_text(json.dumps(repair["after"]) + "\n")

    view = call(agent, "context", repaired, "receipt", stage="context")
    context = view["context"]
    assert context["files"] == [STOCK, RECEIPT, MAIN] and context["tests"] == IMPACT, context
    root, = [r for r in context["declarations"] if r["distance"] == 0]
    assert root["name"] == "receipt" and root["file"] == 1, root
    blocked = call(agent, "rename", repaired, NEW_TEST["name"], "test_replacement",
                   "--snapshot", view["snapshot"], "-o", work / "identity.diff", stage="rename", code=2)
    assert blocked["detail"]["error"]["code"] == "test_identity", blocked
    focus = [arg for name in context["tests"] for arg in ("--only", name)]
    rename = ("receipt", "issue_receipt", "--snapshot", view["snapshot"])
    diff = work / "renamed.diff"
    change = call(agent, "rename", repaired, *rename, "-o", diff, stage="publish")
    assert change["snapshot"] == view["snapshot"], change
    assert change["before"]["suite"] == repair["after"]["suite"], change
    assert change["after"]["baseline"] == RETAINED, change
    expected = files(repaired)
    for path in (RECEIPT, MAIN):
        expected[path] = expected[path].replace(b"receipt(", b"issue_receipt(")
    renamed = apply(repaired, diff, change, expected)

    partial = work / "focused.json"
    selected = test(renamed, *focus, save=partial)["suite"]
    assert selected["partial"] and selected["passed"] == 2, selected
    full = test(renamed, "--baseline", baseline)
    assert full["baseline"] == RETAINED and full["suite"] == change["after"]["suite"], full
    rows = full["suite"]["tests"]
    assert [r["name"] for r in rows] == FULL and all(r["ok"] for r in rows), rows
    assert selected["tests"] == rows[2:] and not full["suite"].get("partial"), full
    image = work / "counter"
    build = call(project, "build", renamed, "--locked", *CHECKS, "-o", image, stage="build")
    assert build["artifact"]["sha256"] == change["imageSha256"] == sha256(image.read_bytes()).hexdigest()
    assert run(*runner, image) == b"Remaining stock: 12\n"
    test(renamed, "--baseline", partial, stage="baseline", code=2)
    call(heal, "diagnose", broken, *CHECKS, "--baseline", partial, stage="baseline", code=2)

    # An unrelated failing assertion survives the focused run. The old
    # snapshot and then the fresh full-suite guard must both refuse a patch.
    failed = shutil.copytree(repaired, work / "failed")
    edit(failed, STOCK, b"missing == 1", b"missing == 2")
    call(agent, "context", failed, "receipt", stage="pack", code=2)
    relock(failed)
    call(agent, "rename", failed, *rename, "-o", work / "stale.diff", stage="snapshot", code=2)
    fresh = call(agent, "context", failed, "receipt", stage="context")
    refused = call(agent, "rename", failed, "receipt", "issue_receipt", "--snapshot",
                   fresh["snapshot"], "-o", work / "failed.diff", stage="baseline", code=2)
    assert test(failed, *focus)["suite"]["passed"] == 2
    failure = test(failed, "--baseline", baseline, code=1)
    assert failure["suite"] == refused["detail"]["suite"] and failure["baseline"] == RETAINED, failure
    row, = [r for r in failure["suite"]["tests"] if not r["ok"]]
    assert row["name"] == NEW_TEST["name"] and row["diagnostic"]["code"] == "E081", row

    # Keep the count constant. Check identity loss even before a new broken
    # call can be repaired, and require the same refusal from both tools.
    lost = shutil.copytree(renamed, work / "lost")
    edit(lost, STOCK, b"test_no_stock", b"test_replacement")
    relock(lost)
    assert test(lost, *focus)["suite"] == selected
    assert test(lost, "--baseline", prior)["suite"]["passed"] == 4
    missing = test(lost, "--baseline", baseline, stage="baseline", code=1)
    assert missing["baseline"] == dict(RETAINED, ok=False, missing=[NEW_TEST],
                                       added=[dict(name="test_replacement", file=STOCK)]), missing
    edit(lost, RECEIPT, b"order(2, 7)", b'order("2", "7")')
    relock(lost)
    rejected = call(heal, "diagnose", lost, *CHECKS, "--baseline", baseline, stage="baseline", code=2)
    assert rejected["baseline"] == missing["baseline"] and "after" not in rejected, rejected
    print(f"{target} verified repair, rename, 2 focused / 4 full tests, stale edits, E081 and lost test")
    return patch.read_bytes(), diff.read_bytes(), full["suite"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 on Linux x64 or QEMU_X86_64 on Linux ARM64")
    results = []
    for target, runner in runners.items():
        with tempfile.TemporaryDirectory() as tmp:
            results.append(verify(Path(tmp), target, runner))
    if len(results) == 2:
        assert results[0] == results[1], "patches or final suite differ between hosts"
        print("Both Linux hosts produced identical patches and final test rows")


if __name__ == "__main__":
    main()
