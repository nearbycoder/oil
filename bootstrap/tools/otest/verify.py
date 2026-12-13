"""Run real native tests on disposable locked projects and compare to clean suites."""

from hashlib import sha256
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


BOOT = Path(__file__).resolve().parents[2]
CLI = BOOT / "tools/otest/otest"
RUNNER = BOOT / "tools/oproject/oproject"
sys.path.insert(0, str(BOOT / "tools/oinvalidate"))
import invalidate as inv


def run(root, state, *options, status=0, cli=CLI, stderr=False):
    p = subprocess.run([cli, root, "--state-dir", state, *options], capture_output=True, timeout=30)
    assert p.returncode == status and (stderr or not p.stderr), (p.returncode, p.stdout, p.stderr)
    result = json.loads(p.stdout)
    assert result["schema"] == "oil.otest.v1" and result["ok"] == (status == 0), result
    if status == 0:
        assert result["check"]["ok"] and result["compiler"]["target"] == inv.host()
        selected = set(result["selected"])
        assert selected.isdisjoint(result["reused"])
        assert selected | set(result["reused"]) == set(result["tests"])
        assert bool(selected) == bool(result["execution"])
    return result


def compare(root, report, names, status=0):
    # Independent full execution checks every omission, including failures.
    p = subprocess.run([RUNNER, "test", root, "--timeout", "5", *report["compiler"]["flags"]],
                       capture_output=True, timeout=30)
    assert p.returncode == status and not p.stderr, p
    suite = json.loads(p.stdout)["suite"]
    assert [test.split("::")[-1] for test in report["selected"]] == names, report
    assert [test.split("::")[1:] for test in report["tests"]] == [
        [t["file"], t["name"]] for t in suite["tests"]]
    assert all(t["ok"] for t in suite["tests"] if t["name"] not in names)
    if names:
        actual = report["execution"]["suite"]
        assert actual["tests"] == [t for t in suite["tests"] if t["name"] in names]
        assert actual.get("partial", False) == bool(report["reused"])
    else:
        assert report["execution"] is None


def lock(root):
    # Explicit generated fixtures only, never relock a checkout project.
    data = subprocess.check_output([RUNNER, "lock", root])
    (root / "Oil.lock").write_bytes(data)


