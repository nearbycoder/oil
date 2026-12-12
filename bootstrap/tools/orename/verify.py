"""Locked project integration, independent cursor checks and rejection probes."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
INDEX = Path(sys.argv[1]).resolve()
HOST = sys.argv[2]
EMULATOR = Path(sys.argv[3]).resolve() if len(sys.argv) == 4 else None
FILES = ["vendor/sample.oil", "src/adjust.oil", "src/main.oil"]
SELECT = ("--field", "Sample", "value", "temperature", "--arm", "adjust", "0", "s", "reading",
          "--local", "main", "delta", "offset", "--local", "sample", "value", "initial",
          "--field", "Sample", "channel", "sensor")


def executable(path, body):
    path.write_text(body)
    path.chmod(0o700)


def toolchain():
    # Only disposable copies receive test substitutions. Keep applications
    # as raw images so the driver's cmp and digests cover real machine code.
    for tool in ("orename", "oproject", "opack"):
        shutil.copytree(ROOT / "tools" / tool, TOOLS / tool)
    for folder in ("lib", "targets", "tools/oindex", "tools/olint"):
        (CHAIN / folder).symlink_to(ROOT / folder)
    if not EMULATOR:
        (CHAIN / "seeds").symlink_to(ROOT / "seeds")
        return
    (CHAIN / "seeds").mkdir()
    cpu = {"linux-arm64": "aarch64", "linux-x64": "x86_64"}[HOST]
    executable(WORK / "uname", f"#!/bin/sh\necho Linux {cpu}\n")
    ENV["PATH"] = str(WORK) + os.pathsep + ENV["PATH"]
    seed = ROOT / "seeds" / f"oil-{HOST}"
    executable(CHAIN / "seeds" / seed.name, f"""#!/usr/bin/env bash
