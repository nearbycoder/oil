"""Drive the public CLI and replay its edits independently on disposable copies."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "tools/otransaction/otransaction"
PROJECT = ROOT / "tools/oproject/oproject"
WORK, HOST = Path(sys.argv[1]), sys.argv[2]
DEFS = json.loads((CLI.parent / "contract.schema.json").read_text())["$defs"]
SCRATCH = WORK / "temporary files"
SCRATCH.mkdir()


def shape(rule, value):
    """Check the frozen wire vocabulary on real examples, including nested inverse requests."""
    if "$ref" in rule:
        rule = DEFS[rule["$ref"].split("/")[-1]]
    if "const" in rule:
        assert value == rule["const"]
    if "enum" in rule:
        assert value in rule["enum"]
    if "type" not in rule:
        return
    types = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}
    assert type(value) is types[rule["type"]]
    if isinstance(value, dict):
        assert rule["additionalProperties"] is False
        assert set(rule["required"]) <= value.keys() <= rule["properties"].keys()
        for key, child in value.items():
            shape(rule["properties"][key], child)
    elif isinstance(value, list):
        assert rule.get("minItems", 0) <= len(value) <= rule.get("maxItems", len(value))
        for item in value:
            shape(rule["items"], item)
    elif isinstance(value, str):
        assert len(value) >= rule.get("minLength", 0) and re.search(rule.get("pattern", ""), value)
    elif type(value) is int:
        assert value >= rule["minimum"]


def tree(project):
    saved = {}
    for path in project.rglob("*"):
        st = path.lstat()
        saved[path.relative_to(project)] = (st.st_ino, st.st_mtime_ns,
                                            path.read_bytes() if path.is_file() else None)
    return saved


def cli(project, req=None, error=None, *, checked=False):
    mode = "describe" if req is None else "validate"
    data = req if isinstance(req, bytes) else json.dumps(req).encode()
    original = tree(project)
    flags = ["--checked"] if checked else []
    proc = subprocess.run([CLI, mode, project.name, *flags], cwd=WORK, input=data, capture_output=True,
                          env=dict(os.environ, TMPDIR=str(SCRATCH)), timeout=30)
    assert proc.returncode == (2 if error else 0), (error, proc.stdout[:800], proc.stderr)
    assert not proc.stderr and proc.stdout.count(b"\n") == 1
    assert tree(project) == original and not list(SCRATCH.iterdir())
    obj = json.loads(proc.stdout)
    assert obj["schema"] == ("oil.transaction.context.v1" if req is None else "oil.transaction.reply.v1")
    assert obj["ok"] is (error is None)
    shape(DEFS["refusal" if error else "context" if req is None else "reply"], obj)
    if req is not None and not error:
        shape(DEFS["request"], req)
    if not error:
        expected = flags or (req or {}).get("flags", [])
        assert obj.get("flags", []) == expected
        if req:
            assert obj["inverse"].get("flags", []) == expected
    if error:
        assert obj.keys() == {"schema", "ok", "error"} and obj["error"]["message"]
        assert obj["error"]["code"] == error, (error, obj)
    return obj


def describe(project):
    state = cli(project)["before"]
    assert state["target"] == HOST
    paths = [f["path"] for f in state["files"]]
    assert state["manifestSha256"] == sha256((project / "Oil.pack").read_bytes()).hexdigest()
    assert state["lockSha256"] == sha256((project / "Oil.lock").read_bytes()).hexdigest()
    digest = sha256()
    for f in state["files"]:
        contents = (project / f["path"]).read_bytes()
        assert f["sha256"] == sha256(contents).hexdigest()
        digest.update(f["path"].encode() + b"\0" + contents + b"\0")
    assert digest.hexdigest() == state["sessionSnapshot"]
    agent = json.loads(subprocess.check_output([ROOT / "tools/oagent/oagent", "context", project, "main"]))
    assert state["snapshot"] == agent["snapshot"]
    rows = state["declarations"]
    queries = [dict(mode="tests")] + [dict(mode="impact", id=i) for i in range(len(rows))]
    stream = "".join(json.dumps(dict(q, snapshot=digest.hexdigest())) + "\n" for q in queries)
    output = subprocess.check_output([WORK / "session", *paths], input=stream.encode(), cwd=project)
    tests, *answers = map(json.loads, output.splitlines())
    assert [dict(file=paths[t["file"]], name=t["name"]) for t in tests["declarations"]] == state["tests"]
    assert len(answers) == len(rows)
    for row, answer in zip(rows, answers):
        root, = [d for d in answer["declarations"] if d["distance"] == 0]
        assert row == {k: v for k, v in root.items() if k not in ("source", "distance")}
    if len(sys.argv) > 3:
        other = json.loads(subprocess.check_output([*sys.argv[3:5], *paths], cwd=project))
        assert other == {k: state[k] for k in ("sessionSnapshot", "declarations", "tests")}
    return state


def edit(project, state, name, old, new, file=None):
    row, = [d for d in state["declarations"] if d["name"] == name and (file is None or d["file"] == file)]
    src = (project / state["files"][row["file"]]["path"]).read_bytes()
    start = src.index(old.encode(), row["start"], row["end"])
    return dict(id=row["id"], file=row["file"], start=start, end=start + len(old.encode()), old=old, new=new)


def proposal(state, edits, **policy):
    intent = dict(kind="replace", reason="Exercise a checked edit", allowApiChange=False, effectChanges=[])
    intent.update(policy)
    return dict(schema="oil.transaction.request.v1", before=state, edits=edits, intent=intent)


def apply(project, reply):
    lock = project / "Oil.lock"
    assert lock.read_bytes() == reply["lock"]["before"].encode()
    # Use descending original offsets. No transaction driver code is imported.
    for e in reversed(reply["edits"]):
        path = project / reply["before"]["files"][e["file"]]["path"]
        src = path.read_bytes()
        assert src[e["start"]:e["end"]] == e["old"].encode()
        path.write_bytes(src[:e["start"]] + e["new"].encode() + src[e["end"]:])
    updated = subprocess.check_output([PROJECT, "lock", project])
    assert updated == reply["lock"]["after"].encode()
    lock.write_bytes(updated)
    assert cli(project)["before"] == reply["after"] == reply["inverse"]["before"]


def image(project, name):
    path = WORK / name
    subprocess.check_output([PROJECT, "build", project, "--must-use", "--strict-borrows", "-o", path])
    return sha256(path.read_bytes()).hexdigest(), subprocess.check_output([path])


def round_trip(project, req, label, output):
    reply = cli(project, req)
    assert reply["before"] == req["before"] and reply["intent"] == req["intent"]
    assert reply["edits"] == req["edits"] and reply["after"]["snapshot"] != req["before"]["snapshot"]
    copy = shutil.copytree(project, WORK / label)
    assert image(copy, label + ".before") == (reply["images"]["before"], output)
    apply(copy, reply)
    assert image(copy, label + ".after") == (reply["images"]["after"], output)
    cli(copy, req, "stale_snapshot")
    back = cli(copy, reply["inverse"])
    assert back["after"] == req["before"]
    assert back["images"] == dict(before=reply["images"]["after"], after=reply["images"]["before"])
    apply(copy, back)
    assert {k: row[2] for k, row in tree(copy).items()} == {k: row[2] for k, row in tree(project).items()}
    return reply


def invalid_requests(project, req):
    for data in (b"{", b"{}", b'{"a":1,"\\u0061":2}', b'{"x":"\xff"}', b'"\\ud800"'):
        cli(project, data, "invalid_request" if data == b"{}" else "invalid_json")
    cli(project, b" " * (16 * 1024 * 1024 + 1), "request_limit")
    cli(project, dict(req, schema="oil.transaction.request.v2"), "unsupported_version")
    cli(project, dict(req, extra=1), "invalid_request")
    cli(project, dict(req, intent=dict(req["intent"], reason=" ")), "invalid_request")
    cli(project, dict(req, edits=[]), "invalid_request")
    for key, code in (("target", "target"), ("snapshot", "stale_snapshot"),
                      ("sessionSnapshot", "stale_snapshot"), ("manifestSha256", "stale_lock"),
                      ("lockSha256", "stale_lock"), ("files", "stale_files"),
                      ("declarations", "stale_symbol"), ("tests", "stale_tests")):
        fake = deepcopy(req)
        value = fake["before"][key]
        if key == "declarations":
            value[0]["id"] = False  # Python's False == 0 is unsafe for IDs.
        elif isinstance(value, list):
            value.pop()
        else:
            fake["before"][key] = "0" * 64
        cli(project, fake, code)
    first = req["edits"][0]
    for changes, code in ((dict(file=True), "invalid_request"), (dict(file=1.0), "invalid_request"),
                          (dict(id=-1), "invalid_request"), (dict(new="x\0"), "invalid_request"),
                          (dict(start=0), "span"), (dict(end=first["start"] - 1), "span"),
                          (dict(file=0), "symbol"), (dict(id=999), "symbol"),
                          (dict(old="stale"), "old_text"), (dict(new=first["old"]), "empty_edit")):
        cli(project, dict(req, edits=[dict(first, **changes)]), code)
    cli(project, dict(req, edits=[first, first]), "overlap")
    cli(project, dict(req, edits=req["edits"][::-1]), "overlap")


def counter():
    project = shutil.copytree(ROOT / "examples/project", WORK / "counter project")
    state = describe(project)
    assert [f["package"] for f in state["files"]] == ["stock", "counter", "counter"]
    assert len(state["tests"]) == 3 and len(state["declarations"]) == 8

    def change(name, old, new):
        return edit(project, state, name, old, new)

    edits = [change("Receipt", "quantity: u64", "remaining: u64, limit: option<u64>"),
             change("receipt", "true, left", "true, left, none"),
             change("receipt", "false, missing", "false, missing, none"),
             change("test_shortfall", "quantity", "remaining"),
             change("main", "quantity", "remaining"),
             change("test_remaining", "quantity", "remaining")]
    req = proposal(state, edits, kind="migration", allowApiChange=True)
    invalid_requests(project, req)
    cli(project, proposal(state, edits, kind="migration"), "api")
    cli(project, proposal(state, edits[:1], kind="migration", allowApiChange=True), "check")
    cli(project, proposal(state, [change("test_shortfall", "== 5", "== 6")]), "tests")
    cli(project, proposal(state, [change("test_remaining", "test_remaining", "helper")]), "test_membership")
    moved = [change("test_shortfall", "test_shortfall", "test_remaining"),
             change("test_remaining", "test_remaining", "test_shortfall")]
    cli(project, proposal(state, moved, kind="migration", allowApiChange=True), "test_membership")
    round_trip(project, req, "migration", b"Remaining stock: 12\n")

    extra = [change("main", "stdout", "stdout, stderr")]
    delta = dict(file=2, name="main", before=["stdout"], after=["stdout", "stderr"])
    cli(project, proposal(state, extra), "effects")
    cli(project, proposal(state, extra, effectChanges=[dict(delta, file=1)]), "effects")
    reply = round_trip(project, proposal(state, extra, effectChanges=[delta]), "effects",
                       b"Remaining stock: 12\n")
    assert reply["inverse"]["intent"]["effectChanges"] == [
        dict(delta, before=delta["after"], after=delta["before"])]

    # A full set of passing test identities still permits a weakened assertion.
    # Demonstrate exactly what the independent output check catches.
    weak = [change("order", "wrap_sub(stock, requested)", "0"),
            change("test_remaining", "bill.quantity == 12", "true")]
    bad = cli(project, proposal(state, weak))
    copy = shutil.copytree(project, WORK / "weakened")
    apply(copy, bad)
    assert bad["before"]["tests"] == bad["after"]["tests"]
    digest, actual = image(copy, "weakened.image")
    assert digest == bad["images"]["after"] and actual != b"Remaining stock: 12\n"
    assert actual == b"Remaining stock: 0\n"

    vendor = project / "vendor/stock/order.oil"
    vendor.write_bytes(vendor.read_bytes().replace(b"quantity", b"Quantity"))
    cli(project, req, "lock")
    (project / "Oil.lock").write_bytes(subprocess.check_output([PROJECT, "lock", project]))
    cli(project, req, "stale_snapshot")
    vendor.write_bytes(b"// \xff\n" + vendor.read_bytes())
    (project / "Oil.lock").write_bytes(subprocess.check_output([PROJECT, "lock", project]))
    cli(project, error="invalid_utf8")


def private():
    project = WORK / "private"
    project.mkdir()
    (project / "Oil.pack").write_bytes(b"root p\npackage p\nsource left.oil\nsource right.oil\n")
    (project / "left.oil").write_bytes("""private fn adjust(x: u64) -> u64 {
    // π
    wrap_add(x, 1)
}
fn left() -> u64 { adjust(40) }
private fn test_hidden() -> bool { true }
fn test_left() -> bool { left() == 41 }
""".replace("\n", "\r\n").encode())
    (project / "right.oil").write_bytes(b"""private fn adjust(x: u64) -> u64 { wrap_add(x, 2) }
