"""Exercise oagent through its public CLI, then independently apply and check its patches."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
from string import Template
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "tools/oagent/oagent"
PROJECT = ROOT / "tools/oproject/oproject"
EXAMPLE = ROOT / "examples/project"
FILES = ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"]
TESTS = ["test_exact_stock", "test_shortfall", "test_remaining"]


def guest_drivers(target, emulator):
    # Bash cannot launch foreign binaries directly without binfmt. Use
    # disposable launchers for the guest seed, helpers and test runners.
    # Leave application images untouched for the byte and digest checks.
    root = WORK / "guest"
    for tool in ("oagent", "opack", "oproject"):
        shutil.copytree(ROOT / "tools" / tool, root / "tools" / tool)
    for path in ("lib", "targets", "tools/oindex", "tools/olint"):
        (root / path).symlink_to(ROOT / path)
    cpu = {"linux-arm64": "aarch64", "linux-x64": "x86_64"}[target]
    uname = root / "uname"
    uname.write_text(f"#!/bin/sh\necho Linux {cpu}\n")
    uname.chmod(0o700)
    os.environ["PATH"] = str(root) + os.pathsep + os.environ["PATH"]
    launcher = root / "seeds" / f"oil-{target}"
    launcher.parent.mkdir()
    launcher.write_text(f"""#!/usr/bin/env bash
