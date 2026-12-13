"""Exercise the public commands on disposable copies. Count exact stdout, including LF."""
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
RUN = TOOLS / "oproject/oproject"
MIGRATE = TOOLS / "omigrate"
FLAGS = ["--must-use", "--strict-borrows"]
BUDGET = 1024


def sha(data):
    return sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def tree(project):
    return {str(f.relative_to(project)): (f.stat().st_mode, f.read_bytes() if f.is_file() else None)
            for f in project.rglob("*")}


def check(*argv):
    return subprocess.run(argv, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=60).stdout


class Client:
    def __init__(self, work, source):
        self.app = shutil.copytree(source, work / "locked project")
        self.store = work / "private"
        self.lines = {}

    def call(self, *args, data=b"", error=None, measure=None, budget=BUDGET, store=None):
        original = tree(self.app)
        env = dict(os.environ, OCHANGE_DIR=str(store or self.store))
        p = subprocess.run([HERE / "ochange", *args], input=data, capture_output=True, env=env, timeout=90)
        assert p.returncode == (2 if error else 0) and not p.stderr, (args, p.stdout[:512], p.stderr)
        reply = json.loads(p.stdout)
        assert reply["ok"] is (not error) and p.stdout == encode(reply) + b"\n"
        if error or args[0] not in ("apply", "rollback"):
            assert original == tree(self.app), args
        if error:
            assert reply["error"]["code"] == error, (args, reply)
            assert len(p.stdout) <= 256
        if not error and args[0] in ("page", "show", "diagnostic"):
            assert reply["schema"] == "oil.change.page.v1" and len(p.stdout) <= budget
            key, index = {"page": ("snapshot", 2), "show": ("planSha256", 1),
                          "diagnostic": ("diagnosticSha256", 1)}[args[0]]
            assert reply[key] == args[index]
        else:
            assert reply["schema"] == "oil.change.v1" and len(p.stdout) <= 512
        if measure:
            self.lines.setdefault(measure, []).append(p.stdout)
        return reply

    def pages(self, *args, measure=None, budget=BUDGET):
        rows, text, parts = [], [], []
        extra = [] if budget == BUDGET else ["--budget", str(budget)]
        seen = set()
        while True:
            reply = self.call(*args, *extra, measure=measure, budget=budget)
            if "text" in reply:
                text.append(reply["text"])
            elif "fragment" in reply:
                parts.append(reply["fragment"])
                if not reply["more"]:
                    rows.append(json.loads("".join(parts)))
                    parts.clear()
            else:
                assert not parts
                rows.extend(reply["rows"])
            cursor = reply["next"]
            if cursor is None:
                assert not parts and not (text and rows)
                return "".join(text) if text else rows
            assert cursor not in seen
            seen.add(cursor)
            extra = ["--budget", str(budget), "--cursor", cursor]

    def report(self, key):
        path = self.store / (key + ".json")
        raw = path.read_bytes()
        assert sha(raw) == key and path.stat().st_mode & 0o777 == 0o600
        assert self.store.stat().st_mode & 0o777 == 0o700
        return json.loads(raw)


def mixer(sequence, changed):
    level, muted = 2, False
    events = []
    for byte in sequence:
        key = byte - 48
        event = dict(id=key)
        if not 0 <= key <= 9:
            event = dict(byte=byte, error="invalid")
        elif key == 3:
            muted = not muted
            event["action"] = dict(setMuted=muted)
        elif key in (1, 2) or (key == 4 and changed):
            new = {1: level - 1, 2: level + 1, 4: 2}[key]
            if muted or not 0 <= new <= 5:
                event["error"] = "disabled"
            else:
                level = new
                event["action"] = dict(setLevel=level)
        else:
            event["error"] = "missing"
        event["state"] = dict(level=level, muted=muted)
        events.append(event)
    return dict(events=events, final=dict(level=level, muted=muted))


