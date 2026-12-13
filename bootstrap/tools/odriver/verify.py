"""Exercise the installed binary with an empty PATH and a separate project."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(sys.argv[1]).resolve()
TARGET = sys.argv[2]
RUNNER = [shutil.which(sys.argv[3])] if len(sys.argv) == 4 else []
BASE = TMP / TARGET
DRIVER = BASE / "odriver"
SEED = ROOT / "seeds" / ("oil-" + TARGET)
STRICT = ["--must-use", "--strict-borrows"]
EMPTY = BASE / "empty"
EMPTY.mkdir()
ENV = {"PATH": str(EMPTY)}
if RUNNER and "LD_LIBRARY_PATH" in os.environ:
    ENV["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]


def run(*cmd, status=0, cwd=EMPTY, data=b""):
    result = subprocess.run(cmd, env=ENV, cwd=cwd, input=data,
                            capture_output=True, timeout=30)
    assert result.returncode == status, (cmd, result.returncode, result.stdout[:1000], result.stderr)
    if status == 0:
        assert not result.stderr, (cmd, result.stderr)
    return result


def driver(*args, **options):
    return run(*RUNNER, DRIVER, *args, **options)


def install(name):
    return Path(shutil.copytree(ROOT / "examples" / name, BASE / name))


def relock(root, paths):
    lock = b"".join(hashlib.sha256((root / path).read_bytes()).hexdigest().encode()
                    + b"  " + path.encode() + b"\n" for path in ["Oil.pack", *paths])
    assert driver("lock", root).stdout == lock
    (root / "Oil.lock").write_bytes(lock)


def suite(root, passed, failed=0):
    status = int(failed > 0)
    image = BASE / f"suite-{root.name}-{passed}-{failed}"
    assert not driver("test", root, "-o", image).stdout
    report = run(*RUNNER, image, status=status).stdout
    if not RUNNER:
        assert driver("test", root, status=status).stdout == report
    result = json.loads(report)
    assert result["schema"] == "oil.driver.tests.v1"
    assert (result["passed"], result["failed"], result["ok"]) == (passed, failed, not failed)
    assert len(result["tests"]) == passed + failed
    return {test["name"]: test["ok"] for test in result["tests"]}


def compare(root, expected):
    lock = (root / "Oil.lock").read_bytes()
    paths = [line[66:] for line in lock.decode().splitlines()[1:]]
    original = [(root / name).read_bytes() for name in paths]
    assert driver("lock", root).stdout == lock
    check = run(*RUNNER, SEED, "check", "--json", "--all", *STRICT, *paths, cwd=root)
    assert driver("check", root).stdout == check.stdout
    direct, app = BASE / f"direct-{root.name}", BASE / f"app-{root.name}"
    run(*RUNNER, SEED, "build", *STRICT, *paths, "-o", direct, cwd=root)
    assert not driver("build", root, "-o", app).stdout
    driver("build", root, "-o", app, status=2)
    assert app.read_bytes() == direct.read_bytes()
    assert run(*RUNNER, app).stdout == expected
    docs = run(TMP / "odoc", "--all", "--markdown", *paths, cwd=root)
    assert driver("doc", root).stdout == docs.stdout
    combined = bytearray()
    for path, source in zip(paths, original):
        text = run(TMP / "ofmt", data=source).stdout
        assert driver("format", root, path).stdout == text
        combined.extend(b"// " + path.encode() + b"\n" + text)
    assert driver("format", root).stdout == combined
    assert original == [(root / name).read_bytes() for name in paths]
    assert (root / "Oil.lock").read_bytes() == lock


def rejected(*args, messages):
    result = driver(*args, status=2)
    assert not result.stdout and all(m in result.stderr for m in messages), (args, result)


def lock_failures(project):
    vendor = project / "vendor/stock/order.oil"
    saved = vendor.read_bytes()
    vendor.write_bytes(saved + b"\n")
    target = BASE / "unpublished"
    for mode in ("check", "build", "test", "format", "doc"):
        args = ("-o", target) if mode in ("build", "test") else ()
        rejected(mode, project, *args, messages=[b"package stock", b"Oil.lock", b"vendor/stock/order.oil"])
        assert not target.exists()
    # An on-disk sibling is still undeclared. It cannot enter lock generation
    # or be selected for formatting. Never reread it from the compiler.
    hidden = vendor.with_name("extra.oil")
    hidden.write_bytes(b"fn extra() -> unit {}\n")
    vendor.write_bytes(b"use extra;\n" + saved)
    for mode in ("lock", "check", "test", "doc", "format"):
        rejected(mode, project, messages=[b"package stock", b"unlisted import", b"vendor/stock/extra.oil"])
    vendor.unlink()
    vendor.symlink_to(hidden)
    rejected("check", project, messages=[b"package stock", b"symlink"])
    vendor.unlink()
    rejected("check", project, messages=[b"package stock", b"missing file"])
    vendor.write_bytes(saved)
    rejected("format", project, "vendor/stock/extra.oil", messages=[b"package counter", b"unlisted source"])
    lock = project / "Oil.lock"
    content = lock.read_bytes()
    lock.unlink()
    rejected("check", project, messages=[b"package counter", b"Oil.lock"])
    lock.write_bytes(content + b"extra\n")
    rejected("doc", project, messages=[b"package counter", b"unexpected data"])
    lock.write_bytes(content)
    with (project / "Oil.pack").open("ab") as manifest:
        manifest.write(b"# changed\n")
    rejected("check", project, messages=[b"package counter", b"Oil.lock", b"Oil.pack"])


def test_cases(tiles):
    left, right, main = paths = ["src/left.oil", "src/right.oil", "src/main.oil"]
    for path in left, right:
        with (tiles / path).open("ab") as source:
            source.write(b"\nprivate fn test_local() -> bool { false }\n")
    with (tiles / main).open("ab") as source:
        source.write(b'\n// fn test_comment() -> bool { false }\n'
                     b'fn text() -> bytes { "fn test_string() -> bool { false }" }\n'
                     b'fn test_failure() -> bool { false }\n'
                     b'fn test_later() -> bool { true }\n')
    relock(tiles, paths)
    result = suite(tiles, 5, 1)
    assert result["test_later"] and not result["test_failure"]
    assert not result.keys() & {"test_local", "test_comment", "test_string"}
    with (tiles / main).open("ab") as source:
        source.write(b"fn unreachable_private() -> u64 { edge(0) }\n")
    relock(tiles, paths)
    for mode in ("check", "build", "test"):
        args = ("-o", BASE / "bad") if mode == "build" else ()
        error = json.loads(driver(mode, tiles, *args, status=2).stdout)["diagnostics"][0]
        assert error["file"] == main and error["code"] == "name", error
        assert not (BASE / "bad").exists()


def small_projects():
    root = BASE / "library with spaces"
    root.mkdir()
    (root / "Oil.pack").write_text("root lib\npackage lib\nsource tests.oil\n")
    source = root / "tests.oil"
    source.write_bytes(b"fn test_only() -> bool { true }\n")
    relock(root, [source.name])
    assert suite(root, 1) == {"test_only": True}
    for code, expected in [
        (b"private fn test_hidden() -> bool { true }", b"no project tests"),
        (b"fn test_param(x: u64) -> bool { x == 0 }", b"expected pure"),
        (b"fn test_side() -> bool needs {stdout} { print(7); true }", b"expected pure"),
        (b"fn test_wrong() -> u64 { 42 }", b"expected pure"),
        (b"fn test_" + b"x" * 15000 + b"() -> bool { true }", b"test driver too large"),
        (b'fn test_hidden() -> bool needs {native, fs} { odriver_launch(1, "x") == 0 }', b"unknown function"),
        ((ROOT / "tests/strict-spans/overlap.oil").read_bytes(), b"write overlaps borrowed slice"),
        ((ROOT / "tools/oguard/examples/conditional.oil").read_bytes(), b"discarded-result"),
    ]:
        source.write_bytes(code)
        relock(root, [source.name])
        result = driver("test", root, "-o", BASE / "bad", status=2)
        assert expected in result.stdout and not (BASE / "bad").exists(), result


def large_project():
    # An exact 3 MiB source writes through opack's entire single-file scratch,
    # including positions later used for paths, hash buckets and the ELF.
    root = BASE / "large"
    root.mkdir()
    (root / "Oil.pack").write_text("root large\npackage large\nsource data.oil\nsource main.oil\n")
    for name, n, code in (
        ("data.oil", 3 * 1024**2, b"\nfn answer() -> u64 { 42 }\n"),
        ("main.oil", 1024**2 - 1, b"\nfn main() -> unit needs {stdout} { print(answer()) }\n"),
    ):
        (root / name).write_bytes(b"//".ljust(n - len(code), b"x") + code)
    relock(root, ["data.oil", "main.oil"])
    driver("build", root, "-o", BASE / "large-app")
    assert run(*RUNNER, BASE / "large-app").stdout == b"42\n"


project = install("project")
compare(project, b"Remaining stock: 12\n")
assert suite(project, 3) == {"test_exact_stock": True, "test_shortfall": True, "test_remaining": True}
tiles = install("tiles")
compare(tiles, b"3\n")
assert suite(tiles, 4)["test_clipped"]
lock_failures(project)
test_cases(tiles)
small_projects()
large_project()
assert not list(EMPTY.iterdir())
method = "emulated applications and emitted suites" if RUNNER else "native applications, launched and emitted suites"
print(f"odriver {TARGET}: {method}, seed parity, format, docs, locks, privacy and limits passed")