set -eu
emu={shlex.quote(str(EMULATOR))}
seed={shlex.quote(str(seed))}
if [[ $1 != build ]]; then exec "$emu" "$seed" "$@"; fi
"$emu" "$seed" "$@"
while [[ $1 != -o ]]; do shift; done
case ${{2##*/}} in
    planner|audit|opack|suite|tests)
        mv "$2" "$2.elf"
        printf '#!/usr/bin/env bash\\n# %s\\nexec %q "$0.elf" "$@"\\n' "$(sha256sum <"$2.elf")" "$emu" >"$2"
        chmod +x "$2" ;;
esac
""")


def run(*args, cwd=None, code=0, **env):
    result = subprocess.run(args, input=b"unused stdin", capture_output=True, cwd=cwd or WORK,
                            env={**ENV, **env}, timeout=90)
    assert result.returncode == code, result
    assert not list(SCRATCH.iterdir()), result
    return result.stdout


def tree(app):
    items = {}
    for path in [app, *app.rglob("*")]:
        st = path.lstat()
        body = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
        items[path.relative_to(app)] = st.st_ino, st.st_mode, st.st_mtime_ns, body
    return items


def invoke(app, *args, failure=None, **env):
    before = tree(app)
    raw = run(DRIVER, args[0], app.name, *args[1:], code=2 if failure else 0, **env)
    if env.get("DRIFT") != "live":
        assert tree(app) == before, args
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1 and str(WORK).encode() not in raw, raw
    data = json.loads(raw)
    assert data["schema"] == "oil.rename.v1" and data["ok"] is (failure is None), data
    if failure:
        assert data["stage"] == failure and data["reason"] and "patchSha256" not in data, data
    else:
        assert data["target"] == HOST
    return raw


def reject(app, saved, stage, *args, **env):
    out = WORK / "rejected.diff"
    reply = invoke(app, "check", saved, "-o", out, *args, failure=stage, **env)
    assert not os.path.lexists(out), reply
    return json.loads(reply)


def relock(app):
    (app / "Oil.lock").write_bytes(run(PROJECT, "lock", app))


def single(name, raw):
    app = WORK / name
    app.mkdir()
    (app / "Oil.pack").write_text("root app\npackage app\nsource main.oil\n")
    (app / "main.oil").write_bytes(raw)
    relock(app)
    return app


def digest(raw):
    return sha256(raw).hexdigest()


def cursor_check(app, plan, sites, candidate):
    """Independently resolve every definition with the stock oindex CLI."""
    files = plan["files"]
    total = 0
    for n, symbol in enumerate(plan["symbols"]):
        rows = [(f, b if candidate else a, role) for k, f, a, b, role in sites if k == n]
        (f, pos), = [(f, pos) for f, pos, role in rows if role == "definition"]
        prefix = (app / files[f]).read_bytes()[:pos]
        line = prefix.count(b"\n") + 1
        column = len(prefix.rsplit(b"\n", 1)[-1]) + 1
        old, new = symbol["old"], symbol["new"]
        if candidate:
            old, new = new, old
        raw = run(INDEX, "--rename-position", str(f), str(line), str(column), new, *files, cwd=app)
        total += len(raw)
        result = json.loads(raw)["rename"]
        assert (result["name"], result["kind"]) == (old, symbol["binding"])
        expected = []
        for index, pos, role in rows:
            kind = {"guard": "read", "projection": "field", "label": "field"}.get(role, role)
            expected.append((index, pos, pos + len(old), kind, new))
        assert [(e["location"]["file"], e["location"]["byte"], e["location"]["endByte"],
                 e["kind"], e["newText"]) for e in result["edits"]] == expected
    return total


def replay(app, saved, expected, tests):
    report = json.loads(saved.read_bytes())
    plan = report["plan"]
    files = plan["files"]
    assert plan["tests"] == tests
    assert report["lockSha256"] == digest((app / "Oil.lock").read_bytes())
    sites = [site for decl in plan["changes"] for site in decl["sites"]]
    assert len(sites) == len(plan["symbols"]) + plan["references"]
    assert sites == sorted(sites, key=lambda site: site[1:3])
    # Reconstruct from the compact spans with no compiler or planner.
    for index, file in enumerate(files):
        body = (app / file).read_bytes()
        updated = bytearray()
        last = 0
        for n, f, pos, moved, _ in sites:
            if index != f:
                continue
            symbol = plan["symbols"][n]
            old = symbol["old"].encode()
            assert pos >= last and body[pos:pos + len(old)] == old
            updated.extend(body[last:pos])
            assert len(updated) == moved
            updated.extend(symbol["new"].encode())
            last = pos + len(old)
        updated.extend(body[last:])
        assert updated == expected[file], file

    patch = WORK / (app.name + ".diff")
    receipt = json.loads(invoke(app, "check", saved, "-o", patch.name, "--timeout", "5"))
    assert receipt["stage"] == "publish" and receipt["snapshot"] == report["snapshot"]
    assert receipt["planSha256"] == digest(saved.read_bytes())
    assert receipt["patchSha256"] == digest(patch.read_bytes())
    assert receipt["testsPassed"] == len(tests) and receipt["exactMembership"] and receipt["verifiedReferences"]
    copy = shutil.copytree(app, WORK / (app.name + " applied"))
    run("git", "apply", "--check", patch, cwd=copy)
    run("git", "apply", patch, cwd=copy)
    assert {f: (copy / f).read_bytes() for f in files} == expected
    assert (copy / "Oil.pack").read_bytes() == (app / "Oil.pack").read_bytes()
    lock = (copy / "Oil.lock").read_bytes()
    assert lock == run(PROJECT, "lock", copy)
    assert receipt["candidateLockSha256"] == report["candidateLockSha256"] == digest(lock)
    for folder in (app, copy):
        separate_bytes = cursor_check(folder, plan, sites, folder == copy)
        if folder == app and files == FILES:
            print(f"Five symbols, {len(sites)} sites: {saved.stat().st_size} bytes in the plan, "
                  f"{separate_bytes} bytes across five oindex replies", flush=True)
        result = json.loads(run(PROJECT, "test", folder, "--locked", "--timeout", "5"))
        assert [[files.index(t["file"]), t["name"]] for t in result["suite"]["tests"]] == tests
        image = WORK / (folder.name + ".image")
        run(PROJECT, "build", folder, "-o", image)
        assert digest(image.read_bytes()) == receipt["imageSha256"]
    return patch


def example():
    app = shutil.copytree(ROOT / "tools/orename/example", WORK / "readings $(false) λ")
    # Keep the last line unterminated and byte columns distinct from characters.
    src = app / FILES[2]
    src.write_bytes(src.read_bytes().replace(b"Keep", "λ Keep".encode()).rstrip().replace(b"\n", b"\r\n"))
    relock(app)
    saved = WORK / "signed plan.json"
    saved.write_bytes(invoke(app, "plan", *SELECT))
    report = json.loads(saved.read_bytes())
    plan = report["plan"]
    assert report["stage"] == "plan" and plan["files"] == FILES
    assert [s["type"] for s in plan["symbols"]] == ["i64", "Sample", "i64[-10..=10]", "i64", "u8[0..=LIMIT]"]
    assert plan["symbols"][1] == dict(kind="arm", owner="adjust", arm=0, enum="Event", variant="Data",
                                      old="s", new="reading", binding="pattern", type="Sample")
    assert plan["references"] == 13
    assert [r["in"] for r in plan["changes"]] == ["Sample", "sample", "test_sample", "adjust", "main"]
    assert [s[-1] for s in plan["changes"][3]["sites"]] == [
        "definition", "guard", "projection", "read", "projection", "projection", "projection"]
    v, a, m = [(app / f).read_bytes() for f in FILES]
    expected = {
        FILES[0]: v.replace(b"channel", b"sensor").replace(b"Sample(value:", b"Sample(temperature:")
        .replace(b"sample(value:", b"sample(initial:").replace(b"value: value", b"temperature: initial")
        .replace(b"s.value", b"s.temperature"),
        FILES[1]: a.replace(b"s.value", b"s.temperature")
        .replace(b"Data(s) if s.temperature < 0 { s.", b"Data(reading) if reading.temperature < 0 { reading."),
        FILES[2]: m.replace(b"delta", b"offset").replace(b"Sample(value:", b"Sample(temperature:"),
    }
    patch = replay(app, saved, expected, [[0, "test_sample"], [1, "test_adjust"], [2, "test_other"]])
    clone = shutil.copytree(app, WORK / "relocated")
    assert invoke(clone, "plan", *SELECT) == saved.read_bytes()
    duplicate = WORK / "again.diff"
    invoke(clone, "check", saved, "-o", duplicate)
    assert duplicate.read_bytes() == patch.read_bytes()
    return app, saved


def nested():
    source = (ROOT / "tests/wildcards/pass/nested.oil").read_bytes()
    source += b'\nfn test_none()->bool{match choose(Value.Count(1), Mode.Default(0)){some(s){false} none{true}}}\n'
    app = single("nested", source)
    saved = WORK / "nested.json"
    saved.write_bytes(invoke(app, "plan", "--arm", "choose", "3", "n", "fallback",
                             "--arm", "choose", "1", "b", "enabled", "--arm", "choose", "0", "s", "label"))
    expected = source.replace(b"Mode.Default(n) if n", b"Mode.Default(fallback) if fallback")
    expected = expected.replace(b"Mode.Use(b) if b", b"Mode.Use(enabled) if enabled")
    expected = expected.replace(b"Text(s)", b"Text(label)").replace(b"some(s) }", b"some(label) }")
    replay(app, saved, {"main.oil": expected}, [[0, "test_none"]])


def callbacks():
    marker = WORK / "executed"
    raw = (b"record Box<T>(value:T);\n"
           b"fn double(n:u64)->u64{wrap_mul(n,2)}\n"
           b"fn map(f:fn(u64)->u64,x:option<u64>)->u64{\n"
           b"    match x{some(n){f(n)} none{0}}\n}\n"
           b"fn test_map()->bool{let b:Box<u64> = Box(value:21);\n"
           b"    let z:option<u64>=some(b.value);map(double,z)==42}\n"
           + f'fn main()->unit needs{{native,fs}}{{let status=file_write_new("{marker}",0,0);}}'.encode())
    app = single("callbacks", raw)
    saved = WORK / "callbacks.json"
    saved.write_bytes(invoke(app, "plan", "--local", "map", "f", "transform",
                             "--field", "Box", "value", "item", "--local", "test_map", "z", "maybe"))
    assert [r["type"] for r in json.loads(saved.read_bytes())["plan"]["symbols"]] == [
        "fn(u64)->u64", "T", "option<u64>"]
    expected = raw.replace(b"map(f:", b"map(transform:").replace(b"{f(n)", b"{transform(n)")
    expected = expected.replace(b"value", b"item").replace(b"z:", b"maybe:").replace(b",z)", b",maybe)")
    replay(app, saved, {"main.oil": expected}, [[0, "test_map"]])
    assert not marker.exists()


def private_owners():
    # Imports reverse manifest order. Each adjust sees a different make,
    # even though both calls and both guarded patterns are spelled alike.
    app = WORK / "private"
    app.mkdir()
    files = ["leaf.oil", "middle.oil", "main.oil"]
    (app / "Oil.pack").write_text("root app\npackage app\n" + "".join(f"source {f}\n" for f in reversed(files)))
    adjust = b"private fn adjust(e:Event)->u64{match e{Event.More(s) if s>0 {make(s).value} _ {0}}}\n"
    leaf = (b"record Left(value:u64);\nrecord Right(value:u64,amount:u64);\nenum Event{More(u64),Empty(bool)}\n"
            b"private fn make(x:u64)->Left{Left(value:x)}\n" + adjust +
            b"private fn entry(n:u64)->u64{adjust(Event.More(n))}\nfn left()->u64{entry(1)}\n")
    middle = (b"use leaf;\n" + adjust.replace(b"e:Event", b"v:Event").replace(b"match e", b"match v") +
              b"private fn make(x:u64)->Right{Right(value:x,amount:0)}\n"
              b"fn total()->u64{wrap_add(left(),adjust(Event.More(2)))}\n")
    main = (b'use middle;\n// private fn entry(n:u64)\nfn main()->unit needs{stdout}{print(total())}\n'
            b'fn test_total()->bool{total()==3}\n')
    for file, body in zip(files, (leaf, middle, main)):
        (app / file).write_bytes(body)
    relock(app)
    for args, name in [(("--local", "make", "x", "width"), b"make"),
                       (("--local", "adjust", "e", "event"), b"adjust"),
                       (("--arm", "adjust", "0", "s", "reading"), b"adjust")]:
        result = json.loads(invoke(app, "plan", "--local", "entry", "n", "input", *args, failure="resolve"))
        error = result["detail"]["error"]
        assert "plan" not in result and error["code"] == "ambiguous_owner"
        assert (error["file"], error["byte"]) == (files[1], middle.index(b"fn " + name) + 3)
    for owner, code in [("2:make", "owner_not_found"), ("1:entry", "owner_not_found"),
                        ("00:make", "usage"), ("1024:make", "usage"), ("0:1:make", "usage")]:
        result = json.loads(invoke(app, "plan", "--local", owner, "x", "width", failure="resolve"))
        assert result["detail"]["error"]["code"] == code

    saved = WORK / "private.json"
    raw = invoke(app, "plan", "--local", "1:make", "x", "width", "--arm", "0:adjust", "0", "s", "reading",
                 "--field", "Left", "value", "amount", "--local", "0:make", "x", "size",
                 "--local", "entry", "n", "input")
    saved.write_bytes(raw)
    plan = json.loads(raw)["plan"]
    assert plan["files"] == files and [s.get("ownerFile") for s in plan["symbols"]] == [1, 0, None, 0, 0]
    expected = {
        files[0]: leaf.replace(b"Left(value:", b"Left(amount:").replace(b".value", b".amount")
        .replace(b"make(x:", b"make(size:").replace(b"amount:x", b"amount:size")
        .replace(b"More(s) if s>0 {make(s)", b"More(reading) if reading>0 {make(reading)")
        .replace(b"entry(n:", b"entry(input:").replace(b"More(n)", b"More(input)"),
        files[1]: middle.replace(b"make(x:", b"make(width:").replace(b"value:x", b"value:width"),
        files[2]: main,
    }
    replay(app, saved, expected, [[2, "test_total"]])
    # The same binding exists in the other file. Replay must still reject
    # a changed owner, a missing qualifier and a duplicate JSON key.
    for replacement, stage in [(b'"ownerFile":1,', "replay"), (b"", "resolve"),
                               (b'"ownerFile":0,"ownerFile":1,', "snapshot")]:
        saved.write_bytes(raw.replace(b'"ownerFile":0,', replacement, 1))
        reject(app, saved, stage)

    # The compiler knows the type returned by run, but its err payload is
    # opaque to oindex. Neither old nor new may hide a projection there.
    for field in (b"value", b"amount"):
        body = (middle + b"private fn send(x:u64,b:bool)->result<u64,Right>{err(make(x))}\n"
                b"fn read()->u64{match run(defer(send,2),true){ok(n){n}err(r){r." + field + b"}}}\n")
        (app / files[1]).write_bytes(body)
        relock(app)
        result = json.loads(invoke(app, "plan", "--field", "Left", "value", "amount", failure="resolve"))
        error = result["detail"]["error"]
        assert (error["code"], error["file"], error["byte"]) == ("rename_conflict", files[1], body.rindex(field))


def limits():
    # Cross the output buffer boundary and exercise growing byte offsets.
    source = (b"fn sink(x:u64)->unit{}\nfn use_all(n:u64)->unit{\n" + b"sink(n);\n" * 8191 +
              b"}\nfn main()->unit{}\nfn test_one()->bool{true}\n")
    app = single("many", source)
    selector = ("--local", "use_all", "n", "number")
    saved = WORK / "many.json"
    saved.write_bytes(invoke(app, "plan", *selector))
    plan = json.loads(saved.read_bytes())["plan"]
    assert plan["references"] == 8191 and len(plan["changes"][0]["sites"]) == 8192
    patch = WORK / "many.diff"
    invoke(app, "check", saved, "-o", patch)
    current = shutil.copytree(app, WORK / "large patch")
    run("git", "apply", patch, cwd=current)
    assert (current / "main.oil").read_bytes() == source.replace(b"(n:", b"(number:").replace(b"(n)", b"(number)")
    assert (current / "Oil.lock").read_bytes() == run(PROJECT, "lock", current)
    (app / "main.oil").write_bytes(source.replace(b"sink(n);", b"sink(n);sink(n);", 1))
    relock(app)
    result = json.loads(invoke(app, "plan", *selector, failure="resolve"))
    assert result["detail"]["error"]["code"] == "site_limit"

    borrowed = single("borrowed", (ROOT / "tests/exclusive/scoped.oil").read_bytes())
    result = json.loads(invoke(borrowed, "plan", "--local", "first", "data", "view"))
    assert result["plan"]["symbols"][0]["borrowed"]


def invalid(app):
    for code, *args in (
            ("owner_not_found", "--field", "OtherType", "value", "amount"),
            ("rename_conflict", "--field", "Sample", "value", "channel"),
            ("rename_conflict", "--arm", "adjust", "0", "s", "e"),
            ("binding_mismatch", "--arm", "adjust", "1", "wrong", "input"),
            ("arm_not_found", "--arm", "adjust", "2", "s", "input"),
            ("binding_mismatch", "--local", "adjust", "s", "input"),
            ("annotation_required", "--local", "main", "s", "input"),
            ("reserved_name", "--field", "Sample", "value", "while"),
            ("reserved_name", "--local", "main", "delta", "_"),
            ("reserved_name", "--arm", "adjust", "0", "_", "input"),
            ("usage", "--field", "Sample", "value", "bad-name"),
            ("no_change", "--field", "Sample", "value", "value"),
            ("duplicate_edit", *SELECT, *SELECT[:4])):
        data = json.loads(invoke(app, "plan", *args, failure="resolve"))
        assert data["detail"]["error"]["code"] == code, data
    # Each selector succeeds alone. Combined, the fields collide and
    # the locals shadow one another. Neither transaction may succeed.
    invoke(app, "plan", "--field", "Sample", "value", "n", "--field", "Sample", "channel", "n",
           failure="references")
    invoke(app, "plan", "--local", "adjust", "e", "r", "--arm", "adjust", "0", "s", "r",
           failure="candidate")
    for args in (("--rename", "main", "other"), ("--field", "Sample"), ("--arm", "adjust", "-1", "s", "n"),
                 SELECT[:4] * 33):
        invoke(app, "plan", *args, failure="usage")
    ambiguous = single("ambiguous", b"fn main()->unit{if true{let n:u64=2;}else{let n:u64=3;}}")
    data = json.loads(invoke(ambiguous, "plan", "--local", "main", "n", "i", failure="resolve"))
    assert data["detail"]["error"]["code"] == "ambiguous_local"
    invalid = single("broken", b"fn f(n:u64)->u64{n} fn main()->unit{let x=f(true);}")
    invoke(invalid, "plan", "--local", "f", "n", "k", failure="original")


def freshness(app, saved):
    # Even a same-size edit in an unselected file and a fresh lock do
    # not revive a plan. Changing only the manifest must also count.
    stale = shutil.copytree(app, WORK / "stale")
    source = stale / FILES[2]
    original = source.read_bytes()
    one = WORK / "one.json"
    one.write_bytes(invoke(stale, "plan", "--arm", "adjust", "1", "s", "positive"))
    source.write_bytes(original.replace(b"Keep", b"KEEP"))
    reject(stale, one, "pack")
    relock(stale)
    assert reject(stale, one, "snapshot")["reason"] == "stale_snapshot"
    source.write_bytes(original)
    with (stale / "Oil.pack").open("ab") as out:
        out.write(b"\n# still the same source files\n")
    relock(stale)
    reject(stale, one, "snapshot")
    data = saved.read_bytes()
    edited = WORK / "edited.json"
    for old, new in [(b'"type":"i64"', b'"type":"u64"'), (b'"projection"', b'"label"'),
                     (b'"test_other"', b'"test_another"'), (b'"vendor/sample.oil"', b'"../sample.oil"'),
                     (b'"references":13', b'"references":12'), (b'[0,0,36,36,', b'[0,0,37,36,'),
                     (b'"temperature"', b'"measurement"')]:
        assert old in data
        edited.write_bytes(data.replace(old, new, 1))
        assert reject(app, edited, "replay")["reason"] == "plan_mismatch"
    for bad in (b"{}", data + b"{}", data.replace(b'"old":"s"', b'"old":"s","old":"s"'),
                data.replace(b'"temperature"', b'"bad\\u0000name"')):
        edited.write_bytes(bad)
        reject(app, edited, "snapshot")
    alias = WORK / "alias"
    alias.symlink_to(app / "src")
    keep = WORK / "existing"
    keep.write_bytes(b"keep")
    dangling = WORK / "dangling"
    dangling.symlink_to("absent")
    for output in (alias / "new", app / "src" / ".." / "patch", app / "Oil.lock", keep, dangling, alias):
        invoke(app, "check", saved, "-o", output, failure="usage")
    assert dangling.is_symlink() and keep.read_bytes() == b"keep"
    invoke(app, "plan", *SELECT, failure="usage", TMPDIR=str(alias))
    for args in (("--only", "test_sample"), ("--timeout", "0"), ("--timeout", "86401")):
        reject(app, saved, "usage", *args)
    linked = shutil.copytree(app, WORK / "hardlink")
    os.link(linked / FILES[0], WORK / "external")
    reject(linked, saved, "pack")
    src = linked / FILES[0]
    src.unlink()
    src.symlink_to(WORK / "external")
    reject(linked, saved, "pack")


def failures():
    for label, test in [("false", b"fn test_false()->bool{false}"),
                        ("empty", b""), ("invalid", b"fn test_invalid(x:u64)->bool{true}"),
                        ("loop", b"fn test_loop()->bool{while true {};true}")]:
        failed = single(label, b"fn f(x:u64)->u64{x} fn main()->unit{}\n" + test)
        saved = WORK / f"{label}.json"
        saved.write_bytes(invoke(failed, "plan", "--local", "f", "x", "number"))
        detail = reject(failed, saved, "baseline", "--timeout", "1")["detail"]
        assert not detail["ok"] and detail["stage"] == "test"
        if label == "loop":
            assert detail["timedOut"] and detail["timeoutSeconds"] == 1


def drift(app, saved):
    # Change only the reverse pass's interpretation of a guard read.
    # The recovered source bytes still match. Evidence must not match.
    render = DRIVER.with_name("render.oil")
    source = render.read_bytes()
    render.write_bytes(source.replace(b'{ "guard" }', b'{ if cell(40)==0 { "guard" } else { "read" } }'))
    data = json.loads(invoke(app, "plan", *SELECT, failure="references"))
    assert data["reason"] == "changed_references"
    render.write_bytes(source)

    PROJECT.rename(PROJECT.with_name("real"))
    executable(PROJECT, '#!/bin/sh\nexec python3 -IB "$(dirname "$0")/../orename/drift.py" "$@"\n')
    assert reject(app, saved, "snapshot")["reason"] == "stale_snapshot"
    plan = WORK / "drift.json"
    plan.write_bytes(invoke(app, "plan", *SELECT))
    for attack, stage, reason in [
            ("unlocked", "baseline", "original_membership"),
            ("remove", "test", "candidate_tests"), ("move", "test", "candidate_tests"),
            ("fail", "test", "candidate_tests"), ("image", "build", "changed_image"),
            ("drift", "verify", "private_drift"), ("lock", "verify", "unreproducible_lock")]:
        result = reject(app, plan, stage, DRIFT=attack)
        assert result["reason"] == reason, result
        if attack in ("remove", "move"):
            assert result["detail"]["baseline"]["missing"][0]["name"] == "test_other"
        if attack == "fail":
            assert result["detail"]["suite"]["failed"] == 1
    for attack in ("add", "name", "position", "file", "partial"):
        result = reject(app, plan, "test", DRIFT=attack)
        assert result["reason"] == "candidate_membership", result
        if attack == "add":
            assert result["detail"]["baseline"]["added"] == [{"name": "test_extra", "file": FILES[2]}]
    out = WORK / "race.diff"
    invoke(app, "check", plan, "-o", out, failure="publish", DRIFT="race", DEST=str(out))
    assert out.read_bytes() == b"taken" and not list(WORK.glob(".orename.*"))
    changed = shutil.copytree(app, WORK / "live")
    assert reject(changed, plan, "patch", DRIFT="live", LIVE=str(changed))["reason"] == "changed_input"
    assert b"concurrent" in (changed / "Oil.pack").read_bytes()


with tempfile.TemporaryDirectory() as directory:
    WORK = Path(directory).resolve()
    SCRATCH = WORK / "temporary files"
    SCRATCH.mkdir()
    CHAIN = WORK / "tool chain"
    TOOLS = CHAIN / "tools"
    ENV = dict(os.environ, TMPDIR=str(SCRATCH), GIT_CEILING_DIRECTORIES=str(WORK),
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    toolchain()
    DRIVER = TOOLS / "orename/orename"
    PROJECT = TOOLS / "oproject/oproject"
    print(f"Testing {HOST} semantic edits", flush=True)
    app, saved = example()
    nested()
    callbacks()
    private_owners()
    limits()
    invalid(app)
    freshness(app, saved)
    failures()
    drift(app, saved)
    print(f"Verified {HOST} plans, forward and inverse sites, images, suites, lock replay and refusals", flush=True)
