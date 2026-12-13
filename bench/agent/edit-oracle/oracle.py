#!/usr/bin/env python3
"""Collect or replay clean, locked Linux x64 edits with the local v0.2.0 tools."""

import argparse
import hashlib
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
if not __package__:
    sys.path.insert(0, str(HERE.parents[2]))
from bench.selfhost import archive, sha

fixtures = import_module("bench.agent.edit-oracle.fixtures")
PIN = "7f8c078f3cdfca4fc3184e1ba5fbecab2998840d"
TARGET = "linux-x64"
SEED = "bootstrap/seeds/oil-linux-x64"
DRIVER = "bootstrap/tools/oproject/oproject"
FLAGS = ("--must-use", "--strict-borrows")
REJECTIONS = {
    # Path, offending token, diagnostic code and text. Resolve offsets in bytes.
    "failed": ("prices.oil", b"issue(id)", "check", "invalid arguments"),
    "bad-effect": ("app.oil", b"departure()", "effect", "missing effect"),
    "bad-layout": ("tickets.oil", b"Ticket(id: id", "check", "missing record field"),
}


def describe(data):
    return dict(bytes=len(data), sha256=sha(data))


def equal(got, expected, label):
    if got != expected:
        if isinstance(got, bytes):
            got, expected = describe(got), describe(expected)
        raise ValueError(f"{label}: got {got!r}, expected {expected!r}")


