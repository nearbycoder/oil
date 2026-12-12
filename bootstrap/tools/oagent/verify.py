"""Exercise oagent through its public CLI, then independently apply and check its patches."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "tools/oagent/oagent"
PROJECT = ROOT / "tools/oproject/oproject"
EXAMPLE = ROOT / "examples/project"
FILES = ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"]
TESTS = ["test_exact_stock", "test_shortfall", "test_remaining"]


def run(cwd, *args, fail=False):
    # Exercise a relative temp directory through both nested tests.
    scratch = SCRATCH.name if cwd == WORK and args[0] == AGENT else str(SCRATCH)
    env = dict(os.environ, TMPDIR=scratch, GIT_CEILING_DIRECTORIES=str(WORK))
    # Keep the deliberately infinite test contained even if the driver regresses.
    with subprocess.Popen(args, cwd=cwd, env=env, start_new_session=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            out, err = proc.communicate(timeout=20)
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
    if fail:
        assert proc.returncode > 0, (args, out, err)
    else:
        assert proc.returncode == 0 and not err, (args, out, err)
    assert not list(SCRATCH.iterdir()), args
    return out


def tree(folder):
    """Catch added files, replacement inodes and write-then-restore edits too."""
    entries = {}
    for path in folder.rglob("*"):
        st = path.lstat()
        if path.is_symlink():
            content = os.readlink(path)
        else:
            content = path.read_bytes() if path.is_file() else None
        entries[path.relative_to(folder)] = st.st_ino, st.st_mode, st.st_mtime_ns, content
    return entries


def agent(folder, command, *args, failure=None, driver=AGENT):
    original = tree(folder)
    raw = run(WORK, driver, command, folder.name, *args, fail=failure is not None)
    assert tree(folder) == original, (command, args)
    assert raw.count(b"\n") == 1 and raw.endswith(b"\n"), raw
    data = json.loads(raw)
    assert data["schema"] == "oil.agent.v1" and data["ok"] is (failure is None), data
    if failure is not None:
        assert data["stage"] == failure and data["message"] and "patchSha256" not in data, data
    else:
        assert re.fullmatch("[0-9a-f]{64}", data["snapshot"]), data
    return data


def relock(folder):
    (folder / "Oil.lock").write_bytes(run(folder, PROJECT, "lock"))


def context(folder):
    first = agent(folder, "context", "order")
    assert first == agent(folder, "context", "order")
    impact = first["context"]
    assert (impact["mode"], impact["root"]) == ("impact", "order")
    assert (impact["total"], impact["matched"], impact["omitted"]) == (8, 5, 3)
    assert impact["files"] == FILES and impact["tests"] == TESTS
    rows = impact["declarations"]
    assert [r["name"] for r in rows] == ["order", TESTS[0], TESTS[1], "main", TESTS[2]]
    assert rows[3]["effects"] == ["stdout"]
    root = rows[0]
    source = (folder / FILES[root["file"]]).read_bytes()
    assert root["source"].encode() == source[root["start"]:root["end"]]
    deps = agent(folder, "context", "main", "--deps")
    assert deps["snapshot"] == first["snapshot"]
    graph = deps["context"]
    assert (graph["mode"], graph["root"], graph["tests"]) == ("deps", "main", [])
    assert [(r["name"], r["distance"]) for r in graph["declarations"]] == [
        ("Order", 2), ("order", 1), ("Receipt", 1), ("receipt", 1), ("main", 0)]
    missing = agent(folder, "context", "missing", failure="context")
    assert missing["detail"]["error"]["code"] == "missing_root"

    # A call in main selects a vendored function. Changing the selector
    # leaves both the snapshot digest and the entire selection intact.
    call = agent(folder, "context-position", "2", "4", "26")
    cursor = call["context"].pop("cursor")
    assert call == first and (cursor["kind"], cursor["name"]) == ("reference", "order")
    loc = cursor["location"]
    assert (loc["file"], loc["line"], loc["column"]) == (2, 4, 24)
    definition = agent(folder, "context-position", "2", "3", "4", "--deps")
    assert definition["context"].pop("cursor")["kind"] == "definition"
    assert definition == deps

    for code, *position in [
        ("invalid_position", "3", "1", "1"),
        ("invalid_position", "0", "one", "1"),
        ("no_symbol", "1", "1", "5"),
        ("unresolved_reference", "2", "6", "5", "--deps"),
    ]:
        result = agent(folder, "context-position", *position, failure="context")
        assert result["detail"]["error"]["code"] == code and result["snapshot"] == first["snapshot"]
    patch = WORK / "context.diff"
    for args in [("1", "6"), ("1", "6", "16", "--deps", "--deps"),
                 ("1", "6", "16", "--snapshot", first["snapshot"], "-o", patch)]:
        agent(folder, "context-position", *args, failure="usage")
    assert not os.path.lexists(patch)
    agent(folder, "context", "--position", failure="usage")
    return first["snapshot"]


def constant_context(folder):
    source = folder / FILES[2]
    definitions = b"use receipt;\nconst REQUESTED:u64=8;\nconst AVAILABLE:u64=REQUESTED+12;"
    body = source.read_bytes().replace(b"use receipt;", definitions)
    source.write_bytes(body.replace(b"order(20, 8)", b"order(AVAILABLE, REQUESTED)"))
    relock(folder)
    impact = agent(folder, "context", "AVAILABLE")
    rows = impact["context"]["declarations"]
    assert [(r["name"], r["distance"]) for r in rows] == [
        ("AVAILABLE", 0), ("main", 1), ("test_remaining", 1)]
    assert rows[0]["kind"] == "const" and rows[0]["signature"] == "const AVAILABLE: u64 = REQUESTED + 12;"
    assert impact["context"]["tests"] == ["test_remaining"]
    call = agent(folder, "context-position", "2", "6", "31")
    assert call["context"].pop("cursor")["kind"] == "reference" and call == impact
    deps = agent(folder, "context", "AVAILABLE", "--deps")
    assert deps["snapshot"] == impact["snapshot"]
    assert [(r["name"], r["distance"]) for r in deps["context"]["declarations"]] == [
        ("REQUESTED", 1), ("AVAILABLE", 0)]


def callback_context(folder):
    source = folder / FILES[2]
    helpers = (b"fn keep(x:u64)->u64{x}\nfn apply(f:fn(u64)->u64,x:option<u64>)->u64{\n"
               b"    match x{some(n){f(n)}none{0}}\n}\n\n")
    body = source.read_bytes().replace(b"fn main", helpers + b"fn main")
    source.write_bytes(body.replace(b"order(20, 8)", b"order(20, apply(keep, some(8)))"))
    relock(folder)
    result = agent(folder, "context", "main", "--deps")
    rows = {r["name"]: r for r in result["context"]["declarations"]}
    assert rows["apply"]["signature"] == "fn apply(f: fn(u64) -> u64, x: option<u64>) -> u64"
    assert rows["keep"]["distance"] == rows["apply"]["distance"] == 1
    target = agent(folder, "context-position", "2", "9", "41")
    assert target["snapshot"] == result["snapshot"]
    assert target["context"]["root"] == "keep" and target["context"]["tests"] == ["test_remaining"]
    # The receiver's indirect call and the option pattern are local.
    for col in ("14", "21"):
        error = agent(folder, "context-position", "2", "5", col, failure="context")
        assert error["detail"]["error"]["code"] == "no_symbol"


def verify_patch(folder, snapshot, name, expected, *args):
    patch = WORK / (name + " changes.diff")
    data = agent(folder, *args, "--snapshot", snapshot, "-o", patch.name)
    assert data["snapshot"] == snapshot and data["stage"] == "publish", data
    assert data["patchSha256"] == sha256(patch.read_bytes()).hexdigest()
    applied = shutil.copytree(folder, WORK / name)
    run(applied, "git", "apply", "--check", patch)
    run(applied, "git", "apply", patch)
    for path in FILES:
        assert (applied / path).read_bytes() == expected[path], path
    assert (applied / "Oil.pack").read_bytes() == (folder / "Oil.pack").read_bytes()
    assert (applied / "Oil.lock").read_bytes() == run(applied, PROJECT, "lock")
    baseline = WORK / (name + "-baseline.json")
    images = []
    for key, project in [("before", folder), ("after", applied)]:
        guard = ["--baseline", baseline] if key == "after" else []
        raw = run(project, PROJECT, "test", "--timeout", "5", *guard)
        if key == "before":
            baseline.write_bytes(raw)
        tests = json.loads(raw)
        assert data[key] == tests and tests["locked"], data
        assert [t["name"] for t in tests["suite"]["tests"]] == TESTS
        image = WORK / (name + "-" + key)
        run(project, PROJECT, "build", "-o", image)
        images.append(image.read_bytes())
    assert images[0] == images[1]
    assert data["imageSha256"] == sha256(images[0]).hexdigest()
    assert data["after"]["baseline"] == {
        "ok": True, "required": 3, "discovered": 3, "missing": [], "added": []}
    return applied


def edits(folder, snapshot):
    stock = {path: (folder / path).read_bytes() for path in FILES}
    # Pick a match pattern in receipt.oil. The definition and constructor
    # are in the vendor package, as is another match.
    variant = agent(folder, "context-position", "1", "6", "16")
    assert variant["snapshot"] == snapshot
    assert (variant["context"]["cursor"]["name"], variant["context"]["root"]) == ("Filled", "Order")
    expected = {path: body.replace(b"Filled", b"Reserved") for path, body in stock.items()}
    verify_patch(folder, variant["snapshot"], "variant", expected,
                 "rename-position", "1", "6", "16", "Reserved")

    expected = stock.copy()
    expected[FILES[1]] = (stock[FILES[1]]
                          .replace(b"Receipt(true, left)", b"Receipt(filled: true, quantity: left)")
                          .replace(b"Receipt(false, missing)", b"Receipt(filled: false, quantity: missing)"))
    labeled = verify_patch(folder, snapshot, "labeled", expected, "label", "Receipt")
    updated = agent(labeled, "context", "Receipt")["snapshot"]
    assert updated != snapshot
    unchanged = reject(labeled, updated, "label", "Receipt", stage="label")
    assert "empty" in unchanged["message"].lower(), unchanged

    # Put the exact call spelling in a string and comment. Preserve CRLF,
    # the original use directive and the unterminated last line as well.
    def decorate(body):
        body = body.replace(b"Short by:", b"order(20, 8) Short by:")
        return b"// order(20, 8)\r\n" + body.rstrip(b"\n").replace(b"\n", b"\r\n")

    (folder / FILES[2]).write_bytes(decorate(stock[FILES[2]]))
    relock(folder)
    token = agent(folder, "context", "order")["snapshot"]
    expected = {path: body.replace(b"order(", b"reserve_items(") for path, body in stock.items()}
    expected[FILES[2]] = decorate(expected[FILES[2]])
    verify_patch(folder, token, "function", expected, "rename", "order", "reserve_items")


def reject(folder, snapshot, *args, stage="rename", driver=AGENT):
    patch = WORK / "rejected.diff"
    result = agent(folder, *args, "--snapshot", snapshot, "-o", patch, failure=stage, driver=driver)
    assert not os.path.lexists(patch), result
    return result


def invalid_edits(folder, snapshot):
    for code, *args in [
        ("rename_conflict", "rename", "order", "receipt"),
        ("usage", "rename", "order", "bad-name"),
        ("reserved_name", "rename", "order", "main"),
        ("test_identity", "rename", "test_remaining", "helper"),
        ("test_identity", "rename", "test_shortfall", "test_other"),
        ("test_identity", "rename", "order", "test_order"),
        ("test_identity", "rename-position", "2", "9", "4", "hidden"),
        ("rename_not_found", "rename-position", "1", "1", "5", "hidden"),
        ("invalid_position", "rename-position", "3", "1", "1", "hidden"),
    ]:
        result = reject(folder, snapshot, *args)
        assert result["detail"]["error"]["code"] == code, result
    rename = ("rename", "order", "reserve")
    reject(folder, "z" * 64, *rename, stage="usage")
    reject(folder, snapshot, *rename, "--timeout", "0", stage="usage")
    patch = WORK / "missing-token.diff"
    agent(folder, *rename, "-o", patch, failure="usage")
    assert not os.path.lexists(patch)

    output = WORK / "existing"
    output.mkdir()
    keep = output / "keep.diff"
    keep.write_bytes(b"do not replace")
    (output / "empty").mkdir()
    for target in ("keep.diff", "missing", "empty"):
        (output / ("link-" + target)).symlink_to(target)
    original = tree(output)
    for path in list(output.iterdir()) + [folder / "Oil.lock"]:
        agent(folder, *rename, "--snapshot", snapshot, "-o", path, failure="usage")
        assert tree(output) == original, path


def stale(folder, snapshot):
    rename = ("rename", "order", "reserve")
    lock = folder / "Oil.lock"
    lock.write_bytes(lock.read_bytes() + b"\n")
    agent(folder, "context", "order", failure="pack")
    agent(folder, "context-position", "2", "4", "24", failure="pack")
    reject(folder, snapshot, *rename, stage="pack")
    relock(folder)
    # A same-size edit outside this declaration leaves the rename sites
    # in place. Relocking makes it valid input but cannot revive the token.
    receipt = folder / FILES[1]
    original = receipt.read_bytes()
    receipt.write_bytes(original.replace(b"remaining", b"available"))
    assert receipt.stat().st_size == len(original) and receipt.read_bytes() != original
    agent(folder, "context", "order", failure="pack")
    reject(folder, snapshot, *rename, stage="pack")
    relock(folder)
    current = agent(folder, "context", "order")["snapshot"]
    assert current != snapshot
    assert agent(folder, "context-position", "2", "4", "24")["snapshot"] == current
    rejected = reject(folder, snapshot, *rename, stage="snapshot")
    assert rejected["snapshot"] == current
    reject(folder, snapshot, "rename-position", "1", "6", "16", "Reserved", stage="snapshot")
    manifest = folder / "Oil.pack"
    manifest.write_bytes(manifest.read_bytes() + b"# manifest only\n")
    relock(folder)
    assert agent(folder, "context", "order")["snapshot"] != current
    reject(folder, current, *rename, stage="snapshot")

    # A resolvable call with a bad argument must still fail compiler checks.
    source = folder / FILES[2]
    source.write_bytes(source.read_bytes().replace(b"order(20, 8)", b"order(true, 8)", 1))
    relock(folder)
    failure = agent(folder, "context-position", "2", "4", "24", failure="check")
    assert not failure["detail"]["ok"]


def failed_tests(folder):
    source = folder / FILES[2]
    original = source.read_bytes()
    for condition in (b"false", b"while true {}; true"):
        source.write_bytes(original.replace(b"bill.filled && bill.quantity == 12", condition))
        relock(folder)
        token = agent(folder, "context", "order")["snapshot"]
        failure = reject(folder, token, "rename", "order", "reserve", "--timeout", "1", stage="baseline")
        before = failure["detail"]
        assert not before["ok"] and before["stage"] == "test", failure
        if condition == b"false":
            assert before["suite"]["failed"] == 1
            assert before["suite"]["tests"][-1]["diagnostic"]["code"] == "E081"
        else:
            assert before["timedOut"] and before["timeoutSeconds"] == 1


def bad_candidates(folder, snapshot):
    # Exercise the checks *after* planning. Only replace the Oil helper
    # that emits the candidate, keeping the real tests and compiler.
    root = WORK / "toolchain"
    driver = shutil.copytree(AGENT.parent, root / "tools/oagent") / "oagent"
    for name in ("seeds", "lib", "tools/opack", "tools/oindex", "tools/olint", "tools/oproject"):
        (root / name).symlink_to(ROOT / name)

    def candidate(old, new, stage):
        lines = ["fn main() -> unit needs { native, stdout } {"]
        for path in FILES:
            source = (folder / path).read_text().replace("order(", "reserve(")
            for field in (path, source.replace(old, new)):
                lines.append(f"out({json.dumps(field)}); out_byte(0);")
        lines.append("out_byte(0); flush() }")
        driver.with_name("rewrite.oil").write_text("\n".join(lines))
        token = agent(folder, "context", "order", driver=driver)["snapshot"]
        assert token != snapshot
        rename = ("rename", "order", "reserve")
        reject(folder, snapshot, *rename, stage="snapshot", driver=driver)
        return reject(folder, token, *rename, stage=stage, driver=driver)

    removed = candidate("test_remaining", "hidden_remaining", "test")["detail"]
    assert removed["stage"] == "baseline" and removed["baseline"]["missing"][0]["name"] == TESTS[-1]
    failed = candidate("== 12", "== 13", "test")["detail"]
    assert failed["stage"] == "test" and failed["suite"]["failed"] == 1
    changed = candidate("Remaining stock:", "Unexpected output:", "build")
    assert "executable" in changed["message"]


with tempfile.TemporaryDirectory() as tmp:
    WORK = Path(tmp).resolve()
    SCRATCH = WORK / "temporary files"
    SCRATCH.mkdir()
    app = shutil.copytree(EXAMPLE, WORK / "stock counter $(false)")
    snapshot = context(app)
    constant_context(shutil.copytree(EXAMPLE, WORK / "constants"))
    callback_context(shutil.copytree(EXAMPLE, WORK / "callbacks"))
    invalid_edits(app, snapshot)
    bad_candidates(app, snapshot)
    edits(app, snapshot)
    stale(shutil.copytree(EXAMPLE, WORK / "stale"), snapshot)
    failed_tests(shutil.copytree(EXAMPLE, WORK / "failures"))
    print("Verified locked contexts, renames, record labels, executable bytes, stale inputs and test deadlines")
