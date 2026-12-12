"""Exercise the public driver, source tools, seed and available test runners."""

from pathlib import Path
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time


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


def project(cwd, command, *args, status=0, stage=None, stderr=False, driver=DRIVER):
    raw = run(cwd, driver, command, *args, status=status, stderr=stderr)
    assert raw.count(b"\n") == 1, raw
    data = json.loads(raw)
    assert data["schema"] == "oil.project.v1" and data["command"] == command, data
    assert data["ok"] is (status == 0) and data["stage"] == (stage or command), data
    return data


def example(folder):
    original = {p: (folder / p).read_bytes() for p in [*PATHS, "Oil.pack", "Oil.lock"]}
    assert run(TMP, DRIVER, "lock", folder) == original["Oil.lock"]
    check = project(TMP, "check", "--json", folder, "--locked")
    assert check["check"] == json.loads(run(folder, SEED, "check", "--json", *PATHS))
    assert check["locked"] and check["checkTarget"] == HOST
    tests = project(folder, "test")["suite"]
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
        before = output.stat().st_ino
        project(TMP, "build", folder, "-o", output.name, "--target", target, status=2, stderr=True)
        assert output.stat().st_ino == before and output.read_bytes() == direct.read_bytes()
        if target == HOST or EMULATOR:
            runner = [] if target == HOST else [EMULATOR]
            assert run(TMP, *runner, output) == b"Remaining stock: 12\n"
            verify_runner(folder, target, runner, tests)
    for path, content in original.items():
        assert (folder / path).read_bytes() == content


def verify_runner(folder, target, runner, tests):
    work = TMP / f"runner-{target}"
    shutil.copytree(folder, work)
    helper = [*runner, TMP / target]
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
    assert json.loads(run(work, *helper, "report", *PATHS)) == tests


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
    for args in [("check", "--bad"), ("test", "--target", HOST), ("check", ".", "."),
                 ("build", "-o"), ("build", "-o", "--json"), ("build", "--target", "bsd"),
                 ("test", "--locked", "--unlocked"), ("check", "-o", "output"),
                 ("check", "--timeout", "1"), ("build", "-o", "new", "--timeout", "1"),
                 ("test", "--timeout"), ("test", "--timeout", "1", "--timeout", "2"),
                 ("check", "--cache-dir"), ("test", "--cache-dir", "--json"),
                 ("check", "--cache-dir", "a", "--cache-dir", "b")]:
        project(folder, *args, stage="usage", status=2)
    for value in ("", "0", "01", "-1", "1.5", "1s", "86401", "9" * 32):
        project(folder, "test", "--timeout", value, stage="usage", status=2)
    run(folder, DRIVER, "lock", "--cache-dir", "a", status=2, stderr=True)
    run(folder, DRIVER, "lock", "--timeout", "1", status=2, stderr=True)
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
    source.write_text("fn test_library()->bool{true}")
    assert project(folder, "test", "--unlocked")["suite"]["passed"] == 1
    for hit in (False, True):
        data = project(folder, "test", "--unlocked", "--cache-dir", "library")
        assert data["cache"]["hit"] is hit and data["suite"]["passed"] == 1
    source.write_text("fn main()->unit{undefined()} fn test_library()->bool{true}")
    assert project(folder, "test", "--unlocked", stage="check", status=2)["check"]["ok"] is False
    source.write_text("fn main()->unit{}")
    assert project(folder, "test", "--unlocked", status=1)["suite"]["diagnostics"][0]["code"] == "E082"
    source.write_text("fn test_x()->bool{")
    bad = project(folder, "test", "--unlocked", stage="discover", status=2)
    assert bad["index"]["error"]["code"] == "unclosed_body"
    source.write_bytes(b"fn main()->unit{}" + b" " * 2097152)
    assert project(folder, "check", "--unlocked")["ok"]
    limit = project(folder, "test", "--unlocked", stage="discover", status=2)
    assert limit["index"]["error"]["code"] == "source_limit"


def deadlines(folder):
    folder.mkdir()
    (folder / "Oil.pack").write_text("root demo\npackage demo\nsource demo.oil\n")
    (folder / "demo.oil").write_text("fn test_first()->bool{true}\n"
                                    "fn test_loop()->bool{while true {}; true}\n")
    (folder / "Oil.lock").write_bytes(run(folder, DRIVER, "lock"))
    for attempt in ("cold", "warm", "interrupt", "killed"):
        cancel = attempt in ("interrupt", "killed")
        seconds = "60" if cancel else "1"
        start = time.monotonic()
        # Keep the infinite runner contained even if a regression kills only its parent.
        proc = subprocess.Popen([DRIVER, "test", "--cache-dir", "cache", "--timeout", seconds],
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
    assert [p.name for p in (folder / "concurrent/oproject-v1").iterdir()] == [key]


def compiler_identity(folder):
    # A temporary seed wrapper supplies a test runner whose result we can
    # change independently of the Oil inputs, even on a compilation hit.
    root = TMP / "toolchain"
    tools = root / "tools"
    shutil.copytree(DRIVER.parent, tools / "oproject")
    for tool in ("opack", "oindex"):
        (tools / tool).symlink_to(ROOT / "tools" / tool)
    wrapper = root / "seeds" / SEED.name
    wrapper.parent.mkdir()
    stream = folder / "stream"
    wrapper.write_text(f'''#!/usr/bin/env bash
set -eu
if [[ $1 == build && ${{!#}} == */tests ]]; then
    cat > "${{!#}}" <<'RUNNER'
#!/usr/bin/env bash
cat {shlex.quote(str(stream))}
RUNNER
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
    assert not first["cache"]["hit"] and first["suite"]["passed"] == 3
    stream.write_bytes(b"010")
    warm = test(status=1)
    assert warm["cache"]["hit"] and warm["suite"]["failed"] == 2
    stream.write_bytes(b"111")
    wrapper.write_text(wrapper.read_text() + "# new seed identity\n")
    second = test()
    assert not second["cache"]["hit"] and first["cache"]["key"] != second["cache"]["key"]
    suite = tools / "oproject/suite.oil"
    suite.write_text(suite.read_text().replace("fn main()->unit needs{stdout}", "fn main() -> unit needs{stdout}"))
    assert not test()["cache"]["hit"]


assert b"Usage:" in run(TMP, DRIVER, "--help")
app = TMP / "stock counter $(false)"
example(shutil.copytree(EXAMPLE, app))
rename(app)
errors(shutil.copytree(EXAMPLE, TMP / "errors"))
cases(TMP / "cases")
deadlines(TMP / "deadlines")
print("Verified cold and cached test deadlines, cancellation and child cleanup")
for verify in (caching, concurrent, compiler_identity):
    verify(shutil.copytree(EXAMPLE, TMP / verify.__name__))
print("Verified cache hits, invalidation, integrity checks, concurrent publication and fresh test execution")
targets = f"{HOST} and {OTHER}" if OTHER else HOST
print(f"Verified locked builds on {targets}, exclusive outputs, diagnostic locations, enum rename and pure tests")
if OTHER and not EMULATOR:
    print(f"Skipped {OTHER} execution and second-seed comparison (no emulator configured)")
