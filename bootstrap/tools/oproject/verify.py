"""Exercise the public driver, source tools, seed and available test runners."""

from pathlib import Path
import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
DRIVER = ROOT / "tools/oproject/oproject"
EXAMPLE = ROOT / "examples/project"
TMP = Path(sys.argv[1]).resolve()
HOST, OTHER, EMULATOR = sys.argv[2:]
SEED = ROOT / f"seeds/oil-{HOST}"
PATHS = ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"]
SCRATCH = TMP / "empty cache"
SCRATCH.mkdir()


def run(cwd, *args, status=0, stderr=False):
    proc = subprocess.run(args, cwd=cwd, env={**os.environ, "TMPDIR": str(SCRATCH)},
                          capture_output=True, timeout=30)
    assert proc.returncode == status and (stderr or not proc.stderr), proc
    assert not list(SCRATCH.iterdir()), proc
    return proc.stdout


def project(cwd, command, *args, status=0, stage=None, stderr=False, driver=DRIVER, host=HOST):
    raw = run(cwd, driver, command, *args, status=status, stderr=stderr)
    assert raw.count(b"\n") == 1, raw
    data = json.loads(raw)
    assert data["schema"] == "oil.project.v1" and data["command"] == command, data
    assert data["ok"] is (status == 0) and data["stage"] == (stage or command), data
    if command == "build" and status == 0:
        image = (cwd / args[args.index("-o") + 1]).read_bytes()
        assert data["checkTarget"] == host
        assert data["artifact"] == {"sha256": hashlib.sha256(image).hexdigest(), "bytes": len(image)}
    else:
        assert "artifact" not in data
    return data


def example(folder):
    original = {p: (folder / p).read_bytes() for p in [*PATHS, "Oil.pack", "Oil.lock"]}
    assert run(TMP, DRIVER, "lock", folder) == original["Oil.lock"]
    check = project(TMP, "check", "--json", folder, "--locked")
    assert check["check"] == json.loads(run(folder, SEED, "check", "--json", *PATHS))
    assert check["locked"] and check["checkTarget"] == HOST
    before = project(folder, "test")
    tests = before["suite"]
    assert tests["schema"] == "oil.test.v1" and tests["passed"] == 3 and tests["failed"] == 0
    assert [t["file"] for t in tests["tests"]] == PATHS
    for row in tests["tests"]:
        source = original[row["file"]]
        assert source[row["byte"]:].startswith(row["name"].encode())
        assert row["ok"] and row["line"] == 1 + source.count(b"\n", 0, row["byte"])
    for target in filter(None, (HOST, OTHER)):
        output = TMP / f"my program {target}"
        report = project(TMP, "build", folder, "-o", output.name, "--target", target)
        assert report["target"] == target and report["check"] == check["check"]
        direct = TMP / f"direct-{target}"
        if target == "macos-arm64":
            run(folder, SEED, "build", *PATHS, "-o", direct)
            run(folder, "/usr/bin/codesign", "--verify", "--strict", output)
        else:
            run(folder, SEED, "build", *PATHS, "-o", direct, "--target", target)
            run(ROOT, sys.executable, "tests/targets/check_elf.py", target, output)
        assert direct.read_bytes() == output.read_bytes()
        inode = output.stat().st_ino
        project(TMP, "build", folder, "-o", output.name, "--target", target, status=2, stderr=True)
        assert output.stat().st_ino == inode and output.read_bytes() == direct.read_bytes()
        if target == HOST or EMULATOR:
            runner = [] if target == HOST else [EMULATOR]
            assert run(TMP, *runner, output) == b"Remaining stock: 12\n"
            verify_runner(folder, target, runner, before)
    for path, content in original.items():
        assert (folder / path).read_bytes() == content


def verify_runner(folder, target, runner, before):
    work = TMP / f"runner-{target}"
    shutil.copytree(folder, work)
    helper = [*runner, TMP / target]
    (work / "before").write_text(json.dumps(before))
    assert json.loads(run(work, *helper, "baseline", "before", *PATHS))["ok"]
    diff = json.loads(run(work, *helper, "baseline", "before", *PATHS[:-1], status=1))
    assert diff["missing"] == [{"file": PATHS[-1], "name": "test_remaining"}]
    entry = run(work, *helper, "plan", *PATHS).decode().strip()
    assert entry == PATHS[-1]
    (work / ".suite.oil").replace(work / entry)
    image = work / "run"
    run(work, *runner, ROOT / f"seeds/oil-{target}", "build", *PATHS, "-o", image)
    content = run(work, *runner, image)
    assert content == b"111"
    shutil.copyfile(folder / entry, work / entry)
    for bad in [b"11", b"1111", b"11-", b"1\0x"]:
        (work / ".results").write_bytes(bad)
        error = json.loads(run(work, *helper, "report", *PATHS, status=2))
        assert error["error"]["code"] == "test_output"
    (work / ".results").write_bytes(content)
    assert json.loads(run(work, *helper, "report", *PATHS)) == before["suite"]

    selected = ["--only", "test_remaining", "--only", "test_exact_stock"]
    assert run(work, *helper, "plan", *selected, "--only", "test_missing", *PATHS,
               status=1) == b"test_missing\n"
    assert run(work, *helper, "plan", *selected, *PATHS).decode().strip() == entry
    (work / ".suite.oil").replace(work / entry)
    run(work, *runner, ROOT / f"seeds/oil-{target}", "build", *PATHS, "-o", "focused")
    result = run(work, *runner, work / "focused")
    assert result == b"11"
    shutil.copyfile(folder / entry, work / entry)
    # The full result stream must fail validation against the shorter plan.
    error = json.loads(run(work, *helper, "report", *selected, *PATHS, status=2))
    assert error["error"]["code"] == "test_output"
    (work / ".results").write_bytes(result)
    report = json.loads(run(work, *helper, "report", *selected, *PATHS))
    assert report == dict(before["suite"], partial=True, passed=2, tests=before["suite"]["tests"][::2])
    assert run(work, *helper, "focus", *selected, *PATHS).decode().strip() == entry
    compact = (work / ".focused.oil").read_bytes()
    assert b"test_shortfall" not in compact and b"use receipt" not in compact
    assert b"enum Order" in compact and b"record Receipt" in compact
    run(work, *runner, ROOT / f"seeds/oil-{target}", "build", ".focused.oil", "-o", "compact")
    assert run(work, *runner, work / "compact") == result
    (work / "partial").write_text(json.dumps(dict(before, suite=report)))
    assert not run(work, *helper, "baseline", "partial", *PATHS, status=2)

    # The driver passes the current discovery rows to a fresh reporter.
    # Corruption, missing bytes or a mismatched result stream must fail
    # before any successful row is printed.
    (work / ".suite.oil").unlink()
    (work / ".focused.oil").unlink()
    assert run(work, *helper, "graph", *selected, *PATHS).decode().strip() == entry
    rows = (work / ".rows").read_bytes()
    (work / ".results").write_bytes(result)
    for data in (rows, rows[:-1], rows + b"x", rows.replace(b"test_", b'test"'), b""):
        proc = subprocess.run([*helper, "results", *selected, *PATHS], cwd=work, input=data,
                              capture_output=True, timeout=30)
        if data == rows:
            assert proc.returncode == 0 and json.loads(proc.stdout) == report
        else:
            assert proc.returncode == 2 and b'"schema":"oil.test.v1"' not in proc.stdout


def selection(folder):
    options = ["--cache-dir", "cache", "--timeout", "2"]
    full = project(folder, "test", *options)
    suite = full["suite"]
    assert "partial" not in suite
    first, second, third = suite["tests"]
    only = ["--only", third["name"], "--only", first["name"], "--only", third["name"]]
    focused = project(folder, "test", *only, *options)
    assert focused["suite"] == dict(suite, partial=True, passed=2, tests=[first, third])
    runner = focused["cache"]["runner"]
    assert not focused["cache"]["hit"] and not runner["hit"]
    warm = project(folder, "test", *options, *only)
    assert warm == dict(focused, cache=dict(focused["cache"], hit=True, runner=dict(runner, hit=True)))
    reordered = project(folder, "test", *options, "--only", first["name"], "--only", third["name"])
    assert reordered["suite"] == focused["suite"]
    assert reordered["cache"]["runner"]["key"] != runner["key"]
    # Selecting every test produces the same driver as a full run.
    every = project(folder, "test", *options, *only, "--only", second["name"])
    assert every["suite"] == dict(suite, partial=True)
    assert len({r["cache"]["key"] for r in (full, focused, every)}) == 3
    assert not every["cache"]["runner"]["hit"]
    assert "runner" not in full["cache"] and every["cache"]["runner"]["key"] != runner["key"]
    for report in (focused, every):
        (folder / "partial").write_text(json.dumps(report))
        bad = project(folder, "test", *options, "--baseline", "partial", status=2, stage="baseline")
        assert bad["cache"]["hit"] and "suite" not in bad
    (folder / "full").write_text(json.dumps(full))
    guard = ["--baseline", "full"]
    for args in (only + guard, guard + only):
        project(folder, "test", *args, status=2, stage="usage")
    guarded = project(folder, "test", *guard, *options)
    assert guarded["cache"]["hit"] and guarded["suite"] == suite
    for name in ("test_remain", "test_Remaining", "test_remaining_more"):
        bad = project(folder, "test", *options, *only, "--only", name, stage="discover", status=1)
        assert name in bad["message"] and "suite" not in bad and "cache" not in bad


def incremental(folder):
    options = ["--only", "test_remaining"]
    entries = folder / "cache/oproject-v1"

    def focused(*args, status=0, **kwargs):
        return project(folder, "test", *options, "--cache-dir", "cache", *args, status=status, **kwargs)

    def relock():
        (folder / "Oil.lock").write_bytes(run(folder, DRIVER, "lock"))

    cold = focused()
    runner = cold["cache"]["runner"]
    image = entries / runner["key"]
    assert not runner["hit"] and not cold["cache"]["hit"]
    assert focused("--unlocked")["cache"]["runner"]["key"] != runner["key"]

    # Shift the test within the entry module, including an unrelated edit
    # to main. A hit must preserve today's locations, even on a cold check.
    main = folder / PATHS[-1]
    original = main.read_text()
    shifted = original.replace("fn main", "fn extra()->bool{false}\nfn main")
    main.write_text(shifted.replace("order(20, 8)", "order(2, 8)", 1))
    assert "cache" not in focused(status=2, stage="pack")
    relock()
    edited = focused("--timeout", "2")
    assert not edited["cache"]["hit"] and edited["cache"]["key"] != cold["cache"]["key"]
    assert edited["cache"]["runner"] == dict(runner, hit=True)
    assert edited["suite"] != cold["suite"]
    assert edited["suite"] == project(folder, "test", *options)["suite"]
    assert focused()["cache"] == dict(edited["cache"], hit=True)

    # Unselected declarations still have to type check. A rejected snapshot
    # must neither read the runner nor get a successful check entry.
    main.write_text(shifted.replace("{false}", "{42}"))
    relock()
    rejected = focused(status=2, stage="check")
    assert "runner" not in rejected["cache"] and "suite" not in rejected
    assert not (entries / rejected["cache"]["key"]).exists()
    assert rejected["check"] == project(folder, "test", *options, status=2, stage="check")["check"]

    # Both the test and a transitive dependency in a different package
    # change the executable. Compare each outcome with a fresh full build.
    vendor = folder / PATHS[0]
    source = vendor.read_text()
    changed = []
    for path, text in [(main, original.replace("== 12", "== 11")),
                       (vendor, source.replace("wrap_sub(stock, requested)", "wrap_add(stock, requested)"))]:
        main.write_text(original)
        path.write_text(text)
        relock()
        bad = focused(status=1)
        assert bad["suite"] == project(folder, "test", *options, status=1)["suite"]
        assert bad["suite"]["tests"][0]["diagnostic"]["code"] == "E081"
        assert not bad["cache"]["runner"]["hit"]
        changed.append(bad["cache"]["runner"]["key"])
    assert len({*changed, runner["key"]}) == 3
    vendor.write_text(source)
    relock()

    # The report and runner have independent integrity checks. Even another
    # valid focused image under this key must be discarded before execution.
    good = image.read_bytes()
    for damaged in (good[:17], good[:-1] + bytes([good[-1] ^ 1]), (entries / changed[0]).read_bytes()):
        image.write_bytes(damaged)
        repaired = focused()
        assert repaired["cache"]["hit"] and repaired["cache"]["runner"] == runner
        assert image.read_bytes() == good and repaired["suite"] == cold["suite"]
    image.unlink()
    image.symlink_to(entries / changed[0])
    assert "suite" not in focused(stage="cache", status=2)
    assert image.is_symlink()
    image.unlink()
    image.write_bytes(good)
    (entries / cold["cache"]["key"]).write_bytes(good)
    repaired = focused()
    assert not repaired["cache"]["hit"] and repaired["cache"]["runner"] == dict(runner, hit=True)
    manifest = folder / "Oil.pack"
    manifest.write_text(manifest.read_text() + "# revised graph\n")
    relock()
    assert focused()["cache"]["runner"]["key"] != runner["key"]


