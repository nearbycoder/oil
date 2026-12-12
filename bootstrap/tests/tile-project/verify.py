"""Check the locked tiles project and its half-open pixel spans on Linux."""
import argparse
from itertools import product
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
APP = BOOT / "examples/tiles"
PROJECT = BOOT / "tools/oproject/oproject"
EDGES = ("src/left.oil", "src/right.oil")
ENTRY = "src/main.oil"
FILES = (*EDGES, ENTRY)
TESTS = ["test_aligned", "test_clipped", "test_empty", "test_limit"]
CHECKS = ("--must-use", "--strict-borrows")
sys.path.insert(0, str(HERE.parent))
from generics.verify import hosts
from targets.check_elf import check_elf


def run(cwd, *args, data=b"", status=0, stderr=b""):
    p = subprocess.run(args, cwd=cwd, input=data, capture_output=True, timeout=30)
    assert p.returncode == status and p.stderr == stderr, p
    return p.stdout


def spans():
    # Exercise every pair of endpoints in three windows spanning tile boundaries.
    for start in (0, (1 << 63) - 64, (1 << 64) - 130):
        yield from product(range(start, start + 130), repeat=2)
    limit = (1 << 64) - 1
    yield from product((0, 1, 63, 64, 65, 1 << 63, limit - 63, limit - 1, limit), repeat=2)
    yield 60, 132
    rng = random.Random(64)
    for _ in range(1024):
        left, right = rng.getrandbits(64), rng.getrandbits(64)
        yield left, right
        yield right, left
        yield left, left


def expected(left, right):
    # Shift the first tile's origin to zero and count tile starts before
    # the translated stop. Python ranges stay compact even for [0, u64::MAX).
    width = right - left
    count = len(range(0, left % 64 + width, 64)) if width > 0 else 0
    return left // 64, -(-right // 64), count


def project(command, *args):
    report = json.loads(run(APP, PROJECT, command, "--locked", *CHECKS, *args))
    assert report["schema"] == "oil.project.v1" and report["locked"] and report["ok"], report
    assert report["checks"] == dict(mustUse=True, strictBorrows=True, verified=True), report
    return report


def locked_project(tmp, targets):
    check = project("check")["check"]
    assert check["ok"] and not check["diagnostics"], check
    for target in targets:
        image = tmp / target
        report = project("build", "--target", target, "-o", image)
        assert report["target"] == target and report["check"] == check, report
        check_elf(image.read_bytes(), target)

    source = (APP / ENTRY).read_bytes()
    suites = {}
    for selection, names in [((), TESTS), (("--only", "test_clipped"), ["test_clipped"])]:
        suite = project("test", *selection)["suite"]
        assert suite["ok"] and suite["passed"] == len(names) and suite["failed"] == 0, suite
        assert suite.get("partial", False) is bool(selection), suite
        assert [row["name"] for row in suite["tests"]] == names, suite
        for row in suite["tests"]:
            assert row["ok"] and row["file"] == ENTRY, row
            assert source[row["byte"]:].startswith(row["name"].encode() + b"("), row
        suites[selection] = suite
    return suites


def locked_snapshot(folder, target, runner):
    pack = folder / "opack"
    run(BOOT, "tools/opack/build.sh", pack, target)
    snapshot = run(folder, *runner, pack, "snapshot-locked", APP)
    sources = {path: (APP / path).read_bytes() for path in FILES}
    assert snapshot == b"".join(path.encode() + b"\0" + src + b"\0"
                                for path, src in sources.items()) + b"\0"
    (folder / "src").mkdir()
    for path, src in sources.items():
        (folder / path).write_bytes(src)
    for path in EDGES:
        assert b"private fn edge(" in sources[path], path

    # A comment-only edit to one private helper must invalidate the lock.
    for path in ("Oil.pack", "Oil.lock"):
        (folder / path).write_bytes((APP / path).read_bytes())
    helper = folder / "src/right.oil"
    helper.write_bytes(sources["src/right.oil"] + b"// stale\n")
    rejected = run(folder, *runner, pack, "snapshot-locked", ".", status=2,
                   stderr=b"opack: Oil.lock mismatch: src/right.oil\n")
    assert not rejected, rejected
    helper.write_bytes(sources["src/right.oil"])


