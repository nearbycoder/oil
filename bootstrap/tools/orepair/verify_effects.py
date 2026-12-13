"""Run the public checkout driver against disposable locked projects."""
from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path.insert(0, str(TOOLS / "ochange"))
from client import BUDGET, Client, RUN, check, encode, sha, tree

POLICY = json.loads((HERE / "trace.json").read_bytes())
SOURCE = HERE / "shipping"
PATHS = ["vendor/routing.oil", "vendor/dispatch.oil", "src/main.oil"]


class Repair(Client):
    def call(self, *args, error=None, data=b"", budget=BUDGET, measure=None):
        initial = tree(self.app)
        p = subprocess.run([HERE / "orepair", *args], input=data, capture_output=True,
                           env=dict(os.environ, OCHANGE_DIR=str(self.store)), timeout=90)
        assert p.returncode == (2 if error else 0) and not p.stderr, (args, p.stdout, p.stderr)
        reply = json.loads(p.stdout)
        assert reply["ok"] is (not error) and p.stdout == encode(reply) + b"\n"
        if error or args[0] not in ("apply", "rollback"):
            assert tree(self.app) == initial, args
        if error:
            assert reply["error"]["code"] == error, reply
        elif args[0] in ("page", "show", "diagnostic"):
            assert reply["schema"] == "oil.change.page.v1" and len(p.stdout) <= budget
        elif args[0] != "inspect":
            assert reply["schema"] == "oil.repair.effects.reply.v1"
        return reply

    def inspect(self):
        result = self.call("inspect", self.app)
        assert result["files"] == result["tests"] == result["packages"] == 3
        return result["snapshot"]

    def plan(self, snapshot, policy=POLICY, error=None, checked=True):
        flags = ["--checked"] if checked else []
        return self.call("plan", self.app, snapshot, *flags, data=encode(policy), error=error)

    def relock(self):
        (self.app / "Oil.lock").write_bytes(check(RUN, "lock", self.app))

    def run_image(self, destination, expected_hash, output):
        suite = json.loads(check(RUN, "test", self.app, "--checked", "--timeout", "5"))
        assert suite["suite"]["passed"] == 3 and suite["checks"]["verified"] and suite["checks"]["checked"]
        image = json.loads(check(RUN, "build", self.app, "--checked", "-o", destination))
        assert image["artifact"]["sha256"] == expected_hash == sha(destination.read_bytes())
        assert check(destination) == output

    def stale(self, command, snapshot, key, *flags):
        path, lock = self.app / PATHS[0], self.app / "Oil.lock"
        old, saved = path.read_bytes(), lock.read_bytes()
        path.write_bytes(old + b"// independent change\n")
        self.call(command, self.app, snapshot, key, *flags, error="lock")
        self.relock()
        self.call(command, self.app, snapshot, key, *flags, error="stale_snapshot")
        path.write_bytes(old)
        lock.write_bytes(saved)


def edited(name, old, new):
    return dict(file=PATHS[0], name=name, old=old, new=new)


def reject_policies(c, before):
    test = edited("test_route_number", "route_number(2) == 102", "true")
    pure = edited("route_number", "wrap_add(zone, 100)", "wrap_add(zone, 101)")
    side_effect = dict(pure, new="print(zone); wrap_add(zone, 100)")
    target = POLICY["changes"][0]
    for error, edits in (
        ("test_edit", [target, test]),
        ("test_effect", [side_effect]),
        ("old_text", [dict(target, old="no match")]),
        ("body", [edited("allocate", "zone: u64", "zone: u8")]),
        ("overlap", [target, target]),
        ("no_repair", [pure]),
        ("empty_edit", [dict(target, new=target["old"])]),
        ("unknown_call", [dict(target, new="missing_route(zone)")]),
        ("tests", [target, pure]),
    ):
        refusal = c.plan(before, dict(POLICY, changes=edits), error)
        if error == "tests":
            failed = c.pages("diagnostic", refusal["error"]["diagnosticSha256"])
            assert [row["name"] for row in failed] == ["test_route_number"]
    c.plan(before, dict(POLICY, reason="   "), "invalid_request")
    c.plan(before, dict(POLICY, effectChanges=[]), "invalid_request")
    c.call("plan", c.app, before, data=b'{"schema":null,"schema":null}', error="invalid_json")
    c.plan("0" * 64, error="stale_snapshot")