def project(tmp):
    root, state = tmp / "two packages", tmp / "counter-state"
    shutil.copytree(BOOT / "examples/project", root)
    main = root / "src/main.oil"
    receipt = root / "src/receipt.oil"
    original = main.read_text()
    all_tests = ["test_exact_stock", "test_shortfall", "test_remaining"]
    first = run(root, state)
    assert first["mode"] == "full" and first["reason"] == "initial"
    assert first["compiler"]["flags"] == inv.FLAGS
    compare(root, first, all_tests)
    assert run(root, state)["mode"] == "skip"

    # No behavior change in either consumer. The stock test is independent.
    receipt.write_text(receipt.read_text().replace("Receipt(true, left)", "Receipt(true, wrap_add(left, 0))"))
    lock(root)
    report = run(root, state)
    assert report["before"] == first["snapshot"] != report["snapshot"]
    compare(root, report, all_tests[1:])
    main.write_text("// Å\n" + original)
    lock(root)
    compare(root, run(root, state), [])
    main.write_text("// Å\n" + original.replace("== 12", "== 11"))
    lock(root)
    bad = run(root, state, status=1)
    compare(root, bad, ["test_remaining"], 1)
    row = bad["execution"]["suite"]["tests"][0]
    assert row["line"] == 10 and row["diagnostic"]["code"] == "E081"
    again = run(root, state, status=1)
    assert again["reason"] == "recovery" and again["before"] == bad["before"]
    compare(root, again, all_tests, 1)

    # Failure cannot drop the guard or hide a newly passing test later.
    main.write_text(original.replace("test_remaining", "test_new"))
    lock(root)
    removed = run(root, state, "--full", status=1)
    assert removed["removed"] == [bad["selected"][0]] and removed["execution"] is None
    main.write_text(original)
    lock(root)
    recovery = run(root, state)
    assert recovery["reason"] == "recovery"
    compare(root, recovery, all_tests)
    main.write_text(original + "fn test_new()->bool{true}\n")
    lock(root)
    added = run(root, state)
    assert added["added"] == added["selected"]
    compare(root, added, ["test_new"])
    main.write_text(original)
    lock(root)
    assert run(root, state, status=1)["removed"] == added["added"]
    main.write_text(original + "fn test_new(i:u64)->bool{true}\n")
    lock(root)
    assert run(root, state, status=1)["execution"]["suite"]["tests"][-1]["diagnostic"]["code"] == "E080"
    main.write_text(original + "fn test_new()->bool{true}\n")
    lock(root)
    assert run(root, state)["reason"] == "recovery"
    # A stale lock, compiler error or timeout cannot advance the passing state.
    good = main.read_text()
    main.write_text(good + "fn unused()->bool{42}\n")
    assert run(root, state, status=2)["error"]["code"] == "lock"
    lock(root)
    assert not run(root, state, status=2)["check"]["ok"]
    main.write_text(good)
    lock(root)
    assert run(root, state, "--timeout", "1")["reason"] == "recovery"
    main.write_text(good.replace("bool{true}", "bool{while true {}; true}"))
    lock(root)
    timeout = run(root, state, "--timeout", "1", status=2)
    assert timeout["mode"] == "focused" and timeout["execution"]["timedOut"]
    main.write_text(good)
    lock(root)
    assert run(root, state, "--timeout", "1")["reason"] == "recovery"
    assert run(root, state)["reason"] == "policy"
    assert run(root, state, "--full")["reason"] == "requested"
    assert run(root, state, "--checked")["reason"] == "policy"
    assert run(root, state, "--checked")["mode"] == "skip"
    assert run(root, state, status=2)["error"]["code"] == "policy"
    assert run(root, state, "--full", status=2)["error"]["code"] == "policy"
    assert run(root, state, "--checked")["reason"] == "recovery"
    main.write_text(good + "fn change(p:u64)->u64 needs{native}{borrow v=packed_slice(14,1);packed_set(p,0)}\n")
    lock(root)
    rejected = run(root, state, "--checked", status=2)
    assert rejected["error"]["code"] == "check" and rejected["execution"] is None
    assert "cannot prove" in rejected["check"]["diagnostics"][0]["message"]
    assert run(root, tmp / "strict-only")["mode"] == "full"
    print("Verified selective execution, membership, compiler checks, stale locks, timeout and recovery")


def callbacks(tmp):
    root, state = tmp / "callbacks", tmp / "callbacks-state"
    root.mkdir()
    (root / "Oil.pack").write_text("root app\npackage app\nsource left.oil\nsource right.oil\n")
    for side in ("left", "right"):
        data = (BOOT / "tests/private-functions" / (side + ".oil")).read_text()
        (root / (side + ".oil")).write_text(data + f"fn test_{side}()->bool{{{side}(1)==2}}\n")
    lock(root)
    compare(root, run(root, state, "--checked"), ["test_left", "test_right"])
    left = root / "left.oil"
    left.write_text(left.read_text().replace("{ a }", "{ b }"))
    lock(root)
    compare(root, run(root, state, "--checked", status=1), ["test_left"], 1)
    # No discovered tests is a failure, even on the first request.
    for file in root.glob("*.oil"):
        file.write_text(file.read_text().replace("fn test_", "private fn test_"))
    lock(root)
    empty = run(root, tmp / "empty", status=1)
    assert empty["execution"]["suite"]["diagnostics"][0]["code"] == "E082"
    print("Verified a library with same-named private generic callbacks and empty-suite rejection")


def entry(tmp):
    root, state = tmp / "entry", tmp / "entry-state"
    root.mkdir()
    (root / "Oil.pack").write_text("root demo\npackage demo\nsource a.oil\n")
    source = root / "a.oil"
    original = "fn main()->unit{}\nfn test_true()->bool{true}\n"
    source.write_text(original)
    lock(root)
    run(root, state)
    # The original program checks, but the caller lacks the effect of the
    # replacement test entry. Skipping a runner would miss this rejection.
    source.write_text(original + "fn drive()->unit{main()}\n")
    lock(root)
    failed = run(root, state, status=2, stderr=True)
    assert failed["reason"] == "entry" and failed["execution"]["stage"] == "test-build"
    source.write_text(original.replace("main", "missing"))
    lock(root)
    assert run(root, state, status=2)["error"]["code"] == "check"
    print("Verified an application cannot lose main or hide a failing runner build")