def checked_build(folder, compiler, name, *paths):
    report = json.loads(run(folder, *compiler, "check", "--json", *CHECKS, *paths))
    assert report["ok"] and not report["diagnostics"], report
    exe = folder / name
    run(folder, *compiler, "build", *CHECKS, *paths, "-o", exe)
    assert report["imageBytes"] == exe.stat().st_size, report
    return exe


def discovery(folder, compiler, runner, suites):
    # oproject test is host-only. Replay discovery, execution and reporting
    # with the same locked files and compare each target's complete report.
    entry = folder / ENTRY
    original = entry.read_bytes()
    suite = folder / "suite"
    run(BOOT, *compiler, "build", "tools/oindex/scan.oil", "tools/oindex/declarations.oil",
        "tools/oindex/buffer.oil", "lib/json/strings.oil", "lib/json/parse.oil",
        "lib/json/navigation.oil", "lib/json/values.oil", "tools/oproject/baseline.oil",
        "tools/oproject/suite.oil", "-o", suite)
    for selection, report in suites.items():
        args = (*selection, *FILES)
        path = run(folder, *runner, suite, "prepare", *args)
        assert path == b"src/main.oil\n", path
        (folder / ".suite.oil").replace(entry)
        tests = checked_build(folder, compiler, "focused" if selection else "full", *FILES)
        result = run(folder, *runner, tests)
        assert result == b"1" * report["passed"], result
        (folder / ".results").write_bytes(result)
        entry.write_bytes(original)
        rows = folder / ".rows"
        actual = json.loads(run(folder, *runner, suite, "results", *args, data=rows.read_bytes()))
        assert actual == report, actual
        rows.unlink()


def verify(target, runner, folder, suites, cases):
    compiler = [*runner, BOOT / "seeds" / f"oil-{target}"]
    locked_snapshot(folder, target, runner)
    image = folder.parent / target
    direct = checked_build(folder, compiler, "direct", ENTRY)
    assert direct.read_bytes() == image.read_bytes(), target
    assert run(folder, *runner, image) == b"3\n"
    discovery(folder, compiler, runner, suites)

    # Neither private edge may leak to a third file.
    (folder / "leak.oil").write_text("fn leak() -> u64 { edge(1) }")
    rejection = run(folder, *compiler, "check", "--json", *CHECKS, *FILES, "leak.oil", status=2)
    issue, = json.loads(rejection)["diagnostics"]
    assert issue["file"] == "leak.oil" and issue["code"] == "name", issue
    assert issue["message"] == "unknown function", issue

    # Rename only the sample entry in our copy. Keep the calculation and
    # both imported files intact, including their private names.
    entry = folder / ENTRY
    entry.write_bytes(entry.read_bytes().replace(b"fn main(", b"fn sample(", 1))
    probe = checked_build(folder, compiler, "probe", ENTRY, HERE / "probe.oil")
    data = b"".join(struct.pack("<QQ", *pair) for pair in cases)
    lines = run(folder, *runner, probe, data=data).splitlines()
    assert len(lines) == 3 * len(cases), (target, len(lines))
    for i, pair in enumerate(cases):
        actual = tuple(map(int, lines[3 * i:3 * i + 3]))
        want = expected(*pair)
        assert actual == want, (target, pair, actual, want)
    print(f"{target} verified locked build, full and focused tests, private edges and {len(cases)} spans")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both Linux targets to run")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("Requires Linux x64 or ARM64")
    if args.both and len(runners) != 2:
        raise SystemExit("Set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    cases = list(dict.fromkeys(spans()))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        suites = locked_project(folder, targets)
        for target, runner in runners.items():
            work = folder / f"work-{target}"
            work.mkdir()
            verify(target, runner, work, suites, cases)


if __name__ == "__main__":
    main()