fn main() -> unit needs { stdout } { print(adjust(40)) }
fn test_right() -> bool { adjust(40) == 42 }
""")
    (project / "Oil.lock").write_bytes(subprocess.check_output([PROJECT, "lock", project]))
    state = describe(project)
    assert [t["name"] for t in state["tests"]] == ["test_left", "test_right"]
    a, b = [row for row in state["declarations"] if row["name"] == "adjust"]
    assert a["file"] == 0 and b["file"] == 1 and a["id"] != b["id"]
    rename = edit(project, state, "adjust", "adjust", "increment", file=0)
    comment = edit(project, state, "adjust", "π", "😀", file=0)
    call = edit(project, state, "left", "adjust", "increment")
    cli(project, proposal(state, [dict(rename, id=b["id"])]), "symbol")
    cli(project, proposal(state, [dict(comment, start=comment["start"] + 1)]), "span")
    cli(project, proposal(state, [dict(comment, end=comment["end"] - 1)]), "span")
    outside = dict(rename, start=a["start"], end=a["start"], old="", new="\n")
    cli(project, proposal(state, [outside]), "inverse")
    delete = dict(comment, new="")
    insert = dict(call, end=call["start"], old="", new="\n    ")
    round_trip(project, proposal(state, [delete, insert]), "splices", b"42\n")
    expose = edit(project, state, "test_hidden", "private ", "")
    cli(project, proposal(state, [expose]), "test_membership")
    reply = round_trip(project, proposal(state, [rename, comment, call]), "rename", b"42\n")
    assert reply["inverse"]["edits"][2]["start"] == call["start"] + 5
    assert reply["before"]["files"][1] == reply["after"]["files"][1]


def checked():
    project = WORK / "checked"
    project.mkdir()
    (project / "Oil.pack").write_text("root app\npackage app\nsource main.oil\n")
    source = project / "main.oil"
    source.write_text("""fn change(p:u64)->u64 needs{native}{borrow v=packed_slice(14,1);packed_set(15,0)}
