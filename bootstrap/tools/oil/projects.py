"""Shared checks for checkout projects, registry snapshots and local releases."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


NAME = r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}"
SHA = r"[0-9a-f]{64}"


def digest(data):
    return sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def read_json(raw):
    def unique(items):
        obj = dict(items)
        if len(items) != len(obj):
            raise ValueError("duplicate JSON key")
        return obj

    try:
        return json.loads(raw, object_pairs_hook=unique)
    except RecursionError as error:
        raise ValueError("JSON nesting limit exceeded") from error


def run(*argv, **options):
    # Keep internal diagnostics (including Oil JSON on stdout) off the
    # successful command's machine-readable output channel.
    result = subprocess.run(argv, stdout=subprocess.PIPE, **options)
    if result.returncode:
        sys.stderr.buffer.write(result.stdout)
        sys.exit(result.returncode if result.returncode > 0 else 2)
    return result.stdout


def fresh(path):
    if os.path.lexists(path):
        raise ValueError(f"output already exists: {path}")


def license_paths(project, paths):
    # An API or desktop template carries a notice beside its vendored files.
    # Never collect adjacent data, unlisted sources or unrelated directories.
    notices = set()
    for name in paths:
        for directory in Path(name).parents:
            license_path = directory / "LICENSE"
            source = project / license_path
            if os.path.lexists(source):
                if source.is_symlink() or not source.is_file():
                    raise ValueError(f"expected a regular license: {source}")
                notices.add(str(license_path))
    return sorted(notices)


def locked_snapshot(opack, project, dest, *, distributing=True):
    graph = json.loads(run(opack, "graph-locked", project))
    paths = [m["path"] for m in graph["modules"]]
    notices = license_paths(project, paths) if distributing else []
    for name in ["Oil.pack", "Oil.lock", *paths, *notices]:
        output = dest / name
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / name, output)
    if json.loads(run(opack, "graph-locked", dest)) != graph:
        raise ValueError("project changed during snapshot")
    return graph, notices


def test_suite(work, driver, runner, project, name="suite"):
    suite = work / name
    run(*runner, driver, "test", project, "--checked", "-o", suite)
    report = run(*runner, suite, timeout=30, cwd=work)
    test_names(report)
    return report


def test_names(report):
    result = read_json(report)
    if (not isinstance(result, dict) or set(result) != {"schema", "ok", "failed", "passed", "tests"}
            or result.get("schema") != "oil.driver.tests.v1"
            or result.get("ok") is not True or type(result.get("failed")) is not int
            or result["failed"] != 0 or type(result.get("passed")) is not int
            or not isinstance(result.get("tests"), list) or not result["tests"]
            or len(result["tests"]) != result["passed"]):
        raise ValueError("expected a passing, non-empty project suite")
    names = set()
    for test in result["tests"]:
        if (not isinstance(test, dict) or set(test) != {"ok", "name"} or test.get("ok") is not True
                or not isinstance(test.get("name"), str)
                or not re.fullmatch(r"test_[a-zA-Z0-9_]*", test["name"])
                or test["name"] in names):
            raise ValueError("invalid or duplicate test in suite")
        names.add(test["name"])
    return names


def regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular file: {path}")
    return path.read_bytes()


def directory(path):
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f"expected a real directory: {path}")


def verify_tree(root, files, *, missing=False):
    """Compare every file and directory. Never replace untracked contents."""
    wanted = {Path(path) for path in files}
    parents = {parent for path in wanted for parent in path.parents}
    if not os.path.lexists(root) and missing:
        return False
    directory(root)
    seen = set()
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if path.is_symlink():
            raise ValueError(f"unexpected symlink: {path}")
        if rel in parents and path.is_dir():
            continue
        if rel not in wanted or regular(path) != files[str(rel)]:
            raise ValueError(f"unexpected or changed file: {path}")
        seen.add(rel)
    if not missing and seen != wanted:
        raise ValueError(f"missing file: {root / min(wanted - seen)}")
    return seen == wanted


def write_tree(root, files):
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(data)


def lock_sources(lock):
    # A frozen restore may start with no vendor directory. Restrict every
    # path before copying local inputs, then ask opack to check the full lock.
    lines = lock.decode("ascii").splitlines(keepends=True)
    if not 2 <= len(lines) <= 1025 or not re.fullmatch(rf"{SHA}  Oil\.pack\n", lines[0]):
        raise ValueError("invalid Oil.lock header or length")
    paths = []
    for line in lines[1:]:
        match = re.fullmatch(rf"{SHA}  ([A-Za-z0-9_.\-/]+\.oil)\n", line)
        if (not match or len(match[1]) > 1024 or match[1] in paths
                or any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}", part)
                       for part in match[1].split("/"))):
            raise ValueError("invalid Oil.lock source path")
        paths.append(match[1])
    return paths
