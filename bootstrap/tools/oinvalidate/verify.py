"""Check exact affected sets against source changes and the clean BUILD-1 corpus."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from invalidate import BOOT, FLAGS, SCHEMA, compare, host, sha


TOOL = Path(__file__).with_name("oinvalidate")
ORACLE = BOOT.parent / "bench/agent/edit-oracle/fixtures.py"


def cli(*args, status=0):
    run = subprocess.run([TOOL, *args], capture_output=True)
    assert run.returncode == status and not run.stderr, (args, run.returncode, run.stderr, run.stdout[:512])
    report = json.loads(run.stdout)
    assert report["schema"] == SCHEMA and report["ok"] == (status == 0)
    return report


def check(report, expected, ok=True):
    assert report["ok"] == ok, report.get("error")
    assert report["compiler"]["flags"] == FLAGS
    rows = {d["id"]: d for d in report["declarations"]}
    actual = set(report["invalidated"])
    assert actual == expected, (actual - expected, expected - actual)
    assert len(rows) == len(report["declarations"])
    allowed = report["before"]["check"]["ok"] and ok
    assert report["reuseAllowed"] == allowed
    assert set(report["reusable"]) == (rows.keys() - expected if allowed else set())
    assert set(report["blocked"]) == (rows.keys() - expected if not allowed else set())
    for key, row in rows.items():
        assert row["reasons"] and row["status"]
        assert (row["distance"] is not None) == (key in expected)
        if row["distance"]:
            assert row["status"] == "invalidated" and row["reasons"] == ["dependency"]
            assert min(rows[dep]["distance"] for dep in row["causes"]) + 1 == row["distance"]
        for side in ("before", "after"):
            decl = row[side]
            if decl:
                module = report[side]["modules"][decl["file"]]
                assert (decl["path"], decl["package"]) == (module["path"], module["package"])
    return rows


def snapshots(tmp):
    # Two private callbacks and generic functions with the same spellings.
    left = BOOT / "tests/private-functions"
    right = tmp / "callbacks"
    paths = ["left.oil", "right.oil", "main.oil"]
    right.mkdir()
    for path in paths:
        data = (left / path).read_bytes()
        (right / path).write_bytes(data.replace(b"{ a }", b"{ b }"))
    report = cli("sources", left, right, *paths)
    expected = {"sources::left.oil::pick", "sources::left.oil::adjust", "sources::left", "sources::main"}
    rows = check(report, expected)
    assert rows["sources::left.oil::pick"]["reasons"] == ["body"]
    assert rows["sources::left"]["after"]["dependencies"][1]["kind"] == "callback"
    assert rows["sources::main"]["distance"] == 3
    assert rows["sources::right.oil::pick"]["status"] == "reusable"
    assert compare(left, right, paths) == report
    assert cli("sources", left, right, *reversed(paths), status=2)["error"]["code"] == "imports"
    assert cli("sources", left, right, "main.oil", status=2)["error"]["code"] == "imports"
    for bad in (["../main.oil"], ["left.oil", "left.oil"], ["--", "main.oil"], ["left.oil", "--"]):
        assert "declarations" not in cli("sources", left, right, *bad, status=2)
    (right / "link.oil").symlink_to("left.oil")
    assert cli("sources", right, right, "link.oil", status=2)["error"]["code"] == "path"

    # A constant in a nominal layout and a range reaches the enum, its match
    # arms and their callers. Declarations in the very same files can survive.
    left = BOOT / "tests/const/protocol"
    right = tmp / "protocol"
    shutil.copytree(left, right)
    units = right / "units.oil"
    units.write_bytes(units.read_bytes().replace(b"= 4;", b"= 5;"))
    report = cli("sources", left, right, "units.oil", "frame.oil", "checksum.oil", "main.oil")
    names = "WORD HEADER CAPACITY Frame MAX_BODY Packet payload checksum LIMIT main words"
    rows = check(report, {"sources::" + name for name in names.split()})
    assert rows["sources::WORD"]["reasons"] == ["constant"]
    assert rows["sources::Packet"]["causes"] == ["sources::Frame"]
    assert report["reusable"] == ["sources::MASK"]

    left, right = tmp / "a", tmp / "b"
    left.mkdir()
    right.mkdir()
    original = ('record Route<T>(key: T);\n'
                'fn route(r: Route<u64>) -> u64 { r.key }\n'
                'fn label() -> bytes { "a // b" }\n'
                'fn test_one() -> bool { route(Route(1)) == 1 }\n'
                'private fn test_hidden() -> bool { false }\n')
    (left / "a.oil").write_text(original)
    (right / "a.oil").write_text(original.replace("a // b", "a // c").replace("r.key", "// Å\n r.key"))
    report = cli("sources", "--package", "transit.core", left, right, "a.oil")
    rows = check(report, {"transit.core::label"})
    assert rows["transit.core::route"]["locationChanged"]
    assert rows["transit.core::route"]["after"]["signature"]["parameters"][0]["type"] == "Route<u64>"
    assert report["tests"]["reusable"] == ["transit.core::a.oil::test_one"]
    assert report["after"]["syntheticMain"]
    (right / "b.oil").write_text(original.replace("key: T", "key: T, zone: u64").replace("Route(1)", "Route(1, 2)"))
    report = cli("sources", left, right, "a.oil", "--", "b.oil")
    rows = check(report, {"sources::Route", "sources::route", "sources::test_one",
                          "sources::a.oil::test_hidden", "sources::b.oil::test_hidden"})
    assert rows["sources::Route"]["reasons"] == ["layout"]
    assert report["tests"]["removed"] == ["sources::a.oil::test_one"]
    assert report["tests"]["added"] == ["sources::b.oil::test_one"]

    # A public declaration moves and now binds a different file-local name.
    helper = "private fn number() -> u64 { 1 }\n"
    call = "fn value() -> u64 { number() }\n"
    for root in (left, right):
        (root / "one.oil").write_text(helper + (call if root == left else ""))
        (root / "two.oil").write_text(helper.replace("1", "2") + (call if root == right else ""))
    rows = check(cli("sources", left, right, "one.oil", "two.oil"), {"sources::value"})
    assert rows["sources::value"]["reasons"] == ["dependencies"]
    assert rows["sources::value"]["before"]["sha256"] == rows["sources::value"]["after"]["sha256"]

    # A failed migration leaves a dangling, previously resolved edge.
    (left / "f.oil").write_text("fn price() -> u64 { 2 }\nfn main() -> unit { let x = price(); }")
    (right / "f.oil").write_text("fn main() -> unit { let x = price(); }")
    report = cli("sources", left, right, "f.oil", status=1)
    rows = check(report, {"sources::price", "sources::main"}, ok=False)
    assert rows["sources::main"]["causes"] == ["sources::price"]
    (right / "f.oil").write_text("fn price() -> u64 { 2 }")
    assert not cli("sources", left, right, "f.oil", status=1)["after"]["check"]["ok"]
    (right / "f.oil").write_text("fn main() -> unit {")
    error = cli("sources", left, right, "f.oil", status=1)["error"]
    assert error["code"] == "index" and error["side"] == "after"

    model = BOOT / "models"
    check(cli("sources", model, model, "fixed.oil", "counter.oil"), set())


def projects(tmp):
    original = BOOT / "examples/project"
    copy = tmp / "project"
    shutil.copytree(original, copy)
    report = cli("project", original, copy)
    check(report, set())
    assert report["before"] == report["after"]
    assert report["before"]["lockSha256"] == sha((original / "Oil.lock").read_bytes())
    assert len(report["tests"]["reusable"]) == 3
    file = copy / "src/main.oil"
    file.write_bytes(file.read_bytes() + b"// changed\n")
    error = cli("project", original, copy, status=2)["error"]
    assert (error["code"], error["side"]) == ("lock", "after")
    check(cli("sources", original, copy, *[m["path"] for m in report["after"]["modules"]]), set())
    (copy / "Oil.lock").unlink()
    assert cli("project", copy, original, status=2)["error"]["side"] == "before"
    assert cli("project", status=2)["error"]["code"] == "usage"


def expected(zones, rides):
    # Independent closed-form sets for the entire frozen corpus. In
    # particular, no reachability walk over oinvalidate output is the oracle.
    app = {"app::display", "app::main"}
    schedule = app | {"schedule::departure"}
    clock = schedule | {"clock::hour"}
    network = app | {"network::network", "network::test_network"}

    def zone(z):
        return {f"zone{z}::zone{z}.oil::charge"} | {
            f"zone{z}::zone{z}_{i}" for i in range(1, 2 * rides)}

    issue = network | {"tickets::issue", "prices::fare", "prices::test_fare"}
    for i in range(zones):
        issue.update(zone(i))
    layout = issue | {"tickets::Ticket"}
    return {
        "base": set(), "location": set(), "body": zone(0) | network,
        "constant": issue | {"rates::FARE"}, "signature": issue, "failed": issue,
        "rollback": issue, "layout": layout, "bad-layout": layout,
        "rename": issue | {"tickets::sell"}, "effect": clock, "bad-effect": clock,
        "delete": clock, "dependency": schedule | {"holiday::delay"},
        "test-rename": {"network::test_network", "network::test_total"},
        "test-move": {"network::test_network", "app::test_network"},
        "bad-test": {"prices::test_fare"},
    }


def corpus(tmp, path):
    spec = importlib.util.spec_from_file_location("fixtures", path)
    fixtures = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixtures)
    evidence = json.loads(path.with_name("v0.2.0.json").read_bytes())
    for project, size in fixtures.PROJECTS.items():
        cases = expected(*size)
        assert cases.keys() == set(fixtures.EDITS)
        root = tmp / project
        for edit in cases:
            fixtures.materialize(project, edit, root / edit)
        for edit, affected in cases.items():
            parent = fixtures.predecessor(edit) or "base"
            report = compare(root / parent, root / edit)
            oracle = evidence["projects"][project][edit]
            rows = check(report, affected, oracle["check"]["ok"])
            after = report["after"]
            assert after["lockSha256"] == oracle["lockSha256"]
            if report["compiler"]["sha256"] == evidence["toolchain"]["compiler"]["sha256"]:
                assert after["check"] == oracle["check"]
            assert report["before"]["lockSha256"] == evidence["projects"][project][parent]["lockSha256"]
            current_ids = [d["after"]["sourceId"] for d in rows.values() if d["after"]]
            assert current_ids == list(range(len(current_ids)))
            tests = [d["after"] for d in rows.values() if d["after"] and "testId" in d["after"]]
            assert [(d["path"], d["name"], d["byte"], d["line"], d["column"]) for d in tests] == [
                (t["file"], t["name"], t["byte"], t["line"], t["column"]) for t in oracle["tests"]]
            assert report["tests"]["affected"] == [
                d["testId"] for d in tests if d["package"] + "::" + d["name"] in affected]
            if edit in ("test-move", "test-rename"):
                assert report["tests"]["removed"] == ["network::network.oil::test_network"]
                assert report["tests"]["added"] == [tests[-1]["testId"]]
            if edit == "location":
                assert rows["network::test_network"]["reasons"] == ["location"]
            if edit in ("effect", "bad-effect"):
                assert rows["schedule::departure"]["reasons"] == ["effect"]
                assert "schedule::departure" in rows["app::display"]["causes"]
            if edit in ("signature", "failed", "rollback"):
                assert rows["tickets::issue"]["reasons"] == ["signature", "body"]
            if edit == "dependency":
                assert rows["holiday::delay"]["status"] == "added"
                assert rows["schedule::departure"]["reasons"] == ["body", "dependencies"]
            if edit == "base":
                base = after
            if edit == "rollback":
                assert after == base and not report["reuseAllowed"]
        print("Verified exact affected declarations and tests across", len(cases), project, "snapshots")


def cross(tmp):
    other, variable = {"linux-x64": ("linux-arm64", "QEMU_AARCH64"),
                       "linux-arm64": ("linux-x64", "QEMU_X86_64")}.get(host(), (None, ""))
    emulator = os.environ.get(variable)
    if not emulator:
        print("Skipped second architecture (no emulator configured)")
        return
    project = BOOT / "examples/project"
    before = tmp / "a"
    after = tmp / "b"
    for args in ((project, project), (before, after, ["one.oil", "two.oil"]), (before, after, ["f.oil"])):
        native = compare(*args)
        guest = compare(*args, _target=other, _runner=[emulator])
        assert guest.get("compiler", {}).get("target") == other, guest.get("error")
        for key in ("ok", "declarations", "tests", "invalidated", "reusable", "blocked", "error"):
            assert guest.get(key) == native.get(key), (key, guest.get("error"))
    print("Verified matching locked, rebound and rejected comparisons on emulated", other)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle", type=Path, help="path to BUILD-1 fixtures.py beside v0.2.0.json")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        snapshots(tmp)
        projects(tmp)
        print("Verified independent locked and ordered source comparisons on", host())
        cross(tmp)
        if args.oracle or ORACLE.exists():
            corpus(tmp, args.oracle or ORACLE)
        else:
            print("Skipped BUILD-1 corpus (no fixtures.py in this checkout)")