set -eu
emu={shlex.quote(emulator)}
seed={shlex.quote(str(ROOT / "seeds" / launcher.name))}
if [[ $1 != build ]]; then exec "$emu" "$seed" "$@"; fi
"$emu" "$seed" "$@"
while [[ $1 != -o ]]; do shift; done
case ${{2##*/}} in
    opack|context|label|rewrite|suite|tests)
        mv "$2" "$2.elf"
        printf '#!/usr/bin/env bash\\n# %s\\nexec %q "$0.elf" "$@"\\n' "$(sha256sum <"$2.elf")" "$emu" >"$2"
        chmod +x "$2" ;;
esac
""")
    launcher.chmod(0o700)
    return root / "tools/oagent/oagent", root / "tools/oproject/oproject"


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
        assert proc.returncode == 2, (args, proc.returncode, out, err)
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


def agent(folder, command, *args, failure=None, driver=None):
    original = tree(folder)
    raw = run(WORK, driver or AGENT, command, folder.name, *args, fail=failure is not None)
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


def verify_patch(folder, snapshot, name, expected, *args, tests=TESTS, test_files=None):
    patch = WORK / (name + " changes.diff")
    data = agent(folder, *args, "--snapshot", snapshot, "-o", patch.name)
    assert data["snapshot"] == snapshot and data["stage"] == "publish", data
    assert data["patchSha256"] == sha256(patch.read_bytes()).hexdigest()
    applied = shutil.copytree(folder, WORK / name)
    run(applied, "git", "apply", "--check", patch)
    run(applied, "git", "apply", patch)
    for path in expected:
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
        report = json.loads(raw)
        assert data[key] == report and report["locked"], data
        assert [t["name"] for t in report["suite"]["tests"]] == tests
        if test_files is not None:
            assert [t["file"] for t in report["suite"]["tests"]] == test_files
        image = WORK / (name + "-" + key)
        run(project, PROJECT, "build", "-o", image)
        images.append(image.read_bytes())
    assert images[0] == images[1]
    assert data["imageSha256"] == sha256(images[0]).hexdigest()
    assert data["after"]["baseline"] == {
        "ok": True, "required": len(tests), "discovered": len(tests), "missing": [], "added": []}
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


def reject(folder, snapshot, *args, stage="rename", driver=None):
    patch = WORK / "rejected.diff"
    result = agent(folder, *args, "--snapshot", snapshot, "-o", patch, failure=stage, driver=driver)
    assert not os.path.lexists(patch), result
    return result


def private_functions(target, runner):
    # Imports reverse the manifest order. Each adjust is a callback and
    # calls its own generic pick. Only the right callback reads FACTOR.
    folder = WORK / "private helpers"
    folder.mkdir()
    names = ["left.oil", "right.oil", "main.oil"]
    files = {p: (ROOT / "tests/private-functions" / p).read_bytes() for p in names}
    files["left.oil"] += b"\nfn test_left()->bool{left(21)==22 && adjust(3)==4}\n"
    files["right.oil"] += b"\nfn test_right()->bool{right(21)==42 && adjust(3)==6} // adjust(3)\n"
    for path, content in files.items():
        (folder / path).write_bytes(content)
    (folder / "Oil.pack").write_text("root pair\npackage pair\nsource main.oil\nsource right.oil\nsource left.oil\n")
    relock(folder)
    main = agent(folder, "context", "main", "--deps")
    assert main["target"] == target and main["context"]["files"] == names
    snapshot = main["snapshot"]
    rows = main["context"]["declarations"]
    helpers = [r for r in rows if r["signature"].startswith("private fn ")]
    assert [(r["file"], r["name"], r["distance"]) for r in helpers] == [
        (0, "pick", 3), (0, "adjust", 2), (1, "adjust", 2), (1, "pick", 3)]
    assert len({r["id"] for r in helpers}) == 4
    for failure in (agent(folder, "context", "adjust", failure="context"),
                    agent(folder, "context", "adjust", "--deps", failure="context"),
                    reject(folder, snapshot, "rename", "adjust", "increase")):
        assert failure["snapshot"] == snapshot
        error = failure["detail"]["error"]
        assert (error["code"], error["file"]) == ("ambiguous_name", "right.oil"), error

    tests = ["test_left", "test_right"]
    for file, call, definition in [(0, "7", "5"), (1, "5", "7")]:
        path = names[file]
        ref = agent(folder, "context-position", str(file), call, "33")
        decl = agent(folder, "context-position", str(file), definition, "12")
        assert ref["context"].pop("cursor")["kind"] == "reference"
        assert decl["context"].pop("cursor")["kind"] == "definition"
        assert ref == decl and ref["snapshot"] == snapshot
        impact = ref["context"]
        assert impact["root"] == "adjust" and impact["tests"] == [tests[file]]
        assert {(r["file"], r["name"], r["distance"]) for r in impact["declarations"]} == {
            (file, "adjust", 0), (file, Path(path).stem, 1), (file, tests[file], 1), (2, "main", 2)}
        root, = [r for r in impact["declarations"] if not r["distance"]]
        helper, = [r for r in helpers if r["name"] == "adjust" and r["file"] == file]
        assert root["id"] == helper["id"]
        assert root["source"].encode() == files[path][root["start"]:root["end"]]
        deps = agent(folder, "context-position", str(file), call, "33", "--deps")["context"]
        assert {(r["file"], r["name"]) for r in deps["declarations"]} == (
            {(file, "adjust"), (file, "pick")} | ({(1, "FACTOR")} if file else set()))

    pos = ("rename-position", "1", "5", "33")
    for conflict in ("pick", "left"):
        result = reject(folder, snapshot, *pos, conflict)
        assert result["detail"]["error"]["code"] == "rename_conflict", result
    # Preserve the matching comment, both private modifiers and every byte
    # in the other inputs. A fresh name-only rename can restore the pair.
    expected = dict(files)
    expected["right.oil"] = files["right.oil"].replace(b"adjust", b"increase", 3)
    changed = verify_patch(folder, snapshot, "changed", expected, *pos, "increase", tests=tests)
    for phase in ("before", "after"):
        assert run(WORK, *runner, WORK / ("changed-" + phase)) == b"22\n42\n"
    fresh = agent(changed, "context", "increase")
    assert fresh["snapshot"] != snapshot and fresh["context"]["tests"] == ["test_right"]
    reject(changed, snapshot, *pos, "again", stage="snapshot")
    verify_patch(changed, fresh["snapshot"], "restored", files, "rename", "increase", "adjust", tests=tests)

    # A successful build alone cannot prove visibility stayed local. Have
    # the real compiler reject an attempted call from the importing file.
    (changed / "main.oil").write_bytes(files["main.oil"].replace(b"private(20)", b"increase(20)"))
    relock(changed)
    failure = agent(changed, "context-position", "2", "5", "19", failure="check")
    diagnostic, = failure["detail"]["diagnostics"]
    assert (diagnostic["file"], diagnostic["line"]) == ("main.oil", 5), diagnostic
    print(f"Verified locked private contexts, guarded renames and executable output on {target}")


def array_renames(target, runner):
    folder = WORK / "arrays"
    folder.mkdir()
    # The callback parameters take precedence even though both functions
    # are visible here. Pass the private functions in the opposite order.
    callbacks = b"""fn invoke(array_get:fn(u64)->u64,array_with:fn(u64)->u64)->u64{
    array_get(array_with(1))
}
"""
    shadow = b"""private fn bump(n:u64)->u64{wrap_add(n,10)}
fn shadow()->u64{array_get(array_with(bump(10)))}
private fn array_get(n:u64)->u64{wrap_mul(n,2)}
private fn array_with(n:u64)->u64{wrap_add(n,1)}
fn test_shadow()->bool{shadow()==42 && invoke(array_with,array_get)==3}
"""
    main = b"""use shadow;
const LAST:u64=1;
private fn bump(n:u64)->u64{wrap_add(n,1)}
fn read(n:u64)->u64{
    let array_get:[u64;2]=[bump(8),0];
    let array_with=array_with(array_get,LAST,bump(40));
    match array_get(array_with,match array_get([0,bump(0)],bump(n)){
        ok(i){i} err(e){e}
    }){ok(x){x} err(e){e}}
}
private fn first(a:[u64;2],i:u64)->result{ok(a[0])}
private fn keep(a:[u64;2],i:u64,v:u64)->[u64;2]{a}
fn test_read()->bool{read(0)==41 && read(1)==2}
fn main()->unit needs{stdout}{print(read(0));print(read(1));print(shadow())}
"""
    files = {"shadow.oil": callbacks + shadow, "main.oil": main}
    tests = ["test_shadow", "test_read"]
    for path, source in files.items():
        (folder / path).write_bytes(source)
    (folder / "Oil.pack").write_text("root arrays\npackage arrays\nsource main.oil\nsource shadow.oil\n")
    relock(folder)

    # Select bump(n) in the inner index. The same edit must reach the
    # array elements and replacement value, leaving the other bump alone.
    pos = ("1", "7", "60")
    view = agent(folder, "context-position", *pos)
    update = agent(folder, "context-position", "1", "6", "46")
    for result in (view, update):
        assert result["context"].pop("cursor")["kind"] == "reference"
    assert update == view
    snapshot = view["snapshot"]
    impact = view["context"]
    assert view["target"] == target and impact["files"] == list(files)
    assert impact["root"] == "bump" and impact["tests"] == ["test_read"]
    assert [(r["file"], r["name"], r["distance"]) for r in impact["declarations"]] == [
        (1, "bump", 0), (1, "read", 1), (1, "test_read", 2), (1, "main", 2)]
    expected = {**files, "main.oil": main.replace(b"bump", b"increment")}
    verify_patch(folder, snapshot, "nested", expected, "rename-position", *pos, "increment", tests=tests)
    for phase in ("before", "after"):
        assert run(WORK, *runner, WORK / ("nested-" + phase)) == b"41\n2\n42\n"

    for name, helper, line, column in [("array_get", "first", 7, 11), ("array_with", "keep", 6, 20)]:
        # Ordinary array locals do not hide the operations. Both potential
        # captures would still type-check, so require a planning error at
        # the operation itself, before the test and image guards run.
        site = ("1", str(line), str(column))
        failure = agent(folder, "context-position", *site, failure="context")
        assert failure["detail"]["error"]["code"] == "unresolved_reference", failure
        failure = reject(folder, snapshot, "rename-position", *site, "other")
        assert failure["detail"]["error"]["code"] == "rename_not_found", failure
        failure = reject(folder, snapshot, "rename", helper, name)
        error = failure["detail"]["error"]
        assert (error["code"], error["file"], error["line"], error["column"]) == (
            "rename_conflict", "main.oil", line, column), error

        # In shadow.oil the same spelling is a private declaration, a
        # direct call and a callback argument. Leave invoke's body intact.
        view = agent(folder, "context", name)
        assert view["snapshot"] == snapshot and view["context"]["tests"] == ["test_shadow"]
        assert [r["name"] for r in view["context"]["declarations"]] == ["shadow", name, "test_shadow", "main"]
        renamed = "local_" + name
        expected = {**files, "shadow.oil": callbacks + shadow.replace(name.encode(), renamed.encode())}
        changed = verify_patch(folder, snapshot, renamed, expected, "rename", name, renamed, tests=tests)
        # Restoring the private name cannot capture calls in main.oil.
        fresh = agent(changed, "context", renamed)
        verify_patch(changed, fresh["snapshot"], name, files, "rename", renamed, name, tests=tests)
    print(f"Verified locked nested array renames, callback shadowing and capture refusals on {target}")


def generic_options(target, runner):
    folder = WORK / "generic options"
    folder.mkdir()
    # Mark only the sites belonging to each selected symbol. The other
    # file reuses T, item and adjust, and even has a local named Box.
    box = b"""record @Box<@T>(@item: option<@T>);
private fn @adjust(n:u64)->u64{wrap_add(n,1)}
fn change(@old:@Box<u64>,f:fn(u64)->u64)->@Box<u64>{
    match @old.@item {
        some(item){@Box(@item:some(f(@adjust(item))),..@Box(@item:none,..@old))}
        none{@old}
    }
}
fn read(b:@Box<u64>)->u64{match b.@item {some(item){item} none{0}}}
fn test_change()->bool{
    let saved=some(40);
    let b=@Box(@item:saved);
    let cleared=@Box(@item:none,..b);
    read(change(b,@adjust))==42 && read(change(cleared,@adjust))==0 && read(b)==40
}
private fn test_saved()->bool{read(change(@Box(@item:some(40)),@adjust))==42}
"""
    main = b"""use box;
record Other<T>(item: option<T>, value: u64);
private fn adjust(n:u64)->u64{wrap_mul(n,2)}
fn other(n:u64)->u64{
    let old=Other(item:some(n),value:n);
    let next=Other(item:some(adjust(n)),..old);
    match next.item {some(item){wrap_add(item,next.value)} none{0}}
}
fn test_other()->bool{other(7)==21}
fn main()->unit needs{stdout}{
    let Box:@Box<bool>=@Box(@item:some(false));
    match Box.@item {some(item){print(if item{"true"}else{"false"})} none{print("-")}};
    let word=@Box(some("Box.item"));
    match @Box(@item:none,..word).@item {some(text){print(text)} none{print("-")}};
    match word.@item {some(item){print(item)} none{print("-")}};
    print(read(change(@Box(some(20)),adjust)));
    print(other(7))
}
"""

    def sources(old=b"", new=b""):
        return {path: body.replace(b"@" + old, new).replace(b"@", b"")
                for path, body in [("box.oil", box), ("main.oil", main)]}

    files = sources()
    for path, body in files.items():
        (folder / path).write_bytes(body)
    (folder / "Oil.pack").write_text("root demo\npackage demo\nsource main.oil\nsource box.oil\n")
    relock(folder)
    view = agent(folder, "context", "Box")
    snapshot = view["snapshot"]
    impact = view["context"]
    assert view["target"] == target and impact["files"] == list(files)
    assert impact["tests"] == ["test_change"]
    assert impact["declarations"][0]["signature"] == "record Box<T>(item: option<T>);"

    # The inner update's constructor and label, the projection after a
    # different update and the optional payload all select the same record.
    payload = ("0", "1", "28")
    constructor = ("0", "5", "53")
    label = ("0", "5", "57")
    projection = ("1", "14", "33")
    helper = ("0", "5", "36")
    callback = ("1", "16", "37")
    for site, spelling in [(payload, "T"), (constructor, "Box"), (label, "item"), (projection, "item")]:
        result = agent(folder, "context-position", *site)
        cursor = result["context"].pop("cursor")
        assert result == view and (cursor["kind"], cursor["name"]) == ("reference", spelling)
    for site, file, test in [(helper, 0, "test_change"), (callback, 1, "test_other")]:
        result = agent(folder, "context-position", *site)
        root, = [r for r in result["context"]["declarations"] if r["distance"] == 0]
        assert (root["name"], root["file"], result["context"]["tests"]) == ("adjust", file, [test])

    # The uppercase receiver in Box.item is a local. Only the field
    # selects the record. Check for capture in both rename directions.
    receiver = ("1", "12", "11")
    failure = agent(folder, "context-position", *receiver, failure="context")
    assert failure["detail"]["error"]["code"] == "unresolved_reference"
    assert agent(folder, "context-position", "1", "12", "15")["context"]["root"] == "Box"

    # A direct call can share its name with the payload binding. A
    # callback parameter would intercept it, and a local can capture the
    # bare callback argument. Check the actual conflicting tokens.
    for args, location in [
        (("rename", "Box", "T"), ("box.oil", 1, 28)),
        (("rename-position", *payload, "Other"), ("main.oil", 2, 8)),
        (("rename-position", *constructor, "Other"), ("main.oil", 2, 8)),
        (("rename-position", "1", "2", "17", "value"), ("main.oil", 2, 34)),
        (("rename-position", *helper, "f"), ("box.oil", 3, 24)),
        (("rename-position", *helper, "b"), ("box.oil", 12, 9)),
        (("rename-position", *callback, "Box"), ("main.oil", 11, 9)),
        (("rename-position", *receiver, "adjust"), ("main.oil", 16, 37)),
        (("rename-position", "0", "3", "24", "Box"), ("box.oil", 5, 20)),
        # Renaming saved to none still type-checks but refills cleared.
        (("rename-position", "0", "11", "9", "none"), ("box.oil", 13, 26)),
    ]:
        error = reject(folder, snapshot, *args)["detail"]["error"]
        assert error["code"] == "rename_conflict", error
        assert (error["file"], error["line"], error["column"]) == location, error
    for code, *args in [
        ("ambiguous_name", "rename", "adjust", "increment"),
        ("invalid_type_parameter", "rename-position", *payload, "item"),
        ("reserved_name", "rename-position", *helper, "some"),
        ("rename_not_found", "rename-position", "0", "5", "62", "empty"),
    ]:
        assert reject(folder, snapshot, *args)["detail"]["error"]["code"] == code

    labeled = {**files, "main.oil": files["main.oil"].replace(b"Box(some(", b"Box(item: some(")}
    renamed = {**files, "main.oil": files["main.oil"].replace(b"adjust", b"test_adjust")}
    rename = ("rename-position", *callback, "test_adjust")
    for name, expected, *args in [
        ("box-field", sources(b"item", b"value"), "rename-position", *label, "value"),
        ("box-projection", sources(b"item", b"some"), "rename-position", *projection, "some"),
        ("box-constructor", sources(b"Box", b"Parcel"), "rename-position", *constructor, "Parcel"),
        ("box-owner", sources(b"Box", b"Envelope"), "rename", "Box", "Envelope"),
        ("box-type", sources(b"T", b"Value"), "rename-position", *payload, "Value"),
        ("box-helper", sources(b"adjust", b"item"), "rename-position", *helper, "item"),
        ("box-callback", renamed, *rename),
        ("box-base", sources(b"old", b"Box"), "rename-position", "0", "5", "69", "Box"),
        ("box-labels", labeled, "label", "Box"),
    ]:
        verify_patch(folder, snapshot, name, expected, *args, tests=["test_change", "test_other"])
        for phase in ("before", "after"):
            assert run(WORK, *runner, WORK / f"{name}-{phase}") == b"false\n-\nBox.item\n42\n21\n"
    print(f"Verified locked generic option edits, capture refusals and executable output on {target}")

    # Only test_other is in the callback's impact set. Inject a bad
    # rewrite in the other file, keeping both the real runner and seed.
    # Making the private helper shared adds a passing test without
    # changing the application image. Hiding test_change too keeps the
    # same count, but still loses a required test.
    driver = candidate_driver()
    promoted = files["box.oil"].replace(b"private fn test_saved", b"        fn test_saved")
    assert len(promoted) == len(files["box.oil"])
    added = [{"file": "box.oil", "name": "test_saved"}]
    for hide in (False, True):
        candidate = promoted.replace(b"fn test_change", b"private fn test_change") if hide else promoted
        write_candidate(driver, {**renamed, "box.oil": candidate})
        token = agent(folder, "context-position", *callback, driver=driver)["snapshot"]
        report = reject(folder, token, *rename, stage="test", driver=driver)["detail"]
        assert report["baseline"]["added"] == added, report
        if hide:
            assert report["stage"] == "baseline" and report["baseline"]["missing"] == [
                {"file": "box.oil", "name": "test_change"}], report
        else:
            assert report["ok"] and report["suite"]["passed"] == 3, report

    # A same-size visibility change leaves the selected callback intact.
    (folder / "box.oil").write_bytes(promoted)
    relock(folder)
    assert reject(folder, snapshot, *rename, stage="snapshot")["snapshot"] != snapshot
    print(f"Verified full-suite membership and stale callback edits on {target}")


def option_results(target, runner):
    # The same two calls in each file have different targets. Neither the
    # ok nor the err binding named lookup belongs to a function rename.
    module = Template("""private fn lookup(i:u64)->result<option<$scalar>,u64>{
    let hit=some($payload);
    if i==0{ok(hit)}else{if i==1{ok(none)}else{err(i)}}
}
private fn relay(i:u64,key:fn(u64)->u64)->result<option<$scalar>,u64>{
    let item=try lookup(key(i));
    ok(item)
}
fn $name(i:u64)->u64{
    let row:result<option<$scalar>,u64>=relay(i,identity);
    match row {
        ok(lookup){match lookup{some(value){$read} none{99}}}
        err(lookup){lookup}
    }
}
private fn test_empty()->bool{
    match lookup(1){ok(item){match item{some(value){false} none{true}}} err(code){false}}
}
fn test_$name()->bool{test_empty() && $name(0)==$expected && $name(1)==99 && $name(77)==77}
""")
    cases = [("text", "bytes", '"oil"', "len(value)", 3),
             ("flag", "bool", "false", "if value{1}else{0}", 0),
             ("word", "u64", "42", "value", 42)]
    files = {}
    for name, scalar, payload, read, expected in cases:
        files[name + ".oil"] = module.substitute(
            name=name, scalar=scalar, payload=payload, read=read, expected=expected).encode()
    limit = b"fn test_limit()->bool{word(18446744073709551615)==18446744073709551615}\n"
    files["main.oil"] = b"use text;\nuse flag;\nuse word;\n" + limit + b"""fn identity(i:u64)->u64{i}
fn main()->unit needs{stdout}{
    print(text(0));print(text(1));print(text(77));
    print(flag(0));print(flag(1));print(flag(77));
    print(word(0));print(word(1));print(word(18446744073709551615))
}
"""
    folder = WORK / "optional results"
    folder.mkdir()
    for path, body in files.items():
        (folder / path).write_bytes(body)
    sources = "".join(f"source {path}\n" for path in reversed(files))
    (folder / "Oil.pack").write_text("root demo\npackage demo\n" + sources)
    relock(folder)
    main = agent(folder, "context", "main", "--deps")
    snapshot = main["snapshot"]
    assert main["target"] == target and main["context"]["files"] == list(files)
    helpers = [r for r in main["context"]["declarations"] if r["name"] == "lookup"]
    assert [(r["file"], r["distance"]) for r in helpers] == [(0, 3), (1, 3), (2, 3)]
    assert len({r["id"] for r in helpers}) == 3
    for failure in (agent(folder, "context", "lookup", failure="context"),
                    agent(folder, "context", "lookup", "--deps", failure="context"),
                    reject(folder, snapshot, "rename", "lookup", "test_lookup")):
        assert failure["snapshot"] == snapshot and failure["detail"]["error"]["code"] == "ambiguous_name"

    # A callback can intercept the try call. A local named none would
    # silently turn the empty success into a hit. Check the precise sites.
    for line, col, new, conflict in [
        (6, 18, "key", (5, 24)), (5, 24, "lookup", (6, 18)),
        (2, 9, "none", (3, 37)), (12, 12, "value", (12, 38)),
    ]:
        error = reject(folder, snapshot, "rename-position", "0", str(line), str(col), new)["detail"]["error"]
        assert (error["code"], error["file"]) == ("rename_conflict", "text.oil"), error
        assert (error["line"], error["column"]) == conflict, error

    tests = ["test_text", "test_flag", "test_word", "test_limit"]
    output = b"3\n99\n77\n0\n99\n77\n42\n99\n18446744073709551615\n"

    def patch(project, token, name, expected, *args):
        changed = verify_patch(project, token, name, expected, *args, tests=tests, test_files=list(files))
        for phase in ("before", "after"):
            assert run(WORK, *runner, WORK / f"{name}-{phase}") == output
        return changed

    for i, (name, scalar, *_) in enumerate(cases):
        path = name + ".oil"
        via_try = (str(i), "6", "18")
        via_match = (str(i), "17", "11")
        view = agent(folder, "context-position", *via_try)
        direct = agent(folder, "context-position", *via_match)
        for result in (view, direct):
            assert result["context"].pop("cursor")["kind"] == "reference"
        assert view == direct and view["snapshot"] == snapshot
        impact = view["context"]
        affected = [tests[i]] + (["test_limit"] if name == "word" else [])
        assert impact["tests"] == affected
        root = impact["declarations"][0]
        assert root["id"] == helpers[i]["id"]
        assert root["signature"] == f"private fn lookup(i: u64) -> result<option<{scalar}>, u64>"
        assert [(r["file"], r["name"], r["distance"]) for r in impact["declarations"]] == [
            (i, "lookup", 0), (i, "relay", 1), (i, name, 2), (i, "test_empty", 1), (i, tests[i], 2),
            *([(3, "test_limit", 3)] if name == "word" else []), (3, "main", 3)]

        # Use both kinds of call as edit roots. The private test_ prefix
        # must leave the full suite unchanged, even outside the impact set.
        expected = {**files, path: files[path].replace(b"lookup(", b"test_lookup(")}
        site = via_match if name == "flag" else via_try
        changed = patch(folder, snapshot, name, expected, "rename-position", *site, "test_lookup")
        fresh = agent(changed, "context", "test_lookup")
        assert fresh["snapshot"] != snapshot and fresh["context"]["tests"] == affected
        restored = patch(changed, fresh["snapshot"], name + "-undo", files, "rename", "test_lookup", "lookup")
        assert (restored / "Oil.lock").read_bytes() == (folder / "Oil.lock").read_bytes()

    # The subject of the nested match is the ok binding, even though
    # the sibling err binding and the private function have the same name.
    local = ("0", "12", "26")
    failure = agent(folder, "context-position", *local, failure="context")
    assert failure["detail"]["error"]["code"] == "no_symbol"
    arm = files["text.oil"].replace(b"ok(lookup){match lookup", b"ok(item){match item")
    edited = patch(folder, snapshot, "arm", {**files, "text.oil": arm}, "rename-position", *local, "item")
    run(edited, "git", "apply", "--reverse", WORK / "arm changes.diff")
    assert agent(edited, "context", "main", "--deps") == main

    # Move an unaffected passing test across the last file boundary.
    # Without a baseline the same tests pass and even the image is identical.
    moved = shutil.copytree(WORK / "text", WORK / "moved")
    (moved / "word.oil").write_bytes(files["word.oil"] + limit)
    (moved / "main.oil").write_bytes(files["main.oil"].replace(limit, b""))
    relock(moved)
    suite = json.loads(run(moved, PROJECT, "test", "--timeout", "5"))["suite"]
    assert [t["name"] for t in suite["tests"]] == tests
    image = WORK / "moved-image"
    run(moved, PROJECT, "build", "-o", image)
    assert image.read_bytes() == (WORK / "text-before").read_bytes()

    driver = candidate_driver()
    write_candidate(driver, {path: (moved / path).read_bytes() for path in files})
    site = ("0", "6", "18")
    token = agent(folder, "context-position", *site, driver=driver)["snapshot"]
    report = reject(folder, token, "rename-position", *site, "test_lookup", stage="test", driver=driver)["detail"]
    assert report["stage"] == "baseline" and report["baseline"] == {
        "ok": False, "required": 4, "discovered": 4,
        "missing": [{"name": "test_limit", "file": "main.oil"}],
        "added": [{"name": "test_limit", "file": "word.oil"}]}, report
    print(f"Verified locked optional result renames, inverse patches, captures and test membership on {target}")


def model_replay(target, runner):
    # The ordinary application and its tests do not exercise the model.
    # Both hook values must resolve in demo.oil, even with a namesake in
    # another file and a numeric field with the same spelling.
    folder = WORK / "model"
    folder.mkdir()
    files = {
        "foreign.oil": (b"private fn revision(s:u64,a:u64,i:u64,t:u64)->u64{0}\n"
                        b"fn test_other()->bool{revision(42,0,0,0)==0}\n"),
        "demo.oil": (b"private fn revision(s:u64,a:u64,i:u64,t:u64)->u64{wrap_add(s,1)}\n"
                     b"fn valid(s:u64)->bool{s>0}\n"
                     b"fn main()->unit{}\n"
                     b"model Demo {\n"
                     b"    revision 0002;\n"
                     b"    initial 1; actions 1; actors 1;\n"
                     b"    step revision; reference revision; invariant valid;\n"
                     b"}\n"),
    }
    for path, content in files.items():
        (folder / path).write_bytes(content)
    (folder / "Oil.pack").write_text("root demo\npackage demo\nsource foreign.oil\nsource demo.oil\n")
    relock(folder)
    pos = ("1", "7", "10")
    view = agent(folder, "context-position", *pos)
    snapshot = view["snapshot"]
    assert view["target"] == target and view["context"]["files"] == list(files)
    assert [(r["file"], r["name"], r["distance"]) for r in view["context"]["declarations"]] == [
        (1, "revision", 0), (1, "Demo", 1)]
    for code, *args in [
        ("model_identity", "rename", "Demo", "Next"),
        ("model_identity", "rename-position", "1", "4", "7", "Next"),
        ("ambiguous_name", "rename", "revision", "advance"),
        ("rename_not_found", "rename-position", "1", "5", "5", "advance"),
        ("rename_not_found", "rename-position", "1", "5", "16", "advance"),
    ]:
        failure = reject(folder, snapshot, *args)
        assert failure["snapshot"] == snapshot and failure["detail"]["error"]["code"] == code, failure

    expected = dict(files)
    expected["demo.oil"] = (files["demo.oil"].replace(b"fn revision(", b"fn advance(")
                            .replace(b"revision;", b"advance;"))
    rename = ("rename-position", *pos, "advance")
    changed = verify_patch(folder, snapshot, "hook", expected, *rename, tests=["test_other"])
    token = "oil1.Demo@2.0000000001"
    for project in (folder, changed):
        image = WORK / (project.name + "-runner")
        run(project, *runner, ROOT / "seeds" / f"oil-{target}", "model", *files, "-o", image)
        replay = json.loads(run(project, *runner, image, "--replay", token))
        assert replay == {
            "schema": "oil.model.v1", "model": "Demo", "ok": True, "runs": 1, "checkedSteps": 2,
            "replay": token, "trace": [
                {"time": 0, "state": "1", "observed": "1", "expected": "1"},
                {"time": 0, "actor": 0, "action": 0, "state": "2", "observed": "2", "expected": "2"},
                {"time": 1, "actor": 0, "action": 0, "state": "3", "observed": "3", "expected": "3"},
            ]}, replay

    # A revision-only change leaves all rename sites intact but invalidates the plan.
    (folder / "demo.oil").write_bytes(files["demo.oil"].replace(b"0002", b"0003"))
    relock(folder)
    stale = reject(folder, snapshot, *rename, stage="snapshot")
    assert stale["snapshot"] != snapshot
    print(f"Verified model identity refusals and private hook replay on {target}")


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


def candidate_driver():
    # Exercise the checks *after* planning. Only replace the Oil helper
    # that emits the candidate, keeping the real tests and compiler.
    root = Path(tempfile.mkdtemp(dir=WORK))
    driver = shutil.copytree(AGENT.parent, root / "tools/oagent") / "oagent"
    for name in ("seeds", "lib", "tools/opack", "tools/oindex", "tools/olint", "tools/oproject"):
        (root / name).symlink_to(AGENT.parents[2] / name)
    return driver


def write_candidate(driver, files):
    lines = ["fn main() -> unit needs { native, stdout } {"]
    for path, source in files.items():
        for field in (path, source.decode()):
            lines.append(f"out({json.dumps(field)}); out_byte(0);")
    lines.append("out_byte(0); flush() }")
    driver.with_name("rewrite.oil").write_text("\n".join(lines))


def bad_candidates(folder, snapshot):
    driver = candidate_driver()

    def candidate(old, new, stage):
        files = {}
        for path in FILES:
            source = (folder / path).read_bytes().replace(b"order(", b"reserve(")
            files[path] = source.replace(old, new)
        write_candidate(driver, files)
        token = agent(folder, "context", "order", driver=driver)["snapshot"]
        assert token != snapshot
        rename = ("rename", "order", "reserve")
        reject(folder, snapshot, *rename, stage="snapshot", driver=driver)
        return reject(folder, token, *rename, stage=stage, driver=driver)

    removed = candidate(b"test_remaining", b"hidden_remaining", "test")["detail"]
    assert removed["stage"] == "baseline" and removed["baseline"]["missing"][0]["name"] == TESTS[-1]
    failed = candidate(b"== 12", b"== 13", "test")["detail"]
    assert failed["stage"] == "test" and failed["suite"]["failed"] == 1
    changed = candidate(b"Remaining stock:", b"Unexpected output:", "build")
    assert "executable" in changed["message"]


with tempfile.TemporaryDirectory() as tmp:
    WORK = Path(tmp).resolve()
    SCRATCH = WORK / "temporary files"
    SCRATCH.mkdir()
    if sys.argv[1:]:
        target, *runner = sys.argv[1:]
        if runner:
            AGENT, PROJECT = guest_drivers(target, *runner)
        private_functions(target, runner)
        array_renames(target, runner)
        if target.startswith("linux-"):
            generic_options(target, runner)
            option_results(target, runner)
            model_replay(target, runner)
        sys.exit(0)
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