def toolchain(tmp):
    # Run a private checkout and instrument the compiler that builds each
    # runner. Count actual generated drivers, including on a zero-test hit.
    copied = tmp / "bootstrap"
    root, state = tmp / "trace", tmp / "trace-state"
    shutil.copytree(BOOT / "examples/project", root)
    for folder in ("tools/otest", "tools/oinvalidate", "tools/oproject", "tools/oindex",
                   "tools/opack", "lib/json"):
        shutil.copytree(BOOT / folder, copied / folder)
    for name in set(inv.INDEX + inv.PACK):
        inv.stage(copied, name, (BOOT / name).read_bytes())
    cli = copied / "tools/otest/otest"
    trace = tmp / "builds"
    seed = "seeds/oil-" + inv.host()
    wrapper = copied / seed
    wrapper.parent.mkdir()
    wrapper.write_text("#!/usr/bin/env bash\n"
                       'if [[ $1 == build && $* == *"/tests" ]]; then\n'
                       f'    echo "$*" >> {shlex.quote(str(trace))}\n'
                       'fi\n'
                       f'exec {shlex.quote(str(BOOT / seed))} "$@"\n')
    wrapper.chmod(0o700)
    report = run(root, state, "--checked", cli=cli)
    assert report["compiler"]["sha256"] == sha256(wrapper.read_bytes()).hexdigest()
    assert run(root, state, "--checked", cli=cli)["mode"] == "skip"
    assert len(trace.read_text().splitlines()) == 1 and " --checked " in trace.read_text()
    wrapper.write_text(wrapper.read_text() + "# different compiler identity\n")
    assert run(root, state, "--checked", cli=cli)["reason"] == "compiler"
    suite = copied / "tools/oproject/suite.oil"
    suite.write_text(suite.read_text() + "// helper edit\n")
    assert run(root, state, "--checked", cli=cli)["reason"] == "tools"
    assert len(trace.read_text().splitlines()) == 3
    # Stop before checking the project. Restoration of the exact compiler
    # and helper inputs cannot turn that interrupted run into a skip.
    private = copied / "tools/oinvalidate/invalidate.py"
    original = private.read_bytes()
    private.write_bytes(original + b"\ndef host(): raise SystemExit(17)\n")
    p = subprocess.run([cli, root, "--state-dir", state, "--checked"], capture_output=True, timeout=30)
    assert p.returncode == 17 and not p.stdout
    private.write_bytes(original)
    assert run(root, state, "--checked", cli=cli)["reason"] == "recovery"
    assert len(trace.read_text().splitlines()) == 4
    assert run(root, root / "state", status=2)["error"]["code"] == "state"
    assert run(BOOT / "examples/project", state, status=2)["error"]["code"] == "state"
    data = state / "otest.json"
    obj = json.loads(data.read_bytes())
    obj["state"]["tests"] = []
    data.write_text(json.dumps(obj))
    assert run(root, state, status=2)["error"]["code"] == "state"
    print("Verified actual runner builds, compiler and helper changes, project isolation and state integrity")


def corpus(tmp):
    path = BOOT.parent / "bench/agent/edit-oracle"
    if not (path / "fixtures.py").exists():
        print("Skipped optional BUILD-1 fixtures")
        return
    sys.path.insert(0, str(path))
    import fixtures
    for size in ("small", "large"):
        root, state = tmp / size, tmp / (size + "-state")
        def edit(kind):
            if root.exists():
                shutil.rmtree(root)
            fixtures.materialize(size, kind, root)
        both = ["test_fare", "test_network"]
        edit("base")
        compare(root, run(root, state), both)
        for kind, selected in (("body", both[1:]), ("constant", both), ("layout", both),
                               ("signature", both), ("location", []), ("dependency", [])):
            edit(kind)
            compare(root, run(root, state), selected)
            edit("base")
            compare(root, run(root, state), selected)
        edit("test-move")
        assert run(root, state, status=1)["error"]["code"] == "baseline"
        edit("rollback")
        compare(root, run(root, state), both)
        print("Verified transitive edits and clean execution on the", size, "BUILD-1 graph")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="verify-otest-") as tmp:
        print("Testing", inv.host(), sha256((BOOT / "seeds" / ("oil-" + inv.host())).read_bytes()).hexdigest())
        for check in (project, callbacks, entry, toolchain, corpus):
            check(Path(tmp))