def behavior(work, app, case, stage, tx, compiler):
    changed = stage == "after"
    baseline = work / "baseline.json"
    guard = [] if stage == "before" else ["--baseline", baseline]
    raw = check(RUN, "test", app, *FLAGS, "--timeout", "5", *guard)
    suite = json.loads(raw)
    assert suite["ok"] and suite["locked"] and suite["suite"]["passed"] == 4
    assert [dict(file=t["file"], name=t["name"]) for t in suite["suite"]["tests"]] == tx["before"]["tests"]
    if not guard:
        baseline.write_bytes(raw)
    binary = work / stage
    build = json.loads(check(RUN, "build", app, *FLAGS, "-o", binary))
    assert sha(binary.read_bytes()) == build["artifact"]["sha256"] == tx["images"]["after" if changed else "before"]
    out = check(binary)
    if case == "route":
        assert out == (b"12\n12\n" if changed else b"12\n16\n")
        if changed:
            observer = work / "observer"
            files = [app / "vendor/routes/model.oil", app / "src/editor.oil", MIGRATE / "observe.oil"]
            check(compiler, "check", "--json", "--all", *FLAGS, *files)
            check(compiler, "build", *FLAGS, *files, "-o", observer)
            assert check(observer) == runpy.run_path(str(MIGRATE / "verify.py"))["oracle"]()
    else:
        assert json.loads(out) == mixer(b"2431931" if changed else b"231931", changed)
        cases = [b"", b"231931", b"22243434", b"14x4"]
        for prefix in (b"11", b"1", b"", b"2", b"22", b"222"):
            for mute in (b"", b"3"):
                cases.extend(prefix + mute + bytes([key]) for key in b"0123456789")
        actual = check(binary, *cases)
        assert [json.loads(line) for line in actual.splitlines()] == [mixer(seq, changed) for seq in cases]
        out += actual
    return sha(out)


def refuse(c, spec, plan, key):
    p, s = c.app, plan["transaction"]["before"]["snapshot"]
    c.call("inspect", p, error="unsafe_store", store=p / "reports")
    c.call("apply", p, key, error="usage")
    c.call("apply", p, s, "../plan", error="usage")
    c.call("page", p, s, "files", "--budget", "255", error="invalid_budget")
    c.call("page", p, s, "files", "--budget", "65537", error="invalid_budget")
    c.call("plan", p, s, data=b'{"x":0,"x":1}', error="invalid_json")
    c.call("plan", p, s, data=encode(dict(spec, changes=[dict(spec["changes"][0], old="absent string")])),
           error="old_text")
    c.call("validate", p, s, "0" * 64, error="missing_report")
    malformed = encode(dict(schema=plan["schema"]))
    (c.store / (sha(malformed) + ".json")).write_bytes(malformed)
    c.call("apply", p, s, sha(malformed), error="invalid_report")
    path = c.store / (key + ".json")
    path.write_bytes(encode(plan) + b" ")
    c.call("apply", p, s, key, error="report_changed")
    path.write_bytes(encode(plan))
    forged = encode(dict(plan, diff=""))
    (c.store / (sha(forged) + ".json")).write_bytes(forged)
    c.call("apply", p, s, sha(forged), error="plan_changed")
    cursor = c.call("show", key, "diff", "--budget", "256", budget=256)["next"]
    c.call("show", key, "edits", "--cursor", cursor, error="invalid_cursor")
    assert c.pages("show", key, "policy", budget=256) == [spec]
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        c.call("apply", p, s, key, error="busy")
    finally:
        os.close(fd)
    (p / ".omigrate").mkdir()
    c.call("inspect", p, error="recovery_required")
    (p / ".omigrate").rmdir()
    if spec["schema"] == "oil.migrate.field.v1":
        c.call("page", p, s, "source", "selected", error="ambiguous_name")
        for d in plan["transaction"]["before"]["declarations"]:
            if d["name"] == "selected":
                path = plan["transaction"]["before"]["files"][d["file"]]["path"]
                text = c.pages("page", p, s, "source", "transit::" + path + "::selected", budget=256)
                assert text.encode() == (p / path).read_bytes()[d["start"]:d["end"]]
        c.call("plan", p, s, data=encode(dict(spec, allowApiChange=False)), error="api")
        edit = dict(file="src/main.oil", name="main", old="stdout", new="stdout, stderr")
        effect = dict(file=2, name="main", before=["stdout"], after=["stdout", "stderr"])
        allowed = dict(spec, changes=[edit], effectChanges=[effect])
        approved = c.call("plan", p, s, data=encode(allowed))
        assert approved["effectChanges"] == 1
        assert c.pages("show", approved["planSha256"], "effects") == [effect]
    else:
        for name, old, new, error in [
            ("test_endpoints", "false", "true", "test_edit"),
            ("main", "args, stdout", "args, stdout, stderr", "effects"),
            ("adjust", "err(ClickError.Missing(id))", "err(ClickError.Disabled(id))", "tests"),
        ]:
            file = "src/main.oil" if name == "main" else "src/mixer.oil"
            request = dict(spec, changes=[dict(file=file, name=name, old=old, new=new)])
            reply = c.call("plan", p, s, data=encode(request), error=error)
            if error == "tests":
                rows = c.pages("diagnostic", reply["error"]["diagnosticSha256"])
                assert rows[0]["name"] == "test_missing_while_muted" and not rows[0]["ok"]


