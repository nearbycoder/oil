"""Exercise the public driver, source tools, seed and available test runners."""

from pathlib import Path
import json
import os
import shutil
import subprocess
import sys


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


def project(cwd, command, *args, status=0, stage=None, stderr=False):
    raw = run(cwd, DRIVER, command, *args, status=status, stderr=stderr)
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
                 ("test", "--locked", "--unlocked"), ("check", "-o", "output")]:
        project(folder, *args, stage="usage", status=2)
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
    assert (result["passed"], result["failed"]) == (1, 4)
    assert [t["diagnostic"]["code"] for t in result["tests"][:-1]] == ["E081"] + ["E080"] * 3
    assert result["tests"][-1]["ok"] and result["tests"][-1]["name"] == "test_true"
    source.write_text("fn test_library()->bool{true}")
    assert project(folder, "test", "--unlocked")["suite"]["passed"] == 1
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


assert b"Usage:" in run(TMP, DRIVER, "--help")
app = TMP / "stock counter $(false)"
example(shutil.copytree(EXAMPLE, app))
rename(app)
errors(shutil.copytree(EXAMPLE, TMP / "errors"))
cases(TMP / "cases")
targets = f"{HOST} and {OTHER}" if OTHER else HOST
print(f"Verified locked builds on {targets}, exclusive outputs, diagnostic locations, enum rename and pure tests")
if OTHER and not EMULATOR:
    print(f"Skipped {OTHER} execution and second-seed comparison (no emulator configured)")