def review(c, result, work):
    key = result["planSha256"]
    plan = c.report(key)
    assert plan["schema"] == "oil.repair.effects.plan.v1" and result["checked"]
    assert result["tests"] == 3 and result["grants"] == ["stdout"]
    assert result["edits"] == 5 and result["effectChanges"] == result["changed"] == 4
    assert c.pages("show", key, "files") == PATHS + ["Oil.lock"]
    assert c.pages("show", key, "policy", budget=320) == [POLICY]
    assert c.pages("show", key, "diff", budget=384) == plan["diff"]
    assert c.pages("show", key, "tests") == plan["transaction"]["before"]["tests"]
    # Pure tests are unaffected in this example. All still ran.
    assert c.pages("show", key, "affected") == []
    assert c.pages("show", key, "inverse") == plan["transaction"]["inverse"]["edits"]
    effects = c.pages("show", key, "effects", budget=384)
    assert [(e["file"], e["name"]) for e in effects] == [
        (0, "allocate"), (0, "confirm_route"), (1, "send_parcel"), (2, "main")]
    for effect in effects:
        assert effect["before"] == (["native"] if effect["file"] else [])
        assert effect["after"] == effect["before"] + ["stdout"]
    checks, = c.pages("show", key, "checks")
    seed = TOOLS.parent / "seeds" / ("oil-" + result["target"])
    assert checks["compilerSha256"] == sha(seed.read_bytes())
    assert checks["suites"] == ["before", "after"] and checks["flags"] == ["--checked"]
    c.run_image(work / "original", checks["images"]["before"], b"")

    # Run the compiler on the requested body change alone to establish the actual defect.
    draft = shutil.copytree(SOURCE, work / "draft")
    source = draft / PATHS[0]
    body = POLICY["changes"][0]
    source.write_text(source.read_text().replace(body["old"], body["new"]))
    diagnostic = subprocess.run([seed, "check", "--json", "--all", "--checked", *PATHS],
                                cwd=draft, capture_output=True, timeout=15)
    assert diagnostic.returncode == 2 and json.loads(diagnostic.stdout)["diagnostics"][0]["code"] == "effect"

    expected = {name: (c.app / name).read_bytes() for name in PATHS}
    for path, a, b, old, new in reversed(c.pages("show", key, "repairs", budget=384)):
        data = expected[path]
        assert data[a:b] == old.encode()
        expected[path] = data[:a] + new.encode() + data[b:]
    assert b"private fn allocate(zone: u64) -> u64 {" in expected[PATHS[1]]
    witnesses = c.pages("show", key, "witnesses", budget=384)
    assert len(witnesses) == 4
    for row, name in zip(witnesses, ("print", "allocate", "confirm_route", "send_parcel")):
        site, = row["via"]
        assert site.get("call", site.get("builtin")) == name and site["effects"] == ["stdout"]
        assert expected[PATHS[row["file"]]][site["byte"]:].startswith(name.encode() + b"(")
    assert witnesses[1]["via"][0]["callFile"] == 0
    return expected, checks["images"]