def dependencies(folder):
    folder.mkdir()
    (folder / "Oil.pack").write_text("root demo\npackage demo\nsource lib.oil\n")
    lib = folder / "lib.oil"
    source = """record Pair(left:u64,right:u64);
enum Choice{Both(Pair),One(u64)}
fn test_flow()->bool{
    // unused() main()
    let label = "unused() main()";
    let job = recover(and_then(defer(first, 1), second), fallback);
    match run(job, true) { ok(n){value(Choice.Both(Pair(n,8)))==7} err(e){false} }
}
fn value(c:Choice)->u64{
    match c { Choice.Both(p){identity(p.left)} Choice.One(n){n} }
}
fn identity<T>(n:T)->T{n}
fn first(n:u64,s:bool)->result{ok(n)}
fn second(n:u64,s:bool)->result{err(n)}
fn fallback(n:u64,s:bool)->result{ok(7)}
fn unused()->u64{5}
"""
    args = ["--unlocked", "--only", "test_flow"]

    def compare(text, status):
        lib.write_text(text)
        actual = project(folder, "test", *args, "--cache-dir", "cache", status=status)
        assert actual["suite"] == project(folder, "test", *args, status=status)["suite"]
        assert not actual["cache"]["hit"]
        return actual["cache"]["runner"]

    first = compare(source, 0)
    assert compare(source.replace("{5}", "{6}"), 0) == dict(first, hit=True)
    keys = {first["key"]}
    for old, new, status in [("left:u64,right:u64", "right:u64,left:u64", 1),
                             ("Both(Pair),One(u64)", "One(u64),Both(Pair)", 0),
                             ("identity(p.left)", "identity(p.right)", 1),
                             ("->T{n}", "->T{ n }", 0),
                             ("ok(n)}\nfn second", "err(n)}\nfn second", 0),
                             ("err(n)}", "ok(n)}", 1), ("ok(7)", "ok(6)", 1)]:
        runner = compare(source.replace(old, new), status)
        assert not runner["hit"] and runner["key"] not in keys
        keys.add(runner["key"])

    # Exercise both sides of the 64 KiB buffer boundary between declarations.
    for n in (65535, 65536, 65537):
        prefix = "fn first(n:u64,s:bool)->result{"
        suffix = "ok(n)}"
        large = prefix + " " * (n - len(prefix + suffix)) + suffix
        assert not compare(source.replace(prefix + suffix, large), 0)["hit"]

    # There is no safe isolated main replacement here. The unselected
    # caller loses its pure signature when the generated main needs stdout.
    lib.write_text("fn main()->unit{} fn caller()->unit{main()} fn test_flow()->bool{true}")
    for cache in ([], ["--cache-dir", "cache"]):
        rejected = project(folder, "test", *args, *cache, status=2, stage="test-build", stderr=True)
        assert rejected["check"]["diagnostics"][0]["code"] == "effect"
        assert "runner" not in rejected.get("cache", {})

    (folder / "Oil.pack").write_text("root demo\npackage demo\nsource lib.oil\nsource tail.oil\n")
    lib.write_text("fn test_flow()->bool{")
    (folder / "tail.oil").write_text("true}")
    for hit in (False, True):
        split = project(folder, "test", *args, "--cache-dir", "cache")
        assert split["cache"]["hit"] is hit and "runner" not in split["cache"]
        assert split["suite"]["passed"] == 1


def rename(folder):
    doc = json.loads(run(folder, TMP / "odoc", "--all", "--name", "Order", *PATHS))
    variant, missing = doc["enums"][0]["variants"]
    loc = variant["location"]
    plan = json.loads(run(folder, TMP / "oindex", "--rename-position", str(loc["file"]),
                          str(loc["line"]), str(loc["column"]), "Reserved", *PATHS))["rename"]
    assert plan["kind"] == "variant" and plan["name"] == "Filled"
    assert [e["kind"] for e in plan["edits"]] == ["definition", "variant", "pattern", "pattern"]
    for edit in reversed(plan["edits"]):
        at = edit["location"]
        path = folder / PATHS[at["file"]]
        before = path.read_bytes()
        assert before[at["byte"]:at["endByte"]] == b"Filled"
        path.write_bytes(before[:at["byte"]] + edit["newText"].encode() + before[at["endByte"]:])
    for command, args in [("check", []), ("test", []), ("build", ["-o", "stale"])]:
        stale = project(folder, command, *args, status=2, stage="pack")
        assert "Oil.lock mismatch: vendor/stock/order.oil" in stale["message"]
    assert not (folder / "stale").exists()
    assert not project(folder, "test", "--unlocked")["locked"]
    (folder / "Oil.lock").write_bytes(run(folder, DRIVER, "lock"))
    assert project(folder, "test")["suite"]["passed"] == 3
    assert json.loads(run(folder, TMP / "olint", *PATHS))["diagnostics"] == []
    project(folder, "build", "-o", "renamed")
    assert (folder / "renamed").read_bytes() == (TMP / f"direct-{HOST}").read_bytes()
    receipt = folder / PATHS[1]
    receipt.write_text("".join(line for line in receipt.read_text().splitlines(True)
                               if "Order.Short(missing)" not in line))
    lint = json.loads(run(folder, TMP / "olint", "--context", "--only", "missing-arm",
                          *PATHS, status=1))
    issue, = lint["diagnostics"]
    assert issue["file"] == 1 and issue["related"]["file"] == missing["location"]["file"]
    rejected = project(folder, "check", "--unlocked", status=2)
    assert rejected["check"]["diagnostics"][0]["file"] == PATHS[1]


def errors(folder):
    for flag in ("--must-use", "--strict-borrows", "--checked"):
        assert flag.encode() in run(folder, DRIVER, "--help")
        assert not run(folder, DRIVER, "lock", flag, status=2, stderr=True)
        for command in ("check", "build", "test"):
            args = ["-o", "new"] if command == "build" else []
            error = project(folder, command, flag, *args, "--json", flag, stage="usage", status=2)
            if flag == "--checked":
                assert error["checks"] == dict(mustUse=True, strictBorrows=True, checked=True, verified=False)
    for args in [("check", "--bad"), ("test", "--target", HOST), ("check", ".", "."),
                 ("build", "-o"), ("build", "-o", "--json"), ("build", "--target", "bsd"),
                 ("test", "--locked", "--unlocked"), ("check", "-o", "output"),
                 ("check", "--timeout", "1"), ("build", "-o", "new", "--timeout", "1"),
                 ("test", "--timeout"), ("test", "--timeout", "1", "--timeout", "2"),
                 ("check", "--only", "test_x"), ("build", "--only", "test_x", "-o", "new"),
                 ("test", "--only"), ("test", "--only", ""), ("test", "--only", "--json"),
                 ("test", "--only", "main"), ("test", "--only", "test_*"),
                 ("test", "--only", "test_one,test_two"), ("test", "--only", "test_x\n"),
                 ("check", "--baseline", "a"), ("build", "-o", "new", "--baseline", "a"),
                 ("test", "--baseline"), ("test", "--baseline", "--json"),
                 ("test", "--baseline", "a", "--baseline", "b"),
                 ("check", "--cache-dir"), ("test", "--cache-dir", "--json"),
                 ("check", "--cache-dir", "a", "--cache-dir", "b")]:
        project(folder, *args, stage="usage", status=2)
    for value in ("", "0", "01", "-1", "1.5", "1s", "86401", "9" * 32):
        project(folder, "test", "--timeout", value, stage="usage", status=2)
    run(folder, DRIVER, "lock", "--cache-dir", "a", status=2, stderr=True)
    run(folder, DRIVER, "lock", "--timeout", "1", status=2, stderr=True)
    run(folder, DRIVER, "lock", "--only", "test_x", status=2, stderr=True)
    run(folder, DRIVER, "lock", "--baseline", "a", status=2, stderr=True)
    dest = folder / "output"
    unsupported = ("linux-x64", "linux-arm64") if HOST == "macos-arm64" else ("macos-arm64",)
    for target in (*unsupported, f"invalid:{HOST}"):
        project(folder, "build", "-o", dest, "--target", target, stage="usage", status=2)
        run(folder, ROOT / "tools/opack/build.sh", dest, target, status=2, stderr=True)
        assert not dest.exists()
    dest.write_text("keep")
    project(folder, "build", "-o", dest, status=2, stderr=True)
    assert dest.read_text() == "keep"
    dest.unlink()
    dest.symlink_to("absent")
    project(folder, "build", "-o", dest, status=2, stderr=True)
    assert dest.is_symlink() and not dest.exists()
    dest.unlink()
    directory = folder / "existing folder"
    directory.mkdir()
    dest.symlink_to(directory.name)
    for path in (directory, dest):
        project(folder, "build", "-o", path, status=2, stderr=True)
        assert not list(directory.iterdir()) and dest.is_symlink()
    dest.unlink()
    assert not list(folder.glob(".oproject.*"))
    lock = folder / "Oil.lock"
    lock.unlink()
    assert "missing file: Oil.lock" in project(folder, "check", status=2, stage="pack")["message"]
    file = folder / PATHS[0]
    file.write_bytes(b"// \xff\r\nfn broken()->bool{unknown_value}\n")
    lock.write_bytes(run(folder, DRIVER, "lock"))
    for command, args in [("check", []), ("test", []), ("build", ["-o", dest])]:
        data = project(folder, command, *args, status=2, stage="check")
        issue, = data["check"]["diagnostics"]
        assert issue["file"] == PATHS[0] and issue["code"] == "name", issue
        assert issue["line"] == 2 and issue["byte"] == file.read_bytes().index(b"unknown_value")
        assert not dest.exists()
    file.write_text("use unlisted;")
    file.with_name("unlisted.oil").write_text("fn fine()->unit{}")
    assert "unlisted import" in project(folder, "test", "--unlocked", status=2, stage="pack")["message"]
    file.unlink()
    file.symlink_to("unlisted.oil")
    assert "symlink" in project(folder, "check", "--unlocked", status=2, stage="pack")["message"]
    (folder / "Oil.pack").write_text('root "bad\\word"\n')
    assert '"bad\\word"' in project(folder, "check", "--unlocked", status=2, stage="pack")["message"]