fn test_count()->bool{true}
fn main()->unit{}
""")
    (project / "Oil.lock").write_bytes(subprocess.check_output([PROJECT, "lock", project]))
    state = cli(project, checked=True)["before"]
    assert state == cli(project)["before"]
    safe = proposal(state, [edit(project, state, "change", "15", "16")])
    for flags in (True, ["--strict-borrows"], [], ["--checked", "--checked"]):
        cli(project, dict(safe, flags=flags), "invalid_request")
    reply = cli(project, safe, checked=True)
    copy = shutil.copytree(project, WORK / "checked inverse")
    apply(copy, reply)
    # A checked inverse enforces the same policy when passed as plain JSON.
    assert cli(copy, reply["inverse"])["after"] == state

    unsafe = proposal(state, [edit(project, state, "change", "15", "p")])
    message = "cannot prove write disjoint from borrowed slice"
    assert message in cli(project, unsafe, "tests", checked=True)["error"]["message"]
    regular = cli(project, unsafe)
    apply(project, regular)
    assert message in cli(project, error="check", checked=True)["error"]["message"]
    assert message in cli(project, regular["inverse"], "tests", checked=True)["error"]["message"]


counter()
private()
checked()
print(f"Verified {HOST} transaction preconditions, API and effect changes, test membership, "
      "UTF-8 private edits, application output and inverse replay")
if len(sys.argv) > 3:
    print(f"Matched both {sys.argv[5]} Oil fact inventories under emulation")