def cycle(work, case, source, policy, name, extra):
    c = Client(work, source)
    p = c.app
    old = tree(p)
    spec = json.loads(policy.read_bytes())
    info = c.call("inspect", p, measure="inspect")
    s = info["snapshot"]
    assert info["sourceBytes"] == sum(len(data) for path, (_, data) in old.items() if path.endswith(".oil"))
    compiler = TOOLS.parent / "seeds" / ("oil-" + info["target"])
    selected = {}
    for view in ("source", "refs", "impact", "tests", "effects"):
        target = [] if view == "effects" else [name]
        selected[view] = c.pages("page", p, s, view, *target, measure="page " + view)
    if case == "route":
        invalid = dict(spec, type="option<bool>")
    else:
        invalid = json.loads(policy.read_text().replace("ok(Level(2))", "ok(Level(42))"))
    error = c.call("plan", p, s, data=encode(invalid), error="check", measure="invalid plan")["error"]
    detail = c.report(error["diagnosticSha256"])
    assert detail["snapshot"] == s and detail["policySha256"] == sha(encode(invalid))
    problem = c.pages("diagnostic", error["diagnosticSha256"], measure="diagnostic")
    assert problem[0]["file"] in ("vendor/routes/model.oil", "src/mixer.oil") and problem[0]["line"] > 0

    reply = c.call("plan", p, s, data=policy.read_bytes(), measure="plan")
    key, after = reply["planSha256"], reply["after"]
    plan = c.report(key)
    tx = plan["transaction"]
    before = tx["before"]
    assert info["target"] == plan["checks"]["target"] and plan["checks"]["flags"] == FLAGS
    assert plan["checks"]["compilerSha256"] == sha(compiler.read_bytes())
    assert s == reply["before"] == before["snapshot"] and after == tx["after"]["snapshot"]
    assert reply["planBytes"] == len(encode(plan)) and spec == plan["policy"]
    assert reply["tests"] == 4 and reply["edits"] == (6 if case == "route" else 2)
    assert reply["changed"] == len(before["files"]) + 1
    assert selected["tests"] == before["tests"] == tx["after"]["tests"]
    assert selected["effects"] and selected["impact"] and selected["refs"]
    root, = [d for d in before["declarations"] if d["name"] == name.split("::")[-1]]
    assert selected["source"].encode() == old[before["files"][root["file"]]["path"]][1][root["start"]:root["end"]]
    for ref in selected["refs"]:
        assert ref[1] == root["id"] and old[before["files"][ref[2]]["path"]][1][ref[3]:ref[4]] == ref[8].encode()
    for view, expected in (("diff", plan["diff"]), ("tests", before["tests"]),
                           ("effects", []), ("inverse", tx["inverse"]["edits"])):
        assert c.pages("show", key, view, measure="show " + view) == expected
    if extra:
        refuse(c, spec, plan, key)
        assert c.pages("show", key, "checks")[0]["images"] == tx["images"]
        assert c.pages("show", key, "files") == [f["path"] for f in before["files"]] + ["Oil.lock"]
        assert c.pages("show", key, "impact")
        assert c.pages("show", key, "edits") == tx["edits"]
        assert c.pages("page", p, s, "deps", "main")
        assert len(c.pages("page", p, s, "files")) == len(before["files"])
        assert c.pages("page", p, s, "symbols", str(root["id"]))[0]["signature"] == root["signature"]

    validation = c.call("validate", p, s, key, measure="validate")
    outputs = [behavior(work, p, case, "before", tx, compiler)]
    applied = c.call("apply", p, s, key, measure="apply")
    assert applied == dict(validation, command="apply") and applied["images"] == tx["images"]
    assert c.call("inspect", p)["snapshot"] == after
    c.call("apply", p, s, key, error="stale_snapshot", measure="stale apply")
    c.call("page", p, s, "tests", error="stale_snapshot")
    c.call("plan", p, s, data=policy.read_bytes(), error="stale_snapshot")
    c.call("rollback", p, s, key, error="stale_snapshot")
    if extra:
        # A new valid lock is still a different input to the inverse.
        other = Client(work / "concurrent", p)
        main = other.app / "src/main.oil"
        main.write_bytes(main.read_bytes() + "// intervening edit π\n".encode())
        other.store = c.store
        other.call("rollback", other.app, after, key, error="lock")
        (other.app / "Oil.lock").write_bytes(check(RUN, "lock", other.app))
        other.call("rollback", other.app, after, key, error="stale_snapshot")
    outputs.append(behavior(work, p, case, "after", tx, compiler))
    inverse = json.loads(subprocess.check_output([TOOLS / "otransaction/otransaction", "validate", p],
                                                 input=encode(tx["inverse"]), timeout=90))
    assert inverse["after"] == before and inverse["lock"]["after"] == tx["lock"]["before"]
    back = c.call("rollback", p, after, key, measure="rollback")
    assert back["before"] == after and back["after"] == s and back["images"] == inverse["images"]
    assert tree(p) == old
    assert outputs[0] == behavior(work, p, case, "restored", tx, compiler) != outputs[1]
    assert tree(p) == old
    return c.lines, dict(selector=name, sourceBytes=info["sourceBytes"], planBytes=reply["planBytes"],
                         planSha256=key, images=tx["images"], stdoutSha256=outputs, checks=plan["checks"])


def main():
    os.umask(0o077)
    report = dict(schema="oil.change.verification.v1", budget=BUDGET, repetitions=2,
                  projectCheck=["check", "--json"], cases={})
    for case, source, policy, name in [
        ("route", MIGRATE / "route", MIGRATE / "speed-limit.json", "routes::Route"),
        ("events", TOOLS.parent / "examples/events", HERE / "reset.json", "events::adjust"),
    ]:
        with tempfile.TemporaryDirectory() as work:
            lines, facts = cycle(Path(work), case, source, policy, name, True)
        with tempfile.TemporaryDirectory() as work:
            assert cycle(Path(work), case, source, policy, name, False) == (lines, facts)
        facts["replies"] = {k: dict(bytes=list(map(len, v)), sha256=sha(b"".join(v))) for k, v in lines.items()}
        report["cases"][case] = facts
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