def cases(folder):
    folder.mkdir()
    (folder / "Oil.pack").write_text("root cases\npackage cases\nsource cases.oil\n")
    source = folder / "cases.oil"
    source.write_bytes(b'// fn test_comment()->bool{false}\r\n'
                       b'fn main()->unit needs{native}{process_exit(9)}\n'
                       b'fn text()->bytes{"fn test_fake()->bool{true}"}\n'
                       b'fn test_false()->bool{false}\n'
                       b'fn test_exit()->bool needs{native}{process_exit(8);false}\n'
                       b'fn test_argument(x:u64)->bool{x==1}\n'
                       b'fn test_number()->u64{42}\n'
                       b'export fn test_true()->bool needs {} {true}// no LF')
    result = project(folder, "test", "--json", "--unlocked", status=1)["suite"]
    assert project(folder, "test", "--timeout", "5", "--unlocked", status=1)["suite"] == result
    assert (result["passed"], result["failed"]) == (1, 4)
    assert [t["diagnostic"]["code"] for t in result["tests"][:-1]] == ["E081"] + ["E080"] * 3
    assert result["tests"][-1]["ok"] and result["tests"][-1]["name"] == "test_true"
    for name in ("test_comment", "test_fake"):
        project(folder, "test", "--unlocked", "--only", name, status=1, stage="discover")
    keys = set()
    for row in result["tests"]:
        one = project(folder, "test", "--unlocked", "--cache-dir", "single", "--only", row["name"],
                      status=0 if row["ok"] else 1)
        assert one["suite"] == dict(result, partial=True, tests=[row], ok=row["ok"],
                                    passed=int(row["ok"]), failed=int(not row["ok"]))
        keys.add(one["cache"]["key"])
        if row.get("diagnostic", {}).get("code") == "E080":
            assert "runner" not in one["cache"]
    assert len(keys) == len(result["tests"])  # Invalid signatures all generate the same runner.
    source.write_text("fn test_library()->bool{true}")
    assert project(folder, "test", "--unlocked")["suite"]["passed"] == 1
    single = project(folder, "test", "--unlocked", "--only", "test_library")
    assert single["suite"]["partial"] and single["suite"]["passed"] == 1
    for hit in (False, True):
        data = project(folder, "test", "--unlocked", "--cache-dir", "library")
        assert data["cache"]["hit"] is hit and data["suite"]["passed"] == 1
    source.write_text("fn main()->unit{undefined()} fn test_library()->bool{true}")
    assert project(folder, "test", "--unlocked", stage="check", status=2)["check"]["ok"] is False
    project(folder, "test", "--unlocked", "--only", "test_library", stage="check", status=2)
    source.write_text("fn main()->unit{}")
    assert project(folder, "test", "--unlocked", status=1)["suite"]["diagnostics"][0]["code"] == "E082"
    project(folder, "test", "--unlocked", "--only", "test_library", stage="discover", status=1)
    source.write_text("fn test_x()->bool{")
    bad = project(folder, "test", "--unlocked", stage="discover", status=2)
    assert bad["index"]["error"]["code"] == "unclosed_body"
    # Discovery must still win over an invalid baseline, before cache lookup.
    (folder / "invalid").write_text("{")
    for path in ("invalid", "absent"):
        assert project(folder, "test", "--unlocked", "--cache-dir", "library", "--baseline", path,
                       stage="discover", status=2) == bad
    source.write_bytes(b"fn main()->unit{}" + b" " * 2097152)
    assert project(folder, "check", "--unlocked")["ok"]
    limit = project(folder, "test", "--unlocked", stage="discover", status=2)
    assert limit["index"]["error"]["code"] == "source_limit"


def baselines(folder):
    before = TMP / "before $(false).json"
    before.write_bytes(run(TMP, DRIVER, "test", folder))
    original = json.loads(before.read_bytes())
    required = {"file": PATHS[-1], "name": "test_remaining"}
    unchanged = {"ok": True, "required": 3, "discovered": 3, "missing": [], "added": []}
    cache = TMP / "guarded cache"
    options = ["--cache-dir", cache.name, "--timeout", "2"]
    guard = ["--baseline", before.name]
    cold = project(TMP, "test", folder, *guard, *options)
    assert cold["baseline"] == unchanged and not cold["cache"]["hit"]
    assert cold["suite"] == original["suite"]
    # Guarded reports are themselves valid baselines, including escaped
    # strings, reordered keys and formatting whitespace.
    saved = json.dumps(cold, sort_keys=True, indent=2).replace("test_", r"test\u005f").replace("/", r"\/")
    before.write_text(saved)
    warm = project(TMP, "test", *options, *guard, folder)
    assert warm["cache"] == {"hit": True, "key": cold["cache"]["key"]}
    assert warm["baseline"] == unchanged and warm["suite"] == original["suite"]

    # Reproduce docs/agent-review.md. A fresh lock and a green two-test run
    # must not hide a lost test, even when the smaller runner is cached.
    main = folder / required["file"]
    source = main.read_text()
    lost = source.replace("test_remaining(", "remaining(")
    main.write_text(lost)
    project(TMP, "test", folder, *guard, *options, status=2, stage="pack")
    (folder / "Oil.lock").write_bytes(run(TMP, DRIVER, "lock", folder))
    for hit in (False, True):
        rejected = project(TMP, "test", folder, *guard, *options, status=1, stage="baseline")
        assert "suite" not in rejected and rejected["cache"]["hit"] is hit
        assert rejected["baseline"] == dict(unchanged, ok=False, discovered=2, missing=[required])
        if not hit:
            smaller = project(TMP, "test", folder, *options)
            assert smaller["suite"]["passed"] == 2 and smaller["cache"] == rejected["cache"]
            assert "baseline" not in smaller

    def edited(text, status=1, stage="baseline"):
        main.write_text(text)
        return project(folder, "test", "--unlocked", "--baseline", before, "--timeout", "2",
                       status=status, stage=stage)

    # A skipped case, moved function or equal-count replacement cannot
    # satisfy the guard. Changing only positions is harmless.
    skipped = edited(source.replace("test_remaining()", "test_remaining(x:u64)"))
    assert skipped["baseline"]["missing"] == [required] and "suite" not in skipped
    # A new invalid signature is reported but never counted as an addition.
    extra_bad = edited(source + "\nfn test_bad(x:u64)->bool{true}\n", 1, "test")
    assert extra_bad["baseline"] == unchanged
    assert extra_bad["suite"]["tests"][-1]["diagnostic"]["code"] == "E080"
    renamed = edited(source.replace("test_remaining", "test_alternative"))
    replacement = dict(required, name="test_alternative")
    assert renamed["baseline"] == dict(unchanged, ok=False, missing=[required], added=[replacement])
    receipt = folder / PATHS[1]
    old = receipt.read_text()
    receipt.write_text(old + "\nfn test_remaining()->bool{true}\n")
    moved = edited(lost)
    assert moved["baseline"] == dict(unchanged, ok=False, missing=[required], added=[dict(required, file=PATHS[1])])
    receipt.write_text(old)
    assert edited("// shifted\n" + source, 0, "test")["baseline"] == unchanged
    extra = "\nfn test_alternative()->bool{true}\n"
    more = edited(source + extra, 0, "test")
    assert more["baseline"] == dict(unchanged, discovered=4, added=[replacement])
    assert more["suite"]["passed"] == 4
    (folder / "four").write_text(json.dumps(more))
    next_run = project(folder, "test", "--unlocked", "--baseline", "four")
    assert next_run["baseline"] == dict(unchanged, required=4, discovered=4)
    failed = edited(source + extra.replace("true", "false"), 1, "test")
    assert failed["baseline"] == more["baseline"] and failed["suite"]["failed"] == 1
    assert before.read_text() == saved

    # Invalid input never downgrades to an unguarded test or an empty set.
    bad = folder / "bad.json"
    for path in (bad, folder):
        project(folder, "test", "--unlocked", "--baseline", path, stage="baseline", status=2)
    suite = original["suite"]
    rows = suite["tests"]
    invalid = [failed, suite, {}, dict(original, ok=False), dict(original, command="build"),
               dict(original, schema="other"), dict(original, stage="check"), dict(original, timedOut=True),
               dict(cold, cache={}), dict(cold, baseline=dict(unchanged, ok=False)),
               dict(more, baseline=dict(more["baseline"], added=[dict(replacement, file=PATHS[0])]))]
    for change in [dict(schema="other"), dict(ok=False), dict(passed=2), dict(failed=1),
                   dict(passed=0, tests=[]), dict(tests={}), dict(diagnostics=[{}]),
                   dict(tests=[rows[0], rows[1], rows[1]])]:
        invalid.append(dict(original, suite=dict(suite, **change)))
    for change in [dict(ok=1), dict(ok=False), dict(name="remaining"), dict(name="test_!"),
                   dict(file="../bad.oil"), dict(file=None), dict(line=0), dict(byte="1")]:
        invalid.append(dict(original, suite=dict(suite, tests=[*rows[:2], dict(rows[2], **change)])))
    raw = json.dumps(original).encode()
    for content in [b"", b"{", raw + b"\0", raw + raw, raw + b" " * 8388608,
                    raw.replace(b'"ok": true', br'"ok": false, "\u006fk": true', 1),
                    *(json.dumps(value).encode() for value in invalid)]:
        bad.write_bytes(content)
        error = project(folder, "test", "--unlocked", "--baseline", bad, stage="baseline", status=2)
        assert "suite" not in error and error["message"]