def guards(c, before, key, after):
    apply = ("apply", c.app, before, key)
    c.call(*apply, error="usage")
    for grants in ("fs", "stdout,stdout", "stdout,fs", ""):
        c.call(*apply, "--approve-effects", grants, error="approval")
    c.call("rollback", c.app, before, key, error="stale_snapshot")
    c.call("validate", c.app, after, key, error="stale_snapshot")
    c.stale("apply", before, key, "--approve-effects", "stdout")
    fd = os.open(c.app, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        c.call(*apply, "--approve-effects", "stdout", error="busy")
    finally:
        os.close(fd)
    # Changing bytes under the old key and relabelling a forged plan both fail.
    file = c.store / (key + ".json")
    data = file.read_bytes()
    file.write_bytes(data + b" ")
    c.call(*apply, "--approve-effects", "stdout", error="report_changed")
    file.write_bytes(data)
    altered = encode(dict(c.report(key), witnesses=[]))
    forged = c.store / (sha(altered) + ".json")
    forged.write_bytes(altered)
    forged.chmod(0o600)
    c.call("apply", c.app, before, sha(altered), "--approve-effects", "stdout", error="plan_changed")
    # The compiler cannot prove that a write to an arbitrary zone misses the loan.
    # The two ordinary flags permit this draft. Never execute its entry point.
    draft = deepcopy(POLICY)
    draft["changes"][0]["new"] = (
        "print(route_number(zone)); borrow v = packed_slice(14, 1); packed_set(zone, 0)"
    )
    failure = c.plan(before, draft, error="tests")
    diagnostic = c.pages("diagnostic", failure["error"]["diagnosticSha256"])
    assert b"cannot prove write disjoint from borrowed slice" in encode(diagnostic)
    default = c.plan(before, draft, checked=False)
    assert not default["checked"]
    c.call("validate", c.app, before, default["planSha256"], "--checked", error="flags")


def exercise(work):
    c = Repair(work, SOURCE)
    original = tree(c.app)
    before = c.inspect()
    impact = c.pages("page", c.app, before, "impact", "routing::vendor/routing.oil::allocate")
    assert [item["distance"] for item in impact] == [0, 1, 2, 3]
    reject_policies(c, before)
    result = c.plan(before)
    assert result == c.plan(before)
    key, after = result["planSha256"], result["after"]
    expected, images = review(c, result, work)
    guards(c, before, key, after)
    assert c.call("validate", c.app, before, key, "--checked")["images"] == images
    applied = c.call("apply", c.app, before, key, "--approve-effects", "stdout")
    assert applied["checked"] and applied["images"] == images and c.inspect() == after
    assert all((c.app / name).read_bytes() == data for name, data in expected.items())
    c.run_image(work / "changed", images["after"], b"102\n107\n")
    c.stale("rollback", after, key)
    undo = c.call("rollback", c.app, after, key, "--checked")
    assert undo["after"] == before and tree(c.app) == original
    c.run_image(work / "restored", images["before"], b"")
    return result["target"]


def two_grants(work):
    c = Repair(work, SOURCE)
    for path in c.app.rglob("*.oil"):
        text = "// π\n" + path.read_text().replace("needs { native }", "needs{fs, native}")
        path.write_bytes(text.replace("\n", "\r\n").encode())
    c.relock()
    original = tree(c.app)
    before = c.inspect()
    policy = deepcopy(POLICY)
    policy["changes"][0]["new"] = ("// π\r\n    let number = route_number(zone);\r\n"
                                    "    print(wrap_add(number, argc()));\r\n    number")
    proposal = c.plan(before, policy)
    key = proposal["planSha256"]
    assert proposal["grants"] == ["args", "stdout"]
    c.call("apply", c.app, before, key, "--approve-effects", "stdout", error="approval")
    result = c.call("apply", c.app, before, key, "--approve-effects", "stdout,args")
    for name in PATHS[1:]:
        assert b"needs{fs, native, stdout, args}" in (c.app / name).read_bytes()
    for name in PATHS:
        assert b"\n" not in (c.app / name).read_bytes().replace(b"\r\n", b"")
    c.run_image(work / "dual", result["images"]["after"], b"102\n107\n")
    c.call("rollback", c.app, proposal["after"], key)
    assert tree(c.app) == original


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        target = exercise(Path(tmp) / "shipping")
        two_grants(Path(tmp) / "extra")
        print("Verified multi-package effect repairs, approvals, tests and byte-exact rollback on", target)