def execute(args, cwd, status=0):
    env = {"PATH": os.defpath, "LC_ALL": "C", "TMPDIR": tempfile.gettempdir()}
    proc = subprocess.run(args, cwd=cwd, env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    equal((proc.returncode, proc.stderr), (status, b""), (cwd, args, proc.stdout[:500]))
    return proc.stdout


def prepare(root):
    """Use only the release compiler and tools, including after a seed refresh."""
    paths = {SEED, DRIVER, "bootstrap/tools/opack/build.sh", "bootstrap/tools/oaddr/build.sh",
             "bootstrap/lib/ascii.oil", "bootstrap/targets/macos/sha256.oil",
             "bootstrap/targets/macos/image.oil"}
    for folder, names in [
        ("tools/opack", "manifest order imports main"),
        ("tools/oaddr", "map image snapshot stack json main"),
        ("tools/oproject", "baseline suite"),
        ("tools/oindex", "scan declarations buffer"),
        ("lib/json", "strings parse navigation values"),
    ]:
        paths.update(f"bootstrap/{folder}/{name}.oil" for name in names.split())
    archive(root, PIN, paths)
    seed = describe((root / SEED).read_bytes())
    equal(seed, dict(bytes=313625, sha256="fd403784d217ab00fcf4ed60a5c6856694eb61b95d876a1178a4286945b2bc0e"),
          "v0.2.0 Linux x64 release")
    for path in (SEED, DRIVER, "bootstrap/tools/opack/build.sh", "bootstrap/tools/oaddr/build.sh"):
        (root / path).chmod(0o700)
    for tool in ("opack", "oaddr"):
        equal(execute([root / f"bootstrap/tools/{tool}/build.sh", root / tool, TARGET], root),
              b"", tool)
    return dict(release="v0.2.0", revision=PIN, compiler=seed, target=TARGET, flags=list(FLAGS),
                driverSha256=sha((root / DRIVER).read_bytes()),
                helpers={tool: describe((root / tool).read_bytes()) for tool in ("opack", "oaddr")})


def expected_stdout(name, edit):
    # Closed form for the sum over ride IDs. No Oil tree traversal or test output.
    zones, rides = fixtures.PROJECTS[name]
    n = zones * rides
    price = {"constant": 4, "signature": 5}.get(edit, 3)
    total = n * (n - 1) // 2 + n * price + (rides if edit == "body" else 0)
    hour = {"delete": 0, "dependency": 11}.get(edit, 9)
    return ("8\n" if edit == "effect" else "") + f"{total + hour}\n"


def position(files, path, marker):
    data = files[path]
    equal(data.count(marker), 1, (path, marker))
    offset = data.index(marker)
    return dict(file=path, byte=offset, line=1 + data[:offset].count(b"\n"),
                column=offset - data.rfind(b"\n", 0, offset))


def verify_check(check, files, paths, edit):
    if edit in REJECTIONS:
        path, marker, code, message = REJECTIONS[edit]
        at = position(files, path, marker)
        start = sum(len(files[p]) + 1 for p in paths[:paths.index(path)])
        error = dict(code=code, message=message, combinedByte=start + at["byte"], **at)
        equal(check, dict(schema="oil.check.v1", ok=False, diagnostics=[error]), edit)
    else:
        size = sum(len(files[p]) + 1 for p in paths) - 1
        count = sum(files[p].count(b"fn ") for p in paths)
        equal(check, dict(schema="oil.check.v1", ok=True, diagnostics=[], reused=0,
                          sourceBytes=size, count=count, tokens=check["tokens"],
                          tokenSlots=check["tokenSlots"], imageBytes=check["imageBytes"]), edit)


def expected_rows(files, edit):
    tests = [("prices.oil", "test_fare"),
             ("app.oil" if edit == "test-move" else "network.oil",
              "test_total" if edit == "test-rename" else "test_network")]
    rows = []
    for path, name in tests:
        row = dict(name=name, **position(files, path, name.encode()))
        if edit not in REJECTIONS:
            row["ok"] = not (edit == "bad-test" and name == "test_fare")
            if not row["ok"]:
                row["diagnostic"] = dict(code="E081", message="test returned false")
        rows.append(row)
    return rows


def project_report(command, stage, status, **fields):
    checks = dict(mustUse=True, strictBorrows=True, verified=stage in ("build", "test"))
    return dict(schema="oil.project.v1", command=command, locked=True, target=TARGET,
                ok=status == 0, stage=stage, checks=checks, **fields)


def verified_build(root, folder, files, paths, check, name, edit):
    """Compare a direct mapped build with the locked driver's actual bytes."""
    project = folder / "project"
    image, mapped, source_map = folder / "image", folder / "mapped", folder / "image.map"
    command = [root / SEED, "build", *FLAGS, "--map", source_map, *paths,
               "-o", mapped, "--target", TARGET]
    equal(execute(command, project), b"", "mapped build")
    binary = image.read_bytes()
    equal(binary, mapped.read_bytes(), "driver vs direct image")
    mapped.unlink()
    equal(len(binary), check["imageBytes"], "image size")
    data = source_map.read_bytes()
    source = b"\0".join(files[p] for p in paths)
    stamp = sha(b"".join(hashlib.sha256(b).digest() for b in (binary, data, source)))
    sources = [arg for path in paths for arg in ("--source", path)]
    actual = execute([root / "oaddr", "--image", image, "--snapshot", *sources, source_map], project)
    equal(actual, (stamp + "\n").encode(), "oaddr image, map and source snapshot")
    stdout = execute([image], project)
    equal(stdout, expected_stdout(name, edit).encode(), (name, edit, "program stdout"))
    (folder / "stdout").write_bytes(stdout)
    return dict(image=describe(binary), map=describe(data), snapshot=stamp,
                run=dict(exit=0, stdout=stdout.decode()))


def collect_case(root, output, name, edit):
    folder = output / name / edit
    project = folder / "project"
    paths = fixtures.materialize(name, edit, project)
    files, graph = fixtures.project(name, edit)
    previous = fixtures.predecessor(edit)
    before = fixtures.project(name, previous)[0] if previous else files
    changed = sorted(p for p in files.keys() | before.keys() if files.get(p) != before.get(p))
    raw = execute([root / "opack", "graph-locked", "."], project)
    equal(json.loads(raw), graph, (name, edit, "opack graph"))
    (folder / "graph.json").write_bytes(raw)

    def report(key, args, status):
        data = execute(args, project, status)
        (folder / f"{key}.json").write_bytes(data)
        return json.loads(data)

    status = 2 if edit in REJECTIONS else 0
    check = report("check", [root / SEED, "check", "--json", *FLAGS, *paths], status)
    verify_check(check, files, paths, edit)
    rows = expected_rows(files, edit)
    result = dict(parent=previous, changed=changed, lockSha256=sha(files["Oil.lock"]),
                  graphSha256=sha(raw), check=check, checkExit=status, buildExit=status, tests=rows,
                  testExit=1 if edit == "bad-test" else status)
    build = report("build", [root / DRIVER, "build", *FLAGS, "-o", folder / "image",
                             "--target", TARGET], status)
    test_args = [root / DRIVER, "test", *FLAGS, "--timeout", "5"]
    test = report("test", test_args, result["testExit"])
    if status:
        for command, actual in (("build", build), ("test", test)):
            expected = project_report(command, "check", 2, checkTarget=TARGET, check=check,
                                      message="compiler rejected project")
            equal(actual, expected, (name, edit, command))
        for path in (folder / "image", folder / "image.map"):
            equal(os.path.lexists(path), False, "publication after rejection")
    else:
        result.update(verified_build(root, folder, files, paths, check, name, edit))
        equal(build, project_report("build", "build", 0, artifact=result["image"],
                                    checkTarget=TARGET, check=check), (name, edit, "build"))
        failed = int(edit == "bad-test")
        suite = dict(schema="oil.test.v1", ok=not failed, passed=len(rows)-failed, failed=failed,
                     tests=rows, diagnostics=[])
        equal(test, project_report("test", "test", failed, suite=suite), (name, edit, "test"))

    # Even when a rejected check prevents execution, compare discovered
    # identities with the passing suite. Locations then come from source.
    lost = edit in ("test-rename", "test-move")
    if status or lost or edit == "location":
        baseline = folder.parent / "base/test.json"
        result["guardExit"] = 1 if lost else status
        actual = report("guard", [*test_args, "--baseline", baseline], result["guardExit"])
        guard = dict(ok=not lost, required=2, discovered=2, missing=[], added=[])
        if lost:
            guard.update(missing=[dict(file="network.oil", name="test_network")],
                         added=[dict(file=rows[1]["file"], name=rows[1]["name"])])
            expected = project_report("test", "baseline", 1, baseline=guard,
                                      message="required tests are missing or no longer runnable")
        else:
            expected = dict(test, baseline=guard)
        equal(actual, expected, (name, edit, "test baseline"))
        result["baseline"] = guard
    return result


def collect(output):
    equal((platform.system(), platform.machine()), ("Linux", "x86_64"), "host")
    output = output.absolute()
    output.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        toolchain = prepare(root)
        projects = {}
        for name in fixtures.PROJECTS:
            cases = {edit: collect_case(root, output, name, edit) for edit in fixtures.EDITS}
            base = cases["base"]
            equal(cases["rollback"], dict(base, parent="failed", changed=cases["failed"]["changed"]),
                  (name, "rollback"))
            equal(cases["location"]["image"], base["image"], (name, "location image"))
            if cases["location"]["map"] == base["map"]:
                raise ValueError(f"{name}: location change lost in map")
            projects[name] = cases
    data = dict(schema="oil.edit-oracle.v1", toolchain=toolchain, projects=projects)
    (output / "report.json").write_bytes((json.dumps(data, indent=1) + "\n").encode())
    return data


def verify(saved, fresh):
    """Compare a frozen report, or every retained file in a full collection."""
    if saved.is_dir():
        def inventory(folder):
            return {p.relative_to(folder) for p in folder.rglob("*") if not p.is_dir()}
        paths = inventory(fresh)
        difference = inventory(saved) ^ paths
        if difference:
            raise ValueError(f"evidence inventory differs at {min(difference)}")
        for path in sorted(paths):
            equal((saved / path).read_bytes(), (fresh / path).read_bytes(), path)
    else:
        equal(saved.read_bytes(), (fresh / "report.json").read_bytes(), saved)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path, metavar="NEW_DIR")
    mode.add_argument("--verify", type=Path, metavar="REPORT_OR_DIR")
    args = cli.parse_args()
    if args.collect:
        collect(args.collect)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "replay"
            collect(fresh)
            verify(args.verify, fresh)
    print(f"Verified {len(fixtures.PROJECTS) * len(fixtures.EDITS)} clean snapshots with "
          f"v0.2.0 {TARGET} {' '.join(FLAGS)}.")


if __name__ == "__main__":
    main()