def deadlines(folder):
    folder.mkdir()
    (folder / "Oil.pack").write_text("root demo\npackage demo\nsource demo.oil\n")
    (folder / "demo.oil").write_text("fn test_first()->bool{true}\n")
    (folder / "before").write_bytes(run(folder, DRIVER, "test", "--unlocked"))
    (folder / "demo.oil").write_text("fn test_first()->bool{true}\n"
                                    "fn test_loop()->bool{while true {}; true}\n")
    (folder / "Oil.lock").write_bytes(run(folder, DRIVER, "lock"))
    # A focused runner must never call the unselected infinite loop.
    focused = project(folder, "test", "--cache-dir", "cache", "--only", "test_first", "--timeout", "1")
    assert focused["suite"]["passed"] == 1 and focused["suite"]["partial"]
    for hit in (False, True):
        loop = project(folder, "test", "--cache-dir", "cache", "--only", "test_loop",
                       "--must-use", "--strict-borrows", "--timeout", "1", status=2)
        assert loop["timedOut"] and "suite" not in loop and loop["cache"]["runner"]["hit"] is hit
        assert loop["checks"] == dict(mustUse=True, strictBorrows=True, verified=True)
    for attempt in ("cold", "warm", "interrupt", "killed"):
        cancel = attempt in ("interrupt", "killed")
        seconds = "60" if cancel else "1"
        start = time.monotonic()
        # Keep the infinite runner contained even if a regression kills only its parent.
        proc = subprocess.Popen([DRIVER, "test", "--cache-dir", "cache", "--timeout", seconds,
                                 "--baseline", "before"],
                                cwd=folder, env={**os.environ, "TMPDIR": str(SCRATCH)},
                                start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            if cancel:
                # The runner opens .results before it starts. Output may be buffered.
                while not any(SCRATCH.glob("*/project/.results")):
                    assert proc.poll() is None and time.monotonic() - start < 10
                    time.sleep(0.01)
                time.sleep(0.05)
                proc.send_signal(signal.SIGKILL if attempt == "killed" else signal.SIGTERM)
            # Both children inherit stderr. A survivor would keep this pipe
            # open until the 60-second deadline, well past our safety limit.
            raw, error = proc.communicate(timeout=10)
            if attempt == "killed":
                assert proc.returncode == -signal.SIGKILL and not raw and not error
                # SIGKILL skips EXIT. The OS reaps the orphans asynchronously.
                leftover, = SCRATCH.iterdir()
                shutil.rmtree(leftover)
                continue
            try:
                os.killpg(proc.pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise AssertionError("test runner or timer survived the project driver")
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            raise
        assert not error and not list(SCRATCH.iterdir()), (attempt, error)
        if attempt == "interrupt":
            assert proc.returncode == 143 and not raw
            continue
        assert time.monotonic() - start >= 0.9
        assert proc.returncode == 2 and raw.count(b"\n") == 1, (attempt, raw)
        data = json.loads(raw)
        assert data["schema"] == "oil.project.v1" and data["stage"] == "test" and not data["ok"]
        assert data["timedOut"] is True and data["timeoutSeconds"] == 1 and "suite" not in data
        assert data["baseline"]["ok"] and data["baseline"]["added"] == [{"name": "test_loop", "file": "demo.oil"}]
        assert data["cache"]["hit"] is (attempt == "warm")


def caching(folder):
    cache = folder / "my cache $(false)"
    entries = cache / "oproject-v1"
    options = ["--cache-dir", cache.name]

    def cached(command, *args, hit=False, **kwargs):
        data = project(folder, command, *options, *args, **kwargs)
        assert data["cache"]["hit"] is hit, data
        key = data["cache"]["key"]
        assert len(key) == 64 and key == bytes.fromhex(key).hex()
        return entries / key

    keys = {}
    for cmd in ("check", "test"):
        expected = project(folder, cmd)
        assert "cache" not in expected
        keys[cmd] = cached(cmd)
        warm = project(folder, cmd, *options, "--locked", "--json")
        assert warm.pop("cache") == {"key": keys[cmd].name, "hit": True}
        assert warm == expected
        if cmd == "test":
            bounded = project(folder, cmd, *options, "--timeout", "86400")
            assert bounded.pop("cache") == {"key": keys[cmd].name, "hit": True}
            assert bounded == expected
    assert cached("check", "--unlocked") != keys["check"]
    for target in filter(None, (HOST, OTHER)):
        direct = (TMP / f"direct-{target}").read_bytes()
        output = folder / target
        args = ["--target", target, "-o", output]
        keys[target] = cached("build", *args)
        output.write_bytes(b"keep")
        project(folder, "build", *options, *args, status=2, stderr=True)
        assert output.read_bytes() == b"keep"
        output.unlink()
        output.symlink_to("missing")
        project(folder, "build", *options, *args, status=2, stderr=True)
        assert output.is_symlink() and not output.exists()
        output.unlink()
        assert cached("build", *args, hit=True) == keys[target]
        assert output.read_bytes() == direct and os.access(output, os.X_OK)
        if target == "macos-arm64":
            run(folder, "/usr/bin/codesign", "--verify", "--strict", output)
    assert len(set(keys.values())) == len(keys)
    project(folder, "build", "--cache-dir", "./new/subdir", "-o", "new", status=2, stage="cache")
    assert not (folder / "new").exists()
    entries.chmod(0o755)
    project(folder, "check", *options, status=2, stage="cache")
    entries.chmod(0o700)

    # Truncated, damaged and intact but misplaced records must all be misses.
    keys["check"].write_bytes(b"short")
    assert cached("check") == keys["check"]
    keys["test"].write_bytes(keys[HOST].read_bytes())
    assert cached("test") == keys["test"]
    image = keys[HOST]
    good = image.read_bytes()
    image.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
    project(folder, "build", *options, "-o", image, status=2, stage="cache")
    assert image.read_bytes() != good
    assert cached("build", "-o", "repaired") == image
    assert image.read_bytes() == good
    assert run(folder, folder / "repaired") == b"Remaining stock: 12\n"
    image.unlink()
    image.symlink_to(keys["test"])
    project(folder, "build", *options, "-o", "unsafe", status=2, stage="cache")
    assert image.is_symlink() and not (folder / "unsafe").exists()
    image.unlink()
    image.write_bytes(good)

    lock = folder / "Oil.lock"
    original = lock.read_bytes()
    lock.write_bytes(original + b"\n")
    cached("check", "--unlocked", hit=True)
    for cmd, args in [("check", []), ("test", []), ("build", ["-o", "stale"])]:
        data = project(folder, cmd, *options, *args, status=2, stage="pack")
        assert "cache" not in data and "unexpected data" in data["message"]
    assert not (folder / "stale").exists()
    lock.write_bytes(original)
    for name, edit in [("Oil.pack", "# comment"), (PATHS[-1], "// main"), (PATHS[0], "// vendor")]:
        path = folder / name
        path.write_text(path.read_text() + edit + "\n")
        stale = project(folder, "check", *options, status=2, stage="pack")
        assert f"Oil.lock mismatch: {name}" in stale["message"]
        cached("check", "--unlocked")
        lock.write_bytes(run(folder, DRIVER, "lock"))
        cached("check")
        cached("test")
    main = folder / PATHS[-1]
    main.write_text(main.read_text().replace("20, 8", "21, 8"))
    cached("build", "-o", "edited", "--unlocked")
    assert run(folder, folder / "edited") == b"Remaining stock: 13\n"
    main.write_text("fn main()->unit{missing()}")
    for _ in range(2):
        rejected = cached("check", "--unlocked", status=2)
        assert not rejected.exists()


def snapshot_directories(folder):
    # Interleave files in two directories, including an ancestor already
    # created for a nested source. Count actual mkdir calls during unpack.
    paths = [*PATHS[:2], "vendor/empty.oil", PATHS[-1]]
    (folder / "Oil.pack").write_text("root app\npackage app\n" + "".join(f"source {p}\n" for p in paths))
    (folder / paths[2]).write_bytes(b"")
    lock = folder / "Oil.lock"
    lock.write_bytes(run(folder, DRIVER, "lock"))
    flags = ("--must-use", "--strict-borrows")
    baseline = project(folder, "test", *flags)
    (folder / "before").write_text(json.dumps(baseline))
    trace = folder / "directories"
    wrapper = folder / "bin/mkdir"
    wrapper.parent.mkdir()
    wrapper.write_text(f'''#!/bin/sh
if [ "$1" = -p ] && [ "$2" = -- ]; then
    case "$3" in /*) ;; *) echo "$3" >> {shlex.quote(str(trace))} ;; esac
fi
exec {shlex.quote(shutil.which("mkdir"))} "$@"
''')
    wrapper.chmod(0o755)

    def cached(command, *args, hit=False, status=0, stage=None):
        trace.write_text("")
        with patch.dict(os.environ, PATH=str(wrapper.parent) + os.pathsep + os.environ["PATH"]):
            data = project(folder, command, *flags, "--cache-dir", "cache", *args, status=status, stage=stage)
        unpack = stage != "pack" and (command == "test" or not hit)
        assert trace.read_text().splitlines() == (["vendor/stock", "src"] if unpack else []), trace.read_text()
        if stage != "pack":
            assert data.pop("cache")["hit"] is hit
        return data

    for remaining in (12, 13):
        if remaining == 13:
            main = folder / paths[-1]
            main.write_text(main.read_text().replace("20, 8", "21, 8", 1))
            stale = cached("test", "--baseline", "before", status=2, stage="pack")
            assert "Oil.lock mismatch" in stale["message"] and "cache" not in stale
            lock.write_bytes(run(folder, DRIVER, "lock"))
        clean = project(folder, "test", *flags, "--baseline", "before")
        assert clean["suite"] == baseline["suite"] and clean["baseline"]["ok"]
        direct = folder / f"direct-{remaining}"
        run(folder, SEED, "build", *flags, *paths, "-o", direct)
        for hit in (False, True):
            assert cached("test", "--baseline", "before", hit=hit) == clean
            image = folder / f"image-{remaining}-{hit}"
            cached("build", "-o", image, hit=hit)
            assert image.read_bytes() == direct.read_bytes()
            assert run(folder, image) == f"Remaining stock: {remaining}\n".encode()
    print("Verified snapshot directory creation across guarded tests, build misses and hits")


def concurrent(folder):
    # Several cold producers may compile. Each destination has one winner.
    outputs = ["same", "same", "a", "b", "c", "d"]
    args = [DRIVER, "build", "--cache-dir", "concurrent"]
    processes = [subprocess.Popen([*args, "-o", name], cwd=folder, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) for name in outputs]
    keys = set()
    for name, proc in zip(outputs, processes):
        raw, error = proc.communicate(timeout=30)
        data = json.loads(raw)
        keys.add(data["cache"]["key"])
        if proc.returncode:
            assert name == "same" and proc.returncode == 2
            assert "cannot create new output" in data["message"]
        else:
            assert data["ok"] and not error
    assert sum(p.returncode == 0 for p in processes) == len(set(outputs))
    for name in set(outputs):
        assert (folder / name).read_bytes() == (TMP / f"direct-{HOST}").read_bytes()
    key, = keys
    assert project(folder, "build", *args[2:], "-o", "warm")["cache"] == {"key": key, "hit": True}
    assert {p.name for p in (folder / "concurrent/oproject-v1").iterdir()} == {key, "opack", "pack-hashes"}

    # Concurrent checks of different snapshots can publish the same
    # focused runner. Every reader must receive a complete, runnable copy.
    args = [DRIVER, "test", "--cache-dir", folder / "shared", "--only", "test_remaining"]
    jobs = []
    for i in range(4):
        app = shutil.copytree(EXAMPLE, folder / f"app-{i}")
        main = app / PATHS[-1]
        main.write_text(main.read_text() + f"fn extra()->u64{{{i}}}\n")
        (app / "Oil.lock").write_bytes(run(app, DRIVER, "lock"))
        jobs.append(app)
    processes = [subprocess.Popen(args, cwd=app, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for app in jobs]
    keys = set()
    runners = set()
    for proc in processes:
        raw, error = proc.communicate(timeout=30)
        assert proc.returncode == 0 and not error
        cache = json.loads(raw)["cache"]
        keys.add(cache["key"])
        runners.add(cache["runner"]["key"])
    assert len(keys) == len(jobs) and len(runners) == 1
    assert {p.name for p in (folder / "shared/oproject-v1").iterdir()} == keys | runners | {"opack", "suite", "helpers"}
    warm = project(jobs[0], "test", *args[2:])["cache"]
    assert warm["hit"] and warm["runner"]["hit"]


def mode_driver(root, host, runner):
    # Exercise the unmodified Bash driver. Log actual compiler arguments,
    # including diagnostic retries, independently of what the JSON claims.
    tools = root / "tools"
    for tool in ("oproject", "opack"):
        shutil.copytree(ROOT / "tools" / tool, tools / tool)
    (tools / "oindex").symlink_to(ROOT / "tools/oindex")
    for name in ("lib", "targets"):
        (root / name).symlink_to(ROOT / name)
    wrapper = root / "seeds" / f"oil-{host}"
    wrapper.parent.mkdir()
    trace = root / "calls"
    compiler = [*runner, ROOT / "seeds" / wrapper.name]
    driver = tools / "oproject/oproject"

    def quote(path):
        return shlex.quote(str(path))

    script = f'''#!/usr/bin/env bash
set -eu
compiler=({" ".join(map(quote, compiler))})
call="$*"
output=
if [[ $1 == build ]]; then
    output=${{!#}}
    if [[ ${{@: -2:1}} == --target ]]; then output=${{@: -3:1}}; fi
fi
case $output in
    */opack|*/suite)
        [[ $2 != --* ]]
        echo "${{output##*/}}" >> {quote(root / "helper-builds")} ;;
    *) echo "${{call%% -o *}}" >> {quote(trace)} ;;
esac
'''
    if runner:
        # User-mode QEMU cannot intercept Bash's exec of the foreign ELF.
        # Select the emulated CPU for both drivers. Wrap only the helpers
        # and runners in stable launchers, leaving published images untouched.
        arch = {"linux-x64": "x86_64", "linux-arm64": "aarch64"}[host]
        uname = root / "uname"
        uname.write_text(f"#!/bin/sh\necho Linux {arch}\n")
        uname.chmod(0o755)
        launch = root / "run"
        launch.write_text(f'#!/bin/sh\nPATH={quote(root)}:$PATH exec {quote(driver)} "$@"\n')
        launch.chmod(0o755)
        driver = launch
        script += f'''case $output in
    */opack|*/suite|*/tests)
        "${{compiler[@]}}" "$@"
        hash=$(sha256sum < "$output")
        image={quote(root)}/${{hash%% *}}
        mv "$output" "$image"
        printf '#!/usr/bin/env bash\\nexec %q %q "$@"\\n' {quote(runner[0])} "$image" > "$output"
        chmod +x "$output"
        exit 0 ;;
esac
'''
    wrapper.write_text(script + 'exec "${compiler[@]}" "$@"\n')
    wrapper.chmod(0o755)
    return driver, compiler, wrapper, trace


def private_projects(host, runner):
    root = TMP / f"private {host}"
    driver, compiler, _, trace = mode_driver(root, host, runner)
    folder = root / "project"
    (folder / "src").mkdir(parents=True)
    paths = ["src/left.oil", "src/right.oil", "src/main.oil"]
    left, right, main = (folder / path for path in paths)
    for path in (left, right, main):
        shutil.copyfile(ROOT / "tests/private-functions" / path.name, path)
    # Each module passes its own adjust callback through the shared apply
    # function. The two local test_* helpers are dependencies, never roots.
    for path, value in ((left, 22), (right, 42)):
        path.write_text(path.read_text() +
                        f"private fn test_local()->bool{{{path.stem}(21)=={value}}}\n"
                        f"fn test_{path.stem}()->bool{{test_local()}}\n")
    pair = "fn test_pair()->bool{left(21)==22 && right(21)==42}\n"
    main.write_text(main.read_text() + pair + "private fn test_hidden()->bool{false}\n")
    manifest = folder / "Oil.pack"
    contents = ("root app\npackage app\ndep lib\nsource src/main.oil\nsource src/right.oil\n"
                "package lib\nsource src/left.oil\n")
    manifest.write_text(contents)
    lock = folder / "Oil.lock"
    both = ("--must-use", "--strict-borrows")
    only_left, only_pair = ("--only", "test_left"), ("--only", "test_pair")
    output = folder / "image"
    commands = [("check", ()), ("build", ("-o", output)), ("test", ()), ("test", only_left)]

    def relock():
        lock.write_bytes(run(folder, driver, "lock"))

    def invoke(command, *args, cached=True, flags=both, **kwargs):
        trace.write_text("")
        cache = ("--cache-dir", "cache") if cached else ()
        data = project(folder, command, *args, *flags, *cache, driver=driver, host=host, **kwargs)
        assert data["locked"] and data["target"] == host
        assert data["checks"] == dict(mustUse=both[0] in flags, strictBorrows=both[1] in flags,
                                      verified=data["ok"] or data["stage"] == "test")
        return data

    relock()
    original = {path: path.read_text() for path in (left, right, main, manifest, lock)}
    assert [line.split()[1] for line in original[lock].splitlines()] == ["Oil.pack", *paths]
    direct = json.loads(run(folder, *compiler, "check", "--json", *both, *paths))
    run(folder, *compiler, "build", *both, *paths, "-o", "direct")
    for command, args in commands:
        for warm in (False, True):
            data = invoke(command, *args)
            assert data["cache"]["hit"] is warm
            calls = trace.read_text().splitlines()
            if warm:
                assert not calls
            else:
                expected = [" ".join(["check", "--json", *both, *paths])]
                if command != "check":
                    expected.append(" ".join(["build", *both, *paths]))
                assert calls[2:] == expected, calls
            if command == "test":
                rows = data["suite"]["tests"]
                assert [r["name"] for r in rows] == (["test_left"] if args else
                                                     ["test_left", "test_right", "test_pair"])
                for row, path in zip(rows, paths):
                    assert row["file"] == path and row["byte"] == original[folder / path].index(row["name"])
                if args:
                    assert data["cache"]["runner"]["hit"] is warm
                    left_key = data["cache"]["runner"]["key"]
                else:
                    before = data
            else:
                assert data["check"] == direct
            if command == "build":
                assert output.read_bytes() == (folder / "direct").read_bytes()
                assert run(folder, *runner, output) == b"22\n42\n"
                output.unlink()
    assert all(path.read_text() == text for path, text in original.items())
    assert invoke("test", cached=False)["suite"] == before["suite"]
    policy_keys = {left_key}
    for flag in both:
        entry = invoke("test", *only_left, flags=(flag,))["cache"]["runner"]
        assert not entry["hit"] and entry["key"] not in policy_keys
        policy_keys.add(entry["key"])
    for name in ("test_hidden", "test_local"):
        bad = invoke("test", "--only", name, status=1, stage="discover")
        assert "cache" not in bad and name in bad["message"]
    (folder / "before").write_text(json.dumps(before))
    guard = ("--baseline", "before")
    assert invoke("test", *guard)["baseline"]["required"] == 3
    left.write_text(original[left].replace("fn test_left", "private fn test_left"))
    relock()
    lost = invoke("test", *guard, status=1, stage="baseline")
    assert lost["baseline"]["missing"] == [{"file": paths[0], "name": "test_left"}]
    left.write_text(original[left])
    relock()

    # Moving the last retained declaration across a file boundary leaves
    # its concatenated bytes unchanged. The runner key must still change.
    first = invoke("test", *only_pair)["cache"]["runner"]
    right.write_text(original[right] + pair)
    main.write_text(original[main].replace(pair, ""))
    relock()
    moved = invoke("test", *only_pair)
    assert moved["suite"]["tests"][0]["file"] == paths[1]
    assert not moved["cache"]["runner"]["hit"] and moved["cache"]["runner"]["key"] != first["key"]
    main.write_text(original[main])
    right.write_text(original[right].replace("-> T { b }", "-> T { a }"))
    assert "Oil.lock mismatch" in invoke("test", *only_left, status=2, stage="pack")["message"]
    relock()
    # Only the right module's generic helper changed. The left runner
    # remains reusable, while the pair must be rebuilt and now fails.
    edited = invoke("test", *only_left)
    assert not edited["cache"]["hit"] and edited["cache"]["runner"] == dict(key=left_key, hit=True)
    failed = invoke("test", *only_pair, status=1)
    assert not failed["cache"]["runner"]["hit"] and failed["cache"]["runner"]["key"] != first["key"]
    assert failed["suite"] == invoke("test", *only_pair, cached=False, status=1)["suite"]
    right.write_text(original[right])

    # A cross-file reference or a policy violation in an unselected
    # dependency must fail before even the warm left runner can be used.
    for path, body, marker in [
        (main, "fn illegal()->u64{adjust(1)}", "adjust"),
        (right, "private fn unused()->unit{let lost=ok(7);}", "lost"),
        (right, "private fn unused(s:slice)->result needs{native}{borrow v=s;slice_put(s,0,1)}", "slice_put"),
    ]:
        path.write_text(original[path] + body)
        relock()
        expected = json.loads(run(folder, *compiler, "check", "--json", *both, *paths, status=2))
        issue, = expected["diagnostics"]
        assert issue["file"] == f"src/{path.name}" and issue["byte"] == path.read_text().index(marker)
        for command, args in commands:
            bad = invoke(command, *args, status=2, stage="check")
            assert bad["check"] == expected and not bad["cache"]["hit"] and "runner" not in bad["cache"]
            assert "build " not in trace.read_text() and "suite" not in bad and not output.exists()
        path.write_text(original[path])

    # All imports must be declared and local, even when the old lock
    # and cached test runner are still available.
    relock()
    (folder / "alias").symlink_to("src")
    for change, message in [
        (contents.replace("dep lib\n", ""), "unreachable package"),
        (contents.replace("source src/right.oil\n", ""), "unlisted import"),
        (contents.replace("src/left.oil", "../left.oil"), "invalid source path"),
        (contents.replace("src/left.oil", "/src/left.oil"), "invalid source path"),
        (contents.replace("src/left.oil", "alias/left.oil"), "symlink in path"),
    ]:
        manifest.write_text(change)
        bad = invoke("test", *only_left, status=2, stage="pack")
        assert message in bad["message"] and "cache" not in bad and not trace.read_text(), bad
    # Move the dependency into the root package without changing a byte
    # of source or the resolved path order.
    manifest.write_text(contents.replace("dep lib\n", "").replace("package lib\n", ""))
    relock()
    assert lock.read_text().splitlines()[1:] == original[lock].splitlines()[1:]
    regrouped = invoke("test", *only_left)["cache"]
    assert not regrouped["hit"] and not regrouped["runner"]["hit"] and regrouped["runner"]["key"] != left_key
    manifest.write_text(contents)
    main.write_text("use left; use right;\n" + pair)
    relock()
    library = invoke("test", *only_pair)
    assert library["suite"]["passed"] == 1 and not library["cache"]["runner"]["hit"]
    assert trace.read_text().splitlines()[-1] == " ".join(["build", *both, *paths, ".suite.oil"])
    print(f"Verified locked private helpers, file-scoped runner dependencies and strict checks on {host}")


def graph_edits(host, runner):
    # Replay the first request on each snapshot. The compiler trace
    # distinguishes a runner hit from a rebuilt image with identical bytes.
    root = TMP / f"graph {host}"
    driver, compiler, _, trace = mode_driver(root, host, runner)
    folder = shutil.copytree(EXAMPLE, root / "project")
    vendor, receipt, main = (folder / path for path in PATHS)
    vendor.write_text(vendor.read_text() + "fn spare()->u64{0}\n")
    receipt.write_text("const PACK_SIZE:u64=4;\n" + receipt.read_text())
    main.write_text(main.read_text().replace("fn main", "const WANT:u64[0..=20]=PACK_SIZE*2;\nfn main")
                    .replace("order(20, 8)", "order(20, WANT)"))
    entries = folder / "cache/oproject-v1"
    options = ("--cache-dir", "cache")
    paths = " ".join(PATHS)
    helpers = root / "helper-builds"

    def edit(path, old, new):
        source = path.read_text()
        assert source.count(old) == 1
        path.write_text(source.replace(old, new))

    def pair(command, *args, status=0, stage=None):
        kwargs = dict(driver=driver, host=host, status=status, stage=stage)
        clean = project(folder, command, *args, **kwargs)
        if command == "build" and not status:
            image = (folder / "out").read_bytes()
            (folder / "out").unlink()
        trace.write_text("")
        helpers.write_text("")
        cold = not (entries / "helpers").exists()
        actual = project(folder, command, *args, *options, **kwargs)
        if command == "test":
            assert helpers.read_text().splitlines() == (["opack", "suite"] if cold else [])
        cache = actual.pop("cache")
        assert actual == clean and not cache["hit"], (actual, clean, cache)
        if stage == "check":
            assert "runner" not in cache and not (entries / cache["key"]).exists()
        if command == "build":
            if not status:
                assert (folder / "out").read_bytes() == image
                (folder / "out").unlink()
            assert not (folder / "out").exists()
        return actual, trace.read_text().splitlines()

    def snapshot(*flags, failed=(), reuse=False, rejected=False, fallback=False):
        (folder / "Oil.lock").write_bytes(run(folder, driver, "lock"))
        status = 2 if rejected else 0
        stage = "check" if rejected else None
        report, calls = pair("test", *flags, status=status or int(bool(failed)), stage=stage)
        checks = [" ".join(["check", "--json", *flags, "../probe.oil"])] * len(flags)
        checks.append(" ".join(["check", "--json", *flags, paths]))
        if not rejected:
            assert [t["name"] for t in report["suite"]["tests"] if not t["ok"]] == list(failed)
            if not reuse:
                checks.append(" ".join(["build", *flags, paths if fallback else ".focused.oil"]))
        assert checks == calls, (checks, calls)
        check, _ = pair("check", *flags, status=status, stage=stage)
        assert check["check"] == json.loads(run(folder, *compiler, "check", "--json", *flags, *PATHS,
                                               status=status))
        build, _ = pair("build", "-o", "out", *flags, status=status, stage=stage)
        assert build["check"] == check["check"]
        if rejected:
            assert report["check"] == check["check"]

    snapshot()
    _, calls = pair("test", "--unlocked")
    assert calls == [f"check --json {paths}", "build .focused.oil"]
    edit(vendor, "spare()->u64{0}", "spare()->u64{17}")
    snapshot(reuse=True)
    edit(vendor, "spare()->u64", "spare(n:u64)->u64")
    snapshot(reuse=True)
    # Policies partition the compiled runner even for identical Oil code.
    for flags in [("--must-use",), ("--strict-borrows",), ("--must-use", "--strict-borrows")]:
        snapshot(*flags)
    edit(vendor, "{17}", "{missing()}")
    snapshot(rejected=True)
    edit(vendor, "{missing()}", "{n}")
    edit(vendor, "wrap_sub(stock, requested)", "wrap_add(stock, requested)")
    snapshot(failed=("test_exact_stock", "test_remaining"))
    edit(vendor, "stock: u64, requested: u64", "requested: u64, stock: u64")
    snapshot(failed=("test_exact_stock", "test_shortfall", "test_remaining"))
    edit(vendor, "requested: u64, stock: u64", "stock: u64, requested: u64")
    edit(vendor, "wrap_add(stock, requested)", "wrap_sub(stock, requested)")
    snapshot(reuse=True)
    edit(receipt, "PACK_SIZE:u64=4", "PACK_SIZE:u64=5")
    snapshot(failed=("test_remaining",))
    edit(receipt, "PACK_SIZE:u64=5", "PACK_SIZE:u64=11")
    snapshot(rejected=True)
    edit(receipt, "PACK_SIZE:u64=11", "PACK_SIZE:u64=4")
    edit(main, "fn test_remaining", "\n\nfn test_remaining")
    snapshot(reuse=True)
    main.write_text(main.read_text() + "fn test_added()->bool{false}\n")
    snapshot(failed=("test_added",))
    edit(main, "test_added()", "test_renamed()")
    snapshot(failed=("test_renamed",))
    edit(main, "test_renamed()", "test_renamed(x:u64)")
    snapshot(failed=("test_renamed",), fallback=True)
    edit(main, "fn test_renamed(x:u64)->bool{false}", "// removed")
    snapshot(reuse=True)

    # Neither helper may execute before its private copy passes the
    # digest comparison, even on an otherwise unchanged test snapshot.
    def rebuild_helpers(hit):
        helpers.write_text("")
        data = project(folder, "test", *options, driver=driver, host=host)
        assert data["cache"]["hit"] is hit and data["suite"]["passed"] == 3
        assert helpers.read_text().splitlines() == ["opack", "suite"]

    for name in ("opack", "suite", "helpers"):
        part = entries / name
        good = part.read_bytes()
        part.write_bytes(b"#!/bin/sh\nexit 32\n")
        rebuild_helpers(True)
        assert part.read_bytes() == good
    for name in ("opack/imports.oil", "oproject/suite.oil"):
        source = root / "tools" / name
        source.write_bytes(source.read_bytes() + b"\n// input changed\n")
        rebuild_helpers(False)
    (entries / "opack").unlink()
    (entries / "opack").symlink_to(entries / "suite")
    project(folder, "test", *options, driver=driver, host=host, stage="cache", status=2)
    print(f"Verified clean and cached checks, images and full test runner reuse across edits on {host}")


def build_key(folder, paths, entries, host, target, flags=(), locked=True):
    # Reconstruct the exact bytes independently of the driver's snapshot.
    manifest = hashlib.sha256((folder / "Oil.pack").read_bytes()).hexdigest()
    key = hashlib.sha256(f"{manifest}  Oil.pack\n".encode())
    for path in paths:
        key.update(path.encode() + b"\0" + (folder / path).read_bytes() + b"\0")
    key.update(b"\0")
    for value in ("oproject-v1", host, target, str(locked).lower(), *flags, "build"):
        key.update(value.encode() + b"\n")
    key.update((entries / "pack-hashes").read_bytes())
    return key.hexdigest()


def build_edits(host, runner):
    root = TMP / f"build edits {host}"
    driver, compiler, wrapper, trace = mode_driver(root, host, runner)
    helpers = root / "helper-builds"
    folder = root / "project"
    folder.mkdir()
    (folder / "Oil.pack").write_text("root app\npackage app\ndep middle\nsource main.oil\nsource empty.oil\n"
                                     "package middle\ndep base\nsource mid.oil\npackage base\nsource leaf.oil\n")
    (folder / "empty.oil").write_bytes(b"")
    leaf = folder / "leaf.oil"
    leaf.write_text("const VALUE:u64=2;\n")
    (folder / "mid.oil").write_text("use leaf;\nfn read_value()->u64{VALUE}\n")
    main = folder / "main.oil"
    main.write_text("use mid;\nfn main()->unit needs{stdout}{print(read_value())}\nfn test_value()->bool{true}\n")
    image = folder / "output"
    lock = folder / "Oil.lock"
    cache = root / "cache & \\ \n"
    entries = cache / "oproject-v1"
    paths = ["leaf.oil", "mid.oil", "main.oil", "empty.oil"]
    options = ("--cache-dir", cache)
    calls = ["check --json " + " ".join(paths), "build " + " ".join(paths)]

    def build(*args, **kwargs):
        trace.write_text("")
        helpers.write_text("")
        return project(folder, "build", "-o", image, *args, driver=driver, host=host, **kwargs)

    def pair(expected, cold=False):
        lock.write_bytes(run(folder, driver, "lock"))
        clean = build()
        reference = image.read_bytes()
        image.unlink()
        run(folder, *compiler, "build", *paths, "-o", image)
        assert image.read_bytes() == reference
        image.unlink()
        for warm in (False, True):
            actual = build(*options)
            info = actual.pop("cache")
            assert info == dict(key=build_key(folder, paths, entries, host, host), hit=warm)
            assert actual == clean
            assert helpers.read_text().splitlines() == (["opack"] if cold and not warm else [])
            assert trace.read_text().splitlines() == ([] if warm else calls)
            assert image.read_bytes() == reference and run(folder, *runner, image) == expected
            image.unlink()
        return clean

    first = pair(b"2\n", cold=True)
    original = entries / build_key(folder, paths, entries, host, host)
    leaf.write_text("const VALUE:u64=3;\n")
    stale = build(*options, status=2, stage="pack")
    assert "Oil.lock mismatch: leaf.oil" in stale["message"] and "cache" not in stale
    assert not helpers.read_text() and not trace.read_text() and not image.exists()
    changed = pair(b"3\n")
    assert first["check"] == changed["check"] and first["artifact"] != changed["artifact"]
    # A complete entry with the same check report but the old constant
    # must fail verification under the edited snapshot's key.
    current = entries / build_key(folder, paths, entries, host, host)
    good = current.read_bytes()
    current.write_bytes(original.read_bytes())
    repaired = build(*options)
    assert repaired.pop("cache") == dict(key=current.name, hit=False) and repaired == changed
    assert trace.read_text().splitlines() == calls and not helpers.read_text()
    assert current.read_bytes() == good and run(folder, *runner, image) == b"3\n"
    image.unlink()
    main.write_text(main.read_text().replace("test_value", "test_renamed"))
    pair(b"3\n")
    # Preserve literal suffix text, backslashes and trailing newlines in
    # source. Lock policy still partitions otherwise identical snapshots.
    main.write_bytes(main.read_bytes() + b"// oproject-v1\\n%s\n// build\n\n")
    pair(b"3\n")
    for hit in (False, True):
        info = build(*options, "--unlocked")["cache"]
        assert info == dict(key=build_key(folder, paths, entries, host, host, locked=False), hit=hit)
        assert not helpers.read_text() and trace.read_text().splitlines() == ([] if hit else calls)
        image.unlink()

    # Missing or damaged helpers must rebuild before executing opack.
    # Rebuilding identical bytes still permits the same project hit.
    for part in (entries / "opack", entries / "pack-hashes"):
        good = part.read_bytes()
        for missing in (True, False):
            if missing:
                part.unlink()
            else:
                part.write_bytes(b"#!/bin/sh\nexit 32\n")
            assert build(*options)["cache"]["hit"] and not trace.read_text()
            assert helpers.read_text() == "opack\n" and part.read_bytes() == good
            image.unlink()
    (entries / "opack").chmod(0o600)
    assert build(*options)["cache"]["hit"] and helpers.read_text() == "opack\n"
    assert os.access(entries / "opack", os.X_OK) and not trace.read_text()
    image.unlink()
    # The suite is not an input to a build. Even a missing suite source
    # must leave build reuse intact.
    (root / "tools/oproject/suite.oil").unlink()
    assert build(*options)["cache"]["hit"] and not helpers.read_text()
    image.unlink()
    for source in (root / "tools/opack/imports.oil", root / "tools/opack/build.sh", wrapper,
                   root / "tools/oproject/oproject", root / "tools/oproject/cache.sh"):
        comment = "//" if source.suffix == ".oil" else "#"
        source.write_text(source.read_text() + f"\n{comment} edited\n")
        pair(b"3\n", cold=True)

    # A symlinked packager may resolve a different compiler. Even when
    # both produce identical helpers, the key must cover both seeds.
    pack = root / "tools/opack"
    other = root / "other"
    (other / "tools").mkdir(parents=True)
    pack.rename(other / "tools/opack")
    pack.symlink_to(other / "tools/opack")
    for name in ("lib", "targets"):
        (other / name).symlink_to(root / name)
    (other / "seeds").mkdir()
    alternate = other / "seeds" / wrapper.name
    shutil.copy(wrapper, alternate)
    pair(b"3\n", cold=True)
    alternate.write_text(alternate.read_text() + "# alternate packager seed\n")
    pair(b"3\n", cold=True)

    # Simulate a successful helper that stopped short. The suffix must
    # never complete the last source or create the required empty path.
    snapshot = run(folder, entries / "opack", "snapshot-locked", ".", "--manifest-digest")
    assert snapshot.endswith(b"empty.oil\0\0\0")
    script = pack / "build.sh"
    original = script.read_bytes()
    stub = root / "short"
    stub.write_text(f"#!/bin/sh\ncat {shlex.quote(str(root / 'partial'))}\n")
    stub.chmod(0o755)
    script.write_text(f'#!/bin/sh\ncp {shlex.quote(str(stub))} "$1"\n')
    for missing, message in ((1, "incomplete snapshot"), (2, "incomplete source")):
        (root / "partial").write_bytes(snapshot[:-missing])
        bad = build(*options, status=2, stage="pack")
        assert bad["message"] == message and not bad["cache"]["hit"]
        assert not (entries / bad["cache"]["key"]).exists() and not trace.read_text() and not image.exists()
    script.write_bytes(original)

    leaf.write_text("const VALUE:u64=missing;\n")
    lock.write_bytes(run(folder, driver, "lock"))
    clean = build(status=2, stage="check")
    cold = root / "rejected"
    bad = build("--cache-dir", cold, status=2, stage="check")
    assert not bad.pop("cache")["hit"] and bad == clean
    assert not list((cold / "oproject-v1").iterdir()) and not image.exists()
    for _ in range(2):
        bad = build(*options, status=2, stage="check")
        info = bad.pop("cache")
        assert bad == clean and not info["hit"] and not image.exists()
        assert not (entries / info["key"]).exists() and not helpers.read_text()
        assert trace.read_text().splitlines() == calls[:1]
    (entries / "opack").unlink()
    (entries / "opack").symlink_to(entries / "pack-hashes")
    build(*options, status=2, stage="cache")
    assert not image.exists() and not trace.read_text()
    print(f"Verified build helper integrity, transitive invalidation and rejected edits on {host}")


def transitive_edits(host, runner):
    root = TMP / f"transitive {host}"
    driver, _, _, trace = mode_driver(root, host, runner)
    folder = root / "project"
    folder.mkdir()
    manifest = folder / "Oil.pack"
    manifest.write_text("root app\npackage app\ndep middle\nsource main.oil\n"
                        "package middle\ndep base\nsource bridge.oil\n"
                        "package base\nsource route.oil\nsource left.oil\nsource right.oil\n")
    (folder / "main.oil").write_text("use bridge;\nfn main()->unit{}\nfn test_main()->bool{bridge(2,7)==2}\n")
    (folder / "bridge.oil").write_text("use route;\nfn bridge(x:u64,y:u64)->u64{pick(x,y)}\n")
    route = folder / "route.oil"
    route.write_text("use left; use right;\nfn pick(x:u64,y:u64)->u64{left(x,y)}\n"
                     "fn test_route()->bool{pick(4,4)==4}\n")
    left, right = folder / "left.oil", folder / "right.oil"
    for path in (left, right):
        path.write_text(f"fn {path.stem}(a:u64,b:u64)->u64{{a}}\n"
                        f"fn test_{path.stem}()->bool{{{path.stem}(3,8)==3}}\n")
    lock = folder / "Oil.lock"
    baseline = folder / "before"
    cache = ("--cache-dir", "cache")
    full = ("--baseline", baseline)
    only = ("--only", "test_main", "--only", "test_route")

    def test(*args, **kwargs):
        trace.write_text("")
        return project(folder, "test", *args, driver=driver, host=host, **kwargs)

    def snapshot(*failed, order=("left", "right"), reuse_full=False, reuse_only=False):
        if lock.exists():
            for args in (full, only):
                stale = test(*args, *cache, status=2, stage="pack")
                assert "Oil.lock mismatch" in stale["message"] and "cache" not in stale
                assert not trace.read_text()
        lock.write_bytes(run(folder, driver, "lock"))
        paths = [f"{name}.oil" for name in (*order, "route", "bridge", "main")]
        assert [line.split()[1] for line in lock.read_text().splitlines()] == ["Oil.pack", *paths]
        if not baseline.exists():
            baseline.write_text(json.dumps(test()))
        for args, names, reuse in ((full, (*order, "route", "main"), reuse_full),
                                   (only, ("route", "main"), reuse_only)):
            status = int(any(name in failed for name in names))
            clean = test(*args, status=status)
            if args == full:
                assert clean["baseline"] == dict(ok=True, required=4, discovered=4, missing=[], added=[])
            rows = clean["suite"]["tests"]
            assert [(r["file"], r["name"], r["ok"]) for r in rows] == [
                (f"{name}.oil", f"test_{name}", name not in failed) for name in names
            ], rows
            for row in rows:
                assert row["byte"] == (folder / row["file"]).read_bytes().index(row["name"].encode())
            calls = ["check --json " + " ".join(paths)]
            if not reuse:
                calls.append("build .focused.oil")
            for warm in (False, True):
                actual = test(*args, *cache, status=status)
                info = actual.pop("cache")
                assert actual == clean and info["hit"] is warm, (actual, clean, info)
                assert trace.read_text().splitlines() == ([] if warm else calls), (info, trace.read_text())
                if args == only:
                    assert info["runner"]["hit"] is (warm or reuse)

    snapshot()
    # Swapping just the leaf's parameter names makes the unchanged body
    # return the second argument to callers three levels up.
    original = left.read_text()
    left.write_text(original.replace("a:u64,b:u64", "b:u64,a:u64"))
    snapshot("left", "main")
    route.write_text(route.read_text().replace("left(x,y)", "right(x,y)"))
    snapshot("left")
    # The former dependency still owns a test in the full suite.
    left.write_text(original)
    snapshot(reuse_only=True)
    right.write_text(right.read_text().replace("{a}", "{b}"))
    snapshot("right", "main")

    # Swap only the import edges. The focused source bytes are unchanged,
    # but the ordered paths change. A repeated edge then shifts the route
    # test's location without changing either runner or duplicating tests.
    swapped = ("right", "left")
    route.write_text(route.read_text().replace("use left; use right;", "use right; use left;"))
    snapshot("right", "main", order=swapped)
    route.write_text("use right;\n" + route.read_text())
    snapshot("right", "main", order=swapped, reuse_full=True, reuse_only=True)
    # Make base a direct dependency too. Its tests must still run once.
    manifest.write_text(manifest.read_text().replace("dep middle", "dep base\ndep middle"))
    snapshot("right", "main", order=swapped)

    # Breaking the old leaf's signature must stop even the focused run
    # before it can reuse the otherwise unchanged runner.
    left.write_text(original.replace("a:u64,b:u64", "a:u64"))
    lock.write_bytes(run(folder, driver, "lock"))
    for args in (full, only):
        clean = test(*args, status=2, stage="check")
        bad = test(*args, *cache, status=2, stage="check")
        info = bad.pop("cache")
        assert bad == clean and not info["hit"] and "runner" not in info and "suite" not in bad
        assert "build " not in trace.read_text() and not (folder / "cache/oproject-v1" / info["key"]).exists()
        assert bad["check"]["diagnostics"][0]["file"] == "left.oil"
    print(f"Verified full and focused test identities across transitive calls and import changes on {host}")


def modes(host, runner):
    root = TMP / f"checks {host}"
    driver, compiler, wrapper, trace = mode_driver(root, host, runner)
    folder = shutil.copytree(EXAMPLE, root / "project")
    must, loans, checked = "--must-use", "--strict-borrows", "--checked"
    both = (must, loans)
    cache = ("--cache-dir", "cache")
    only = ("--only", "test_remaining")
    entries = folder / "cache/oproject-v1"
    image = folder / "output"
    paths = " ".join(PATHS)

    def invoke(command, *args, **kwargs):
        trace.write_text("")
        data = project(folder, command, *args, driver=driver, host=host, **kwargs)
        if checked in args:
            assert data["checks"] == dict(mustUse=True, strictBorrows=True, checked=True,
                                          verified=data["ok"] or data["stage"] == "test"), data
        elif must in args or loans in args:
            verified = data["ok"] or data["stage"] == "test"
            assert data["checks"] == dict(mustUse=must in args, strictBorrows=loans in args,
                                          verified=verified), data
        else:
            assert "checks" not in data
        return data

    # Distinct keys even for identical programs, images and check reports.
    # Changing flag order, --json or the test deadline must preserve hits.
    commands = [("check", ()), ("test", ()), ("test", only)]
    for target in filter(None, (HOST, OTHER)):
        commands.append(("build", ("-o", image, "--target", target)))
    keys = set()
    reports = {}
    for flags in ((), (must,), (loans,), both, (checked,)):
        expected = json.loads(run(folder, *compiler, "check", "--json", *flags, *PATHS))
        for command, args in commands:
            fresh = invoke(command, *args, *flags)
            if command == "build":
                image.unlink()
            for warm in (False, True):
                options = [*reversed(flags), "--json"] if warm else flags
                timeout = ["--timeout", "5"] if warm and command == "test" else []
                data = invoke(command, *options, *cache, *args, *timeout)
                info = data["cache"]
                assert data == dict(fresh, cache=info)
                assert info["hit"] is warm
                if args == only:
                    assert info["runner"]["hit"] is warm
                if warm:
                    assert info["key"] == cold["key"]
                    if args == only:
                        assert info["runner"]["key"] == cold["runner"]["key"]
                    assert not trace.read_text()
                else:
                    cold = info
                    records = [info, info["runner"]] if args == only else [info]
                    for entry in records:
                        assert entry["key"] not in keys
                        keys.add(entry["key"])
                    probes = 3 if checked in flags else len(flags)
                    calls = [" ".join(["check", "--json", *flags, "../probe.oil"])] * probes
                    calls.append(" ".join(["check", "--json", *flags, paths]))
                    if command != "check":
                        inputs = ".focused.oil" if command == "test" else paths
                        calls.append(" ".join(["build", *flags, inputs]))
                    assert trace.read_text().splitlines() == calls, data
                if command == "test":
                    assert data["suite"]["passed"] == (1 if args else 3)
                    if not args:
                        reports[flags] = data
                else:
                    assert data["check"] == expected and data["checkTarget"] == host
                if command == "build":
                    assert data["target"] == args[-1]
                    assert info["key"] == build_key(folder, PATHS, entries, host, args[-1], flags)
                    assert image.read_bytes() == (TMP / f"direct-{args[-1]}").read_bytes()
                    image.unlink()

    # Baselines may strengthen a policy and must reject silent downgrades,
    # even if a successful runner is already cached in the weaker mode.
    before = folder / "before"
    guard = ("--baseline", before)
    for flags, report in reports.items():
        before.write_text(json.dumps(report))
        guarded = invoke("test", checked, *guard, *cache)
        assert guarded["baseline"]["ok"] and guarded["cache"]["hit"]
        before.write_text(json.dumps(guarded))
        assert invoke("test", loans, checked, must, *guard, *cache) == guarded
        before.write_text(json.dumps(report))
        if checked in flags:
            bad = invoke("test", *both, *guard, *cache, status=2, stage="baseline")
            assert bad["cache"]["hit"] and checked in bad["message"] and "suite" not in bad
        else:
            assert invoke("test", *both, *guard, *cache)["baseline"]["ok"]
        for missing in flags:
            weaker = [flag for flag in flags if flag != missing]
            bad = invoke("test", *weaker, *guard, *cache, status=2, stage="baseline")
            assert bad["cache"]["hit"] and missing in bad["message"] and "suite" not in bad
    checks = reports[both]["checks"]
    for invalid in [None, {}, dict(checks, verified=False), dict(checks, mustUse=1),
                    dict(checks, mustUse=False, strictBorrows=False), dict(checks, extra=True),
                    dict(checks, checked=1), dict(checks, checked=False),
                    dict(checks, checked=True, mustUse=False), dict(checks, checked=True, strictBorrows=False)]:
        before.write_text(json.dumps(dict(reports[both], checks=invalid)))
        invoke("test", checked, *guard, *cache, status=2, stage="baseline")

    # A change outside the selected closure requires a new whole-project
    # check before the otherwise reusable runner can be looked up.
    vendor = folder / PATHS[0]
    source = vendor.read_text()
    for flag, other, body, token in [
        (must, (loans,), "fn discard()->unit{let lost=ok(7);}", "lost"),
        (loans, (must,), "fn change(s:slice)->result needs{native}{borrow v=s;slice_put(s,0,1)}", "slice_put"),
        (checked, both, "fn change(p:u64)->u64 needs{native}{borrow v=packed_slice(14,1);packed_set(p,0)}", "packed_set"),
    ]:
        vendor.write_text(source + body + "\n")
        stale = invoke("test", *both, *only, *cache, status=2, stage="pack")
        assert "cache" not in stale and not trace.read_text()
        (folder / "Oil.lock").write_bytes(run(folder, driver, "lock"))
        edited = invoke("test", *other, *only, *cache)
        assert not edited["cache"]["hit"] and edited["cache"]["runner"]["hit"]
        assert trace.read_text().splitlines()[-1] == f"check --json {' '.join(other)} {paths}"
        expected = json.loads(run(folder, *compiler, "check", "--json", flag, *PATHS, status=2))
        issue, = expected["diagnostics"]
        assert issue["file"] == PATHS[0] and issue["byte"] == vendor.read_bytes().index(token.encode())
        for command, args in commands:
            for flags in ([(checked,)] if flag == checked else [(flag,), both, (checked,)]):
                bad = invoke(command, *args, *cache, *flags, status=2, stage="check")
                assert bad["check"] == expected and "suite" not in bad and not image.exists()
                assert not bad["cache"]["hit"] and "runner" not in bad["cache"]
                assert not (entries / bad["cache"]["key"]).exists()
                assert "build " not in trace.read_text()

    # The diagnostic retry must check the generated program in the same
    # mode after main substitution changes an unselected caller's effects.
    vendor.write_text(source)
    main = folder / PATHS[-1]
    main.write_text("use receipt; fn main()->unit{} fn caller()->unit{main()} fn test_remaining()->bool{true}")
    bad = invoke("test", *both, "--unlocked", *only, *cache, status=2, stage="test-build", stderr=True)
    assert bad["check"]["diagnostics"][0]["code"] == "effect"
    assert trace.read_text().splitlines()[-2:] == [
        " ".join(["build", *both, paths]), " ".join(["check", "--json", *both, paths])], trace.read_text()
    assert not (entries / bad["cache"]["key"]).exists()
    main.write_text("fn test_remaining()->bool{false}")
    for warm in (False, True):
        failed = invoke("test", *both, "--unlocked", *cache, status=1)
        assert failed["cache"]["hit"] is warm and failed["suite"]["failed"] == 1

    # A compiler that silently drops one flag, returns an incomplete report
    # or claims a successful build without an image must fail closed.
    main.write_text((EXAMPLE / PATHS[-1]).read_text())
    (folder / "Oil.lock").write_bytes(run(folder, driver, "lock"))
    script = wrapper.read_text()
    dispatch = 'exec "${compiler[@]}" "$@"'
    # Simulate a successful project check with too little image space
    # left for the generated main. Both cold runs must take the ordinary
    # replacement path and store the whole runner on that snapshot.
    wrapper.write_text(script.replace(dispatch, '''
if [[ $1 == check ]]; then
    "${compiler[@]}" "$@" | sed 's/"imageBytes":[0-9]*/"imageBytes":8388609/'
    exit 0
fi
''' + dispatch))
    for args in ((), only):
        cold = invoke("test", *cache, *args)
        assert "runner" not in cold["cache"] and not cold["cache"]["hit"]
        assert trace.read_text().splitlines()[-1] == f"build {paths}"
        assert invoke("test", *cache, *args)["cache"]["hit"] and not trace.read_text()
    for flag in both:
        wrapper.write_text(script.replace(dispatch, f'''
args=()
for arg in "$@"; do
    if [[ $arg != {flag} ]]; then args+=("$arg"); fi
done
exec "${{compiler[@]}}" "${{args[@]}}"'''))
        rejected = invoke("check", *both, *cache, status=2, stage="check")
        assert flag in rejected["message"] and not (entries / rejected["cache"]["key"]).exists()
    wrapper.write_text(script.replace(dispatch, '''
args=()
for arg in "$@"; do
    if [[ $arg == --checked ]]; then args+=(--must-use --strict-borrows); else args+=("$arg"); fi
done
exec "${compiler[@]}" "${args[@]}"'''))
    rejected = invoke("check", checked, *cache, status=2, stage="check")
    assert checked in rejected["message"] and not (entries / rejected["cache"]["key"]).exists()
    for fault, stage in [
        ('''if [[ $1 == check && ${!#} != ../probe.oil ]]; then echo '{"ok":true}'; exit 0; fi''', "check"),
        ('''if [[ $output == */image ]]; then exit 0; fi''', "build"),
    ]:
        wrapper.write_text(script.replace(dispatch, fault + "\n" + dispatch))
        bad = invoke("build", "-o", image, *both, *cache, status=2, stage=stage)
        assert not (entries / bad["cache"]["key"]).exists() and not image.exists()
    print(f"Verified compiler modes, baseline enforcement and both caches with {host} Oil"
          + (" under QEMU" if runner else ""))


def compiler_identity(folder):
    # A temporary seed wrapper supplies a test runner whose result we can
    # change independently of the Oil inputs, even on a compilation hit.
    root = TMP / "toolchain"
    tools = root / "tools"
    shutil.copytree(DRIVER.parent, tools / "oproject")
    (root / "lib").symlink_to(ROOT / "lib")
    for tool in ("opack", "oindex"):
        (tools / tool).symlink_to(ROOT / "tools" / tool)
    wrapper = root / "seeds" / SEED.name
    wrapper.parent.mkdir()
    stream = folder / "stream"
    marker = folder / "ran"
    trace = folder / "seed calls"
    log = shlex.quote(str(trace))
    checksum = "shasum -a 256" if HOST == "macos-arm64" else "sha256sum"
    wrapper.write_text(f'''#!/usr/bin/env bash
set -eu
if [[ $1 == check ]]; then echo "$*" >> {log}; fi
if [[ $1 == build && ${{!#}} == */tests ]]; then
    echo "build $2" >> {log}
    cat > "${{!#}}" <<'RUNNER'
#!/usr/bin/env bash
: > {shlex.quote(str(marker))}
echo run >> {log}
cat {shlex.quote(str(stream))}
RUNNER
    chmod +x "${{!#}}"
elif [[ $1 == build && ${{!#}} == */suite ]]; then
    {shlex.quote(str(SEED))} "$@"
    hash=$({checksum} < "${{!#}}")
    image={shlex.quote(str(root))}/${{hash%% *}}
    mv "${{!#}}" "$image"
    printf '#!/usr/bin/env bash\\necho "$1" >> %q\\nexec %q "$@"\\n' {log} "$image" > "${{!#}}"
    chmod +x "${{!#}}"
else
    exec {shlex.quote(str(SEED))} "$@"
fi
''')
    wrapper.chmod(0o755)

    def test(status=0):
        return project(folder, "test", "--cache-dir", "cache",
                       driver=tools / "oproject/oproject", status=status)

    stream.write_bytes(b"111")
    first = test()
    assert not first["cache"]["hit"] and first["suite"]["passed"] == 3 and marker.exists()
    # Trace the actual suite helper, seed and runner. A guarded request
    # needs only one discovery and one results call, even on a miss.
    check = "check --json " + " ".join(PATHS)
    before = folder / "before"
    before.write_text(json.dumps(first))

    def guarded(expected, *args, status=0, stage="test"):
        trace.write_text("")
        data = project(folder, "test", *args, "--baseline", before,
                       driver=tools / "oproject/oproject", status=status, stage=stage)
        assert trace.read_text().splitlines() == expected, (data, trace.read_text())
        return data

    clean = guarded(["prepare", check, "build " + PATHS[0], "run", "results"])
    cached = guarded(["graph", check, "build .focused.oil", "run", "results"], "--cache-dir", "cold")
    assert cached.pop("cache") == first["cache"]
    assert cached == clean and clean["suite"] == first["suite"]
    marker.unlink()
    # A rejected candidate must never start even an already cached runner.
    for cache, hit in (("other", False), ("cache", True)):
        for contents, status in (("", 2), (json.dumps(first).replace("test_remaining", "test_lost"), 1)):
            before.write_text(contents)
            data = guarded(["graph"], "--cache-dir", cache, stage="baseline", status=status)
            assert data["cache"]["hit"] is hit and "suite" not in data and not marker.exists()
    before.write_text(json.dumps(first))
    stream.write_bytes(b"010")
    warm = guarded(["graph", "run", "results"], "--cache-dir", "cache", status=1)
    assert warm["cache"] == dict(first["cache"], hit=True) and warm["baseline"] == clean["baseline"]
    assert warm["suite"]["failed"] == 2 and marker.exists()
    marker.unlink()
    assert test(status=1)["suite"] == warm["suite"] and marker.exists()
    stream.write_bytes(b"111")
    wrapper.write_text(wrapper.read_text() + "# new seed identity\n")
    second = test()
    assert not second["cache"]["hit"] and first["cache"]["key"] != second["cache"]["key"]
    suite = tools / "oproject/suite.oil"
    suite.write_text(suite.read_text().replace("fn main()->unit needs{stdout}", "fn main() -> unit needs{stdout}"))
    assert not test()["cache"]["hit"]

    # Count actual seed and runner invocations independently of the JSON.
    # Alter the runner's output without changing its key or executable.
    cold = [check, "build .focused.oil", "run"]

    def focus(expected, status=0, stage="test"):
        trace.write_text("")
        data = project(folder, "test", "--cache-dir", "cache", "--only", "test_remaining",
                       driver=tools / "oproject/oproject", status=status, stage=stage)
        calls = ["graph", *expected] + (["results"] if stage == "test" else [])
        assert trace.read_text().splitlines() == calls, data
        return data["cache"].get("runner")

    stream.write_bytes(b"1")
    first = focus(cold)
    assert focus(["run"]) == dict(first, hit=True)
    main = folder / PATHS[-1]
    main.write_text(main.read_text() + "fn unrelated()->bool{true}\n")
    (folder / "Oil.lock").write_bytes(run(folder, DRIVER, "lock"))
    stream.write_bytes(b"0")
    assert focus([check, "run"], status=1) == dict(first, hit=True)
    stream.write_bytes(b"1")
    assert focus(["run"]) == dict(first, hit=True)
    keys = {first["key"]}
    for path, change in [(wrapper, "# change seed\n"), (tools / "oproject/cache.sh", "# change driver\n"),
                         (suite, None)]:
        text = path.read_text()
        path.write_text(text + change if change else text.replace("fn main() -> unit needs", "fn main() -> unit  needs"))
        fresh = focus(cold)
        assert not fresh["hit"] and fresh["key"] not in keys
        keys.add(fresh["key"])
    main.write_text(main.read_text().replace("unrelated()->bool{true}", "unrelated()->bool{missing()}"))
    (folder / "Oil.lock").write_bytes(run(folder, DRIVER, "lock"))
    assert focus([check], status=2, stage="check") is None


assert b"Usage:" in run(TMP, DRIVER, "--help")
app = TMP / "stock counter $(false)"
example(shutil.copytree(EXAMPLE, app))
private_projects(HOST, [])
modes(HOST, [])
graph_edits(HOST, [])
transitive_edits(HOST, [])
build_edits(HOST, [])
if EMULATOR:
    private_projects(OTHER, [EMULATOR])
    modes(OTHER, [EMULATOR])
    graph_edits(OTHER, [EMULATOR])
    transitive_edits(OTHER, [EMULATOR])
    build_edits(OTHER, [EMULATOR])
rename(app)
errors(shutil.copytree(EXAMPLE, TMP / "errors"))
cases(TMP / "cases")
selection(shutil.copytree(EXAMPLE, TMP / "selection"))
print("Verified exact test selection, report identities and isolation from full runs")
incremental(shutil.copytree(EXAMPLE, TMP / "incremental"))
dependencies(TMP / "dependencies")
print("Verified focused runner reuse, fresh checks, transitive invalidation and image integrity")
baselines(shutil.copytree(EXAMPLE, TMP / "baselines"))
print("Verified successful test baselines, rejection of missing tests and invalid reports")
deadlines(TMP / "deadlines")
print("Verified cold and cached test deadlines, cancellation and child cleanup")
for verify in (caching, snapshot_directories, concurrent, compiler_identity):
    verify(shutil.copytree(EXAMPLE, TMP / verify.__name__))
print("Verified cache hits, invalidation, integrity checks, concurrent publication and fresh test execution")
targets = f"{HOST} and {OTHER}" if OTHER else HOST
print(f"Verified locked builds on {targets}, exclusive outputs, diagnostic locations, enum rename and pure tests")
if OTHER and not EMULATOR:
    print(f"Skipped {OTHER} execution and second-seed comparison (no emulator configured)")
