"""End-to-end checks in temporary trees, including the cross-architecture CLI."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/project"
FILES = ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"]
MIXER = ROOT / "examples/agent-cycle/project"
VOLUME, MAIN = "vendor/volume.oil", "src/main.oil"
MUST, BORROWS = "--must-use", "--strict-borrows"
BOTH = (MUST, BORROWS)
TARGET = sys.argv[1]
EMULATOR = sys.argv[2] if len(sys.argv) == 3 else None


def executable(path, body):
    path.write_text(body)
    path.chmod(0o700)


def toolchain():
    """Copy only the drivers under test. Never replace a checked-in tool."""
    for name in ("oheal", "opack", "oproject", "ofix", "orepair"):
        shutil.copytree(ROOT / "tools" / name, TOOLS / name)
    for name in ("lib", "targets", "tools/oindex"):
        (CHAIN / name).symlink_to(ROOT / name)
    (CHAIN / "seeds").mkdir()
    seed = ROOT / "seeds" / f"oil-{TARGET}"
    if not EMULATOR:
        (CHAIN / "seeds" / seed.name).symlink_to(seed)
        return
    # No binfmt setup. A test-only seed launcher runs the guest compiler,
    # then puts an exec wrapper beside each guest ELF. A cached test runner
    # must still find its image after oproject removes the build directory.
    # Kill and timeout still target the actual test process.
    bindir = WORK / "bin"
    bindir.mkdir()
    cpu = {"linux-arm64": "aarch64", "linux-x64": "x86_64"}[TARGET]
    executable(bindir / "uname", f"#!/bin/sh\necho Linux {cpu}\n")
    ENV["PATH"] = str(bindir) + os.pathsep + ENV["PATH"]
    executable(CHAIN / "seeds" / seed.name, f"""#!/usr/bin/env bash
set -eu
qemu={shlex.quote(str(Path(EMULATOR).resolve()))}
seed={shlex.quote(str(seed))}
if [[ $1 != build ]]; then exec "$qemu" "$seed" "$@"; fi
"$qemu" "$seed" "$@"
while [[ $1 != -o ]]; do shift; done
hash=$(sha256sum <"$2")
hash=${{hash%% *}}
if [[ $2 == */tests ]]; then
    image={shlex.quote(str(WORK))}/"$hash.elf"
    mv "$2" "$image"
    printf '#!/usr/bin/env bash\\nexec %q %q "$@"\\n' "$qemu" "$image" >"$2"
else
    mv "$2" "$2.elf"
    printf '#!/usr/bin/env bash\\n# %s\\nexec %q "$0.elf" "$@"\\n' "$hash" "$qemu" >"$2"
fi
chmod +x "$2"
""")


def run(*args, cwd=None, code=0, **overrides):
    p = subprocess.run(args, cwd=cwd or WORK, env={**ENV, **overrides},
                       capture_output=True, input=b"untrusted stdin", timeout=45)
    assert p.returncode == code, p
    assert not list(SCRATCH.iterdir()), p
    return p.stdout


def tree(app):
    result = {}
    for path in [app, *app.rglob("*")]:
        stat = path.lstat()
        body = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
        result[path.relative_to(app)] = stat.st_ino, stat.st_mode, stat.st_mtime_ns, body
    return result


def heal(app, command, *args, stage, code=0, **env):
    before = tree(app)
    raw = run(DRIVER, command, app.name, *args, code=code, **env)
    if env.get("ATTACK") != "concurrent":
        assert tree(app) == before, args
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1 and b"../b/" not in raw, raw
    data = json.loads(raw)
    assert data["schema"] == "oil.heal.v1" and data["ok"] is (code == 0), data
    assert data["stage"] == stage, data
    if stage != "usage":
        assert data["command"] == command and data["target"] == TARGET, data
        if MUST in args or BORROWS in args:
            assert data["checks"] == dict(mustUse=MUST in args, strictBorrows=BORROWS in args), data
        else:
            assert "checks" not in data, data
    if code:
        assert data["message"] and "fix" not in data and "patchSha256" not in data, data
    return data


def diagnose(app, status="repairable", flags=()):
    data = heal(app, "diagnose", *flags, stage="diagnose")
    assert data["status"] == status and re.fullmatch("[a-f0-9]{64}", data["snapshot"]), data
    assert data["diagnosis"]["patch"] == [] and "after" not in data, data
    return data["snapshot"]


def reject(app, token, stage, *args, code=2, **env):
    output = WORK / "absent.diff"
    data = heal(app, "repair", "--snapshot", token, "-o", output, *args, stage=stage, code=code, **env)
    assert not os.path.lexists(output), data
    return data


def relock(app):
    (app / "Oil.lock").write_bytes(run(PROJECT, "lock", app))


def digest(body):
    return sha256(body).hexdigest()


def source_id(sources):
    return digest(b"".join(p.encode() + b"\0" + raw + b"\0" for p, raw in sources.items()))


def replay(app, token, paths, expected, edits, flags=(), baseline=()):
    output = WORK / (app.name + ".diff")
    data = heal(app, "repair", "--snapshot", token, "-o", output.name, "--max-edits", str(edits),
                *flags, *baseline, "--timeout", "3", stage="publish")
    assert data["status"] == "repaired" and data["snapshot"] == token
    assert data["patchSha256"] == digest(output.read_bytes())
    assert data["before"] == json.loads(run(PROJECT, "test", app, "--locked", *flags, "--timeout", "3", code=2))
    # Cross-check both nested reports with the standalone ofix driver.
    assert data["diagnosis"] == json.loads(run(FIX, "--max-edits", "0", *paths, cwd=app, code=1))
    fix = data["fix"]
    assert fix == json.loads(run(FIX, "--max-edits", str(edits), *paths, cwd=app))
    assert fix["checks"] == edits + 1 and len(fix["patch"]) == edits
    original = {p: (app / p).read_bytes() for p in paths}
    assert fix["snapshot"] == source_id(original)
    candidate = original.copy()
    for e in fix["patch"]:
        name, lo, hi = e["file"], e["byte"], e["endByte"]
        old, new = e["expected"].encode(), e["replacement"].encode()
        assert candidate[name][lo:hi] == original[name][lo:hi] == old == b'"' + new + b'"'
        candidate[name] = candidate[name][:lo] + new + candidate[name][hi:]
    assert candidate == expected and fix["candidateSnapshot"] == source_id(candidate)
    assert fix["dirtySources"] == [
        {"file": p, "sha256": digest(original[p]), "candidateSha256": digest(expected[p])}
        for p in paths if original[p] != expected[p]]
    applied = shutil.copytree(app, WORK / ("replayed " + app.name))
    run("git", "apply", "--check", output, cwd=applied)
    run("git", "apply", output, cwd=applied)
    for p in paths:
        assert (applied / p).read_bytes() == expected[p]
    assert (applied / "Oil.pack").read_bytes() == (app / "Oil.pack").read_bytes()
    assert (applied / "Oil.lock").read_bytes() == run(PROJECT, "lock", applied)
    assert json.loads(run(PROJECT, "check", applied, "--locked", *flags))["ok"]
    after = json.loads(run(PROJECT, "test", applied, "--locked", *flags, "--timeout", "3"))
    assert data["after"] == after and after["locked"]
    if baseline:
        guarded = json.loads(run(PROJECT, "test", applied, "--locked", *baseline, *flags))
        assert guarded.pop("baseline") == data["baseline"] and guarded == after
    else:
        assert "baseline" not in data
    if flags:
        assert data["before"]["checks"] == dict(data["checks"], verified=False)
        assert after["checks"] == dict(data["checks"], verified=True)
    else:
        assert "checks" not in data["before"] and "checks" not in after
    n = after["suite"]["passed"]
    assert data["membership"] == {"ok": True, "required": n, "discovered": n, "missing": [], "added": []}
    return data, applied


def example():
    app = shutil.copytree(EXAMPLE, WORK / "stock $(false) λ")
    for name, old, bad in [(FILES[2], b"order(20, 8)", b'order("20", "8")'),
                           (FILES[1], b"order(2, 7)", b'order("2", 7)')]:
        path = app / name
        path.write_bytes(path.read_bytes().replace(old, bad))
    relock(app)
    token = diagnose(app)
    assert diagnose(app) == token
    data, _ = replay(app, token, FILES, {p: (EXAMPLE / p).read_bytes() for p in FILES}, 5)
    issue = data["diagnosis"]["remaining"]["diagnostics"][0]
    assert issue["file"] == FILES[1] and issue["declaration"]["file"] == FILES[0]
    assert data["after"]["suite"]["passed"] == 3
    for limit in ("0", "3"):
        partial = reject(app, token, "repair", "--max-edits", limit, code=1)
        assert partial["status"] == "budget" and not partial["remaining"]["ok"] and "after" not in partial
        assert partial["reason"] == "edit_limit" and partial["appliedEdits"] == int(limit)
    return app, token


def private_dependencies():
    # A transitive import and package edge. Both modules declare private
    # edge(), but only the left one takes a width. Keep the root unchanged
    # throughout the edits, including the run with a wrong, well-typed width.
    app = shutil.copytree(ROOT / "examples/tiles", WORK / "tiles")
    paths = ("src/left.oil", "src/right.oil", MAIN)
    left, right, main = paths
    (app / "Oil.pack").write_text(
        "root map\npackage map\ndep end\nsource src/main.oil\n"
        "package end\ndep start\nsource src/right.oil\npackage start\nsource src/left.oil\n")
    sources = {p: (app / p).read_bytes() for p in paths}
    sources[main] = sources[main].replace(b"use left;\n", b"")
    sources[left] += b"\nfn test_floor()->bool{first_tile(63)==0}\n"
    sources[right] = b"use left;\n" + sources[right]
    for p in paths:
        (app / p).write_bytes(sources[p])
    relock(app)
    saved = WORK / "previous full suite.json"
    saved.write_bytes(run(PROJECT, "test", app, "--locked", *BOTH))
    baseline = ("--baseline", saved.name)
    options = (*baseline, *BOTH)

    sources[left] = (sources[left].replace(b"edge(pixel: u64)", b"edge(pixel: u64, width: u8)")
                     .replace(b"pixel / 64", b"if width == 0 { 0 } else { pixel / width }")
                     .replace(b"edge(pixel)", b"edge(pixel, 64)"))
    sources[right] += b"\nfn test_boundary()->bool{edge(63)==1 && first_tile(63)==0}\n"
    (app / left).write_bytes(sources[left].replace(b"pixel, 64", b'pixel, "64"'))
    (app / right).write_bytes(sources[right].replace(b"edge(63)", b'edge("63")'))
    relock(app)
    first = heal(app, "diagnose", *options, stage="diagnose")
    token = first["snapshot"]
    assert first["status"] == "repairable" and first["baseline"] == dict(
        ok=True, required=5, discovered=6, missing=[], added=[dict(name="test_boundary", file=right)])
    issue, = first["diagnosis"]["remaining"]["diagnostics"]
    assert issue["file"] == issue["declaration"]["file"] == left and issue["parameter"] == "width"

    # The intermediate combined offsets include two fewer bytes in left.
    partial = reject(app, token, "repair", *options, "--max-edits", "1", code=1)
    assert partial["appliedEdits"] == 1 and partial["reason"] == "edit_limit"
    second = shutil.copytree(app, WORK / "one private edit")
    (second / left).write_bytes(sources[left])
    seed = CHAIN / "seeds" / f"oil-{TARGET}"
    direct = run(seed, "check", "--json", "--detail", *BOTH, *paths, cwd=second, code=2)
    assert partial["remaining"] == json.loads(direct)
    issue, = partial["remaining"]["diagnostics"]
    assert issue["file"] == issue["declaration"]["file"] == right and issue["parameter"] == "pixel"
    copy = WORK / "renamed baseline"
    copy.write_bytes(saved.read_bytes())
    data, applied = replay(app, token, paths, sources, 2, BOTH, ("--baseline", copy))
    assert data["baseline"] == first["baseline"] and data["membership"]["required"] == 6
    assert [e["rule"] for e in data["fix"]["patch"]] == ["unquote.u8", "unquote.u64"]

    # Neither changing the test policy nor replacing a prior report is
    # interchangeable with the reviewed diagnosis, even for the same names.
    reject(app, token, "snapshot", *BOTH)
    copy.write_bytes(saved.read_bytes() + b"\n")
    reject(app, token, "snapshot", "--baseline", copy, *BOTH)
    for flag in BOTH:
        bad = heal(app, "diagnose", *baseline, flag, stage="baseline", code=2)
        assert next(f for f in BOTH if f != flag) in bad["message"]
    copy.write_bytes(run(PROJECT, "test", applied, "--locked", "--only", "test_aligned"))
    heal(app, "diagnose", "--baseline", copy, *BOTH, stage="baseline", code=2)
    heal(app, "diagnose", *baseline, *baseline, stage="usage", code=2)
    copy.write_bytes(b" " * (8 * 1024 * 1024 + 1))
    heal(app, "diagnose", "--baseline", copy, stage="snapshot", code=2)

    wrong = shutil.copytree(app, WORK / "wrong width")
    (wrong / left).write_bytes((app / left).read_bytes().replace(b'"64"', b'"65"'))
    relock(wrong)
    reject(wrong, token, "snapshot", *options)
    failure = reject(wrong, diagnose(wrong, flags=options), "test", *options)
    failed, = [t for t in failure["after"]["suite"]["tests"] if not t["ok"]]
    assert failed["file"] == main and failed["name"] == "test_aligned"

    # The new boundary test hides the lost test in a count-only comparison.
    # A fresh diagnosis without a prior report cannot see this earlier loss.
    (app / left).write_bytes((app / left).read_bytes().replace(b"fn test_floor", b"private fn test_floor"))
    relock(app)
    diagnose(app, flags=BOTH)
    missing = heal(app, "diagnose", *options, stage="baseline", code=2)
    assert missing["baseline"] == dict(first["baseline"], ok=False, discovered=5,
                                       missing=[dict(file=left, name="test_floor")])
    stopped = reject(app, missing["snapshot"], "baseline", *options)
    assert stopped["baseline"] == missing["baseline"] and "before" not in stopped


def callback_calls():
    body = (b'private fn inc(x:u64)->u64{wrap_add(x,1)}\n'
            b'private fn call(f:fn(u64)->u64,n:u64)->u64{f(n)}\n'
            b'fn test_call()->bool{call(inc,"0")==1}\nfn main()->unit{}')
    app = single("callback", body)
    seed = CHAIN / "seeds" / f"oil-{TARGET}"
    direct = run(seed, "check", "--json", "--detail", *BOTH, "main.oil", cwd=app, code=2)
    first = heal(app, "diagnose", *BOTH, stage="diagnose")
    assert first["status"] == "repairable" and first["diagnosis"]["remaining"] == json.loads(direct)
    issue, = first["diagnosis"]["remaining"]["diagnostics"]
    assert issue["parameter"] == "n" and issue["argumentIndex"] == 1

    # An earlier unquote shifts both the declaration and the call. At the
    # budget stop the remaining diagnostic must match the first copy exactly.
    (app / "main.oil").write_bytes(body.replace(b"wrap_add(x,1)", b'wrap_add(x,"1")'))
    relock(app)
    token = diagnose(app, flags=BOTH)
    partial = reject(app, token, "repair", *BOTH, "--max-edits", "1", code=1)
    assert partial["reason"] == "edit_limit" and partial["appliedEdits"] == 1
    assert partial["remaining"] == json.loads(direct) and "after" not in partial
    expected = {"main.oil": body.replace(b'call(inc,"0")', b"call(inc,0)")}
    data, _ = replay(app, token, ["main.oil"], expected, 2, BOTH)
    assert data["after"]["suite"]["passed"] == 1

    # A callback argument itself must be a valid name before any repair.
    bad = single("quoted callback", body.replace(b'call(inc,', b'call("inc",'))
    failure = reject(bad, diagnose(bad, "unsupported", BOTH), "diagnose", *BOTH, code=1)
    assert failure["diagnosis"]["remaining"]["diagnostics"][0]["message"] == "expected callback name"
    assert failure["appliedEdits"] == 0 and "before" not in failure


def signed_and_option_calls():
    # The inner call has a signed parameter and a callback. Its edit shifts
    # the outer boolean argument, which follows an option.
    body = (b'private fn inc(x:u64)->u64{wrap_add(x,1)}\n'
            b'private fn call(i:i64,f:fn(u64)->u64,n:u64)->u64{if i<0{f(n)}else{n}}\n'
            b'private fn show(v:option<u64>,flag:bool)->bool{match v{some(x){flag && x==42} none{false}}}\n'
            b'fn test_call()->bool{show(some(call(-1,inc,"41")),"true")}\nfn main()->unit{}')
    app = single("signed and option", body)
    first = heal(app, "diagnose", *BOTH, stage="diagnose")
    issue, = first["diagnosis"]["remaining"]["diagnostics"]
    assert first["status"] == "repairable" and (issue["parameter"], issue["argumentIndex"]) == ("n", 2)
    token = first["snapshot"]
    partial = reject(app, token, "repair", *BOTH, "--max-edits", "1", code=1)
    assert partial["reason"] == "edit_limit" and partial["appliedEdits"] == 1
    intermediate = body.replace(b'"41"', b'41')
    issue, = partial["remaining"]["diagnostics"]
    assert (issue["parameter"], issue["argumentIndex"], issue["byte"]) == ("flag", 1, intermediate.index(b'"true"'))
    expected = {"main.oil": intermediate.replace(b'"true"', b'true')}
    data, _ = replay(app, token, ["main.oil"], expected, 2, BOTH)
    assert [(e["step"], e["rule"]) for e in data["fix"]["patch"]] == [(2, "unquote.bool"), (1, "unquote.u64")]
    assert data["after"]["suite"]["passed"] == 1

    # A later borrow conflict still blocks publication of both edits.
    bad = single("borrow conflict", body + b'\nfn conflict()->result needs{native}{'
                 b'let s=packed_slice(0,1); borrow view=s; slice_put(s,0,1)}')
    failed = reject(bad, diagnose(bad, flags=BOTH), "repair", *BOTH, code=1)
    assert failed["status"] == "unsupported" and failed["appliedEdits"] == 2 and "after" not in failed
    assert failed["remaining"]["diagnostics"][0]["message"] == "cannot write to slice while borrowed"


def result_option_calls():
    # The outer byte string is identical to the quoted boolean target.
    # Keep it intact as the inner edit moves both spans.
    body = b"""private fn hit(r:result<option<u64>,u64>,n:u16)->bool{
    match r{ok(v){match v{some(x){x==n} none{false}}} err(e){false}}
}
private fn check(a:result<option<bool>,u64>,b:result<option<bytes>,u64>,flag:bool)->bool{
    let enabled=match a{ok(v){match v{some(x){x} none{false}}} err(e){false}};
    match b{ok(v){match v{some(s){enabled && flag && len(s)==4} none{!enabled && !flag}}}
            err(e){!enabled && e==7}}
}
fn test_hit()->bool{check(ok(some(hit(ok(some(42)),"42"))),ok(some("true")),"true")}
fn test_empty()->bool{check(ok(none),ok(none),false)}
fn test_error()->bool{check(err(1),err(7),true)}
fn main()->unit{}
"""
    intermediate = body.replace(b'"42"', b'42')
    good = intermediate.replace(b',"true"', b',true')
    app = single("optional successes", good)
    prior = WORK / "result option baseline"
    prior.write_bytes(run(PROJECT, "test", app, "--locked", *BOTH))
    baseline = ("--baseline", prior)
    flags = (*BOTH, *baseline)
    (app / "main.oil").write_bytes(body)
    relock(app)
    token = diagnose(app, flags=flags)
    stop = reject(app, token, "repair", *flags, "--max-edits", "1", code=1)
    assert stop["reason"] == "edit_limit" and stop["appliedEdits"] == 1
    issue, = stop["remaining"]["diagnostics"]
    assert (issue["parameter"], issue["argumentIndex"], issue["byte"]) == ("flag", 2, intermediate.rindex(b'"true"'))
    data, _ = replay(app, token, ["main.oil"], {"main.oil": good}, 2, BOTH, baseline)
    assert [(e["step"], e["rule"]) for e in data["fix"]["patch"]] == [(2, "unquote.bool"), (1, "unquote.u16")]
    assert data["after"]["suite"]["passed"] == 3

    # A conflicting payload exposed by the inner edit blocks the whole diff.
    bad = single("wrong payload", body.replace(b'ok(some("true"))', b'ok(some(true))'))
    failure = reject(bad, diagnose(bad, flags=flags), "repair", *flags, code=1)
    assert failure["status"] == "unsupported" and failure["appliedEdits"] == 1
    assert failure["remaining"]["diagnostics"][0]["message"] == "result payload type mismatch"
    hidden = single("hidden empty", body.replace(b"fn test_empty", b"private fn test_empty") +
                    b"fn test_other()->bool{true}\n")
    lost = heal(hidden, "diagnose", *flags, stage="baseline", code=2)
    failure = reject(hidden, lost["snapshot"], "baseline", *flags)
    assert failure["baseline"]["missing"] == [dict(file="main.oil", name="test_empty")]
    assert failure["baseline"]["added"] == [dict(file="main.oil", name="test_other")]
    return app


def record_calls():
    # Each record is one argument. The inner repair shortens the outer
    # call, whose first record also supplies the receiver's type variable.
    body = b"""record Box<T>(item:option<T>);
record Entry<K,V>(key:K,item:option<V>);
private fn check_box(b:Box<u64>,n:u8)->bool{match b.item{some(v){v==n} none{false}}}
private fn enabled<Key>(e:Entry<Key,bool>,b:Box<bool>,flag:bool)->bool{
    match e.item{
        some(old){match b.item{some(v){!old && v && flag} none{false}}}
        none{match b.item{some(v){false} none{!flag}}}
    }
}
fn test_hit()->bool{enabled(Entry(1,some(false)),Box(some(check_box(Box(some(42)),"42"))),"true")}
fn test_empty()->bool{enabled(Entry("x",none),Box(none),false)}
fn main()->unit{}
"""
    intermediate = body.replace(b'"42"', b'42')
    good = intermediate.replace(b'"true"', b'true')
    app = single("optional records", good)
    prior = WORK / "record baseline"
    prior.write_bytes(run(PROJECT, "test", app, "--locked", *BOTH))
    baseline = ("--baseline", prior)
    flags = (*BOTH, *baseline)
    (app / "main.oil").write_bytes(body)
    relock(app)
    token = diagnose(app, flags=flags)
    stop = reject(app, token, "repair", *flags, "--max-edits", "1", code=1)
    assert stop["reason"] == "edit_limit" and stop["appliedEdits"] == 1
    issue, = stop["remaining"]["diagnostics"]
    assert (issue["parameter"], issue["argumentIndex"], issue["byte"]) == ("flag", 2, intermediate.index(b'"true"'))
    data, _ = replay(app, token, ["main.oil"], {"main.oil": good}, 2, BOTH, baseline)
    first, = data["diagnosis"]["remaining"]["diagnostics"]
    assert (first["parameter"], first["argumentIndex"]) == ("n", 1)
    assert [(e["step"], e["rule"]) for e in data["fix"]["patch"]] == [(2, "unquote.bool"), (1, "unquote.u8")]
    assert data["after"]["suite"]["passed"] == 2

    bad = single("ambiguous flag", body.replace(b'"true"', b'"yes"'))
    failure = reject(bad, diagnose(bad, flags=flags), "repair", *flags, code=1)
    assert failure["reason"] == "ambiguous_boolean" and failure["appliedEdits"] == 1
    bad = single("wrong box", body.replace(b'"42"', b'"41"'))
    failure = reject(bad, diagnose(bad, flags=flags), "test", *flags)
    assert failure["after"]["suite"]["failed"] == 1
    return app


def array_calls():
    marker = WORK / "ran main"
    effect = f'let _discard_probe=file_write_new("{marker}",0,0);'.encode()
    body = (b'private fn check_copy(a:[u64;2],r:result<[u64;2],u64>,tag:option<bool>,n:u8)->bool{\n'
            b'    match r{ok(v){match tag{some(t){t && a[0]==1 && v[0]==n} none{false}}} err(i){i==n}}\n'
            b'}\nprivate fn enabled(a:[u64;1],v:option<bool>,flag:bool)->bool{'
            b'match v{some(t){t && flag} none{false}}}\n'
            b'fn test_hit()->bool{enabled([1],some(check_copy([1,2,],array_set([1,2],0,42),'
            b'some(true),"42")),"true")}\n'
            b'fn test_miss()->bool{let a=[1,2];check_copy(a,array_set(a,3,4),none,3)}\n'
            b'fn main()->unit needs{native,fs}{' + effect + b'}')
    good = body.replace(b'"42"', b'42').replace(b'"true"', b'true')
    app = single("array calls", good)
    prior = WORK / "array baseline"
    prior.write_bytes(run(PROJECT, "test", app, "--locked", *BOTH))
    baseline = ("--baseline", prior)
    flags = (*BOTH, *baseline)
    (app / "main.oil").write_bytes(body)
    relock(app)
    token = diagnose(app, flags=flags)
    partial = reject(app, token, "repair", *flags, "--max-edits", "1", code=1)
    assert partial["reason"] == "edit_limit" and partial["appliedEdits"] == 1
    issue, = partial["remaining"]["diagnostics"]
    assert (issue["parameter"], issue["argumentIndex"]) == ("flag", 2)
    data, _ = replay(app, token, ["main.oil"], {"main.oil": good}, 2, BOTH, baseline)
    assert [(e["step"], e["rule"]) for e in data["fix"]["patch"]] == [(2, "unquote.bool"), (1, "unquote.u8")]
    assert data["after"]["suite"]["passed"] == 2

    # No source or lock diff for a wrong input width, a lost test or a
    # candidate which compiles but no longer proves the update.
    for name, old, new in (("array width", b'[1,2,]', b'[1]'),
                           ("result width", b'array_set([1,2]', b'array_set([1]')):
        bad = single(name, body.replace(old, new))
        failure = reject(bad, diagnose(bad, "unsupported", BOTH), "diagnose", *BOTH, code=1)
        assert failure["reason"] == "type_pair" and failure["appliedEdits"] == 0
    renamed = single("changed test", body.replace(b'test_miss', b'test_other'))
    missing = heal(renamed, "diagnose", *flags, stage="baseline", code=2)
    failure = reject(renamed, missing["snapshot"], "baseline", *flags)
    assert [t["name"] for t in failure["baseline"]["missing"]] == ["test_miss"]
    bad = single("wrong update", body.replace(b'"42"', b'"41"'))
    failure = reject(bad, diagnose(bad, flags=flags), "test", *flags)
    assert failure["after"]["suite"]["failed"] == 1
    # A bytes-producing expression may have effects. Neither the expression
    # nor the application entry point should run during repair.
    side = good.split(b'fn main()')[0] + b'fn side()->bytes needs{native,fs}{' + effect + b'"42"}\n'
    bad = single("array side effect", side + b'fn main()->unit needs{native,fs}{'
                 b'let b=check_copy([1,2],array_set([1,2],0,42),some(true),side());}')
    failure = reject(bad, diagnose(bad, "unsupported", BOTH), "diagnose", *BOTH, code=1)
    assert failure["reason"] == "not_literal" and failure["appliedEdits"] == 0
    assert not marker.exists()
    return app


def rejected_call():
    # Computed lengths are valid Oil but outside the scanner's literal subset.
    body = (b'private fn inc(x:u64)->u64{wrap_add(x,1)}\n'
            b'private fn call(a:[u64;1+1],f:fn(u64)->u64,n:u64)->u64{f(n)}\n'
            b'fn test_call()->bool{call([0,1],inc,"0")==1}\nfn main()->unit{}')
    app = single("array prefix", body)
    failed = heal(app, "diagnose", *BOTH, stage="diagnose", code=2)
    assert failed["reason"] == "declaration_mismatch" and failed["appliedEdits"] == 0
    seed = CHAIN / "seeds" / f"oil-{TARGET}"
    direct = run(seed, "check", "--json", "--detail", *BOTH, "main.oil", cwd=app, code=2)
    assert failed["remaining"] == json.loads(direct)

    # The same refusal after one valid edit still returns the fresh diagnostic.
    (app / "main.oil").write_bytes(body.replace(b"wrap_add(x,1)", b'wrap_add(x,"1")'))
    relock(app)
    later = reject(app, diagnose(app, flags=BOTH), "repair", *BOTH)
    assert later["reason"] == "declaration_mismatch" and later["appliedEdits"] == 1
    assert later["remaining"] == json.loads(direct) and "after" not in later


def mixer_sources(app):
    sources = {p: (app / p).read_bytes() for p in (VOLUME, MAIN)}
    sources[MAIN] = sources[MAIN].replace(b'volume_byte("42", "true")', b"volume_byte(42, true)")
    return sources


def policies():
    app = shutil.copytree(MIXER, WORK / "mixer")
    modes = [(), (MUST,), (BORROWS,), BOTH]
    tokens = {flags: diagnose(app, flags=flags) for flags in modes}
    assert len(set(tokens.values())) == 4
    assert diagnose(app, flags=BOTH[::-1]) == tokens[BOTH]
    for flags, token in tokens.items():
        for other in modes:
            if other != flags:
                stale = reject(app, token, "snapshot", *other)
                assert stale["snapshot"] == tokens[other] and "diagnosis" not in stale
    for args in [(MUST, MUST), (BORROWS, MUST, BORROWS), (MUST, "false"), ("--strict-borrows=true",)]:
        heal(app, "diagnose", *args, stage="usage", code=2)
        reject(app, tokens[BOTH], "usage", *args)

    # The same source edits should pass every policy. Keep a full passing
    # report from each repair and warm each policy's cache entry separately.
    cache = WORK / "cache"
    keys = {}
    patches = set()
    reports = {}
    for i, flags in enumerate(modes):
        copy = shutil.copytree(app, WORK / f"mode {i}")
        data, applied = replay(copy, tokens[flags], [VOLUME, MAIN], mixer_sources(copy), 2, flags[::-1])
        patches.add(data["patchSha256"])
        reports[flags] = data["after"]
        assert data["membership"]["required"] == 3
    assert len(patches) == 1
    test = (PROJECT, "test", applied, "--locked", "--timeout", "3", "--cache-dir", cache)
    for flags in modes:
        cold = json.loads(run(*test, *flags))
        info = cold.pop("cache")
        assert cold == reports[flags] and not info["hit"]
        keys[flags] = info["key"]
    assert len(set(keys.values())) == 4

    # Even an existing passing runner cannot waive the baseline's policy.
    # A legacy baseline can be strengthened without changing the cache key.
    baseline = WORK / "baseline.json"
    saved = tree(cache)
    for required in modes:
        baseline.write_text(json.dumps(reports[required]))
        for flags in modes:
            missing = [option for option in required if option not in flags]
            warm = json.loads(run(*test, *flags, "--baseline", baseline, code=2 if missing else 0))
            assert warm["cache"] == dict(hit=True, key=keys[flags])
            if missing:
                assert warm["stage"] == "baseline" and missing[0] in warm["message"] and "suite" not in warm
            else:
                assert warm["baseline"] == data["membership"] and warm["suite"] == reports[flags]["suite"]
    reject(app, tokens[BOTH], "usage", *BOTH, "--cache-dir", cache)
    assert tree(cache) == saved


def policy_failures():
    # A second problem emerges only after both supported edits. Prove that
    # the other mode alone passes, and compare the exact diagnostic against
    # the locked project driver on that independently applied patch.
    for flag, other, old, new, reason in [
            (MUST, BORROWS, b"try slice_put", b"slice_put", "discarded-result"),
            (BORROWS, MUST, b"let written", b"borrow early = packet;\n    let written",
             "cannot write to slice while borrowed")]:
        app = shutil.copytree(MIXER, WORK / ("broken " + flag))
        path = app / MAIN
        path.write_bytes(path.read_bytes().replace(old, new))
        relock(app)
        _, applied = replay(app, diagnose(app, flags=(other,)), [VOLUME, MAIN], mixer_sources(app), 2, (other,))
        for flags in [(flag,), BOTH]:
            bad = reject(app, diagnose(app, flags=flags), "repair", *flags, code=1)
            assert bad["status"] == "unsupported" and "after" not in bad
            result = json.loads(run(PROJECT, "test", applied, "--locked", *flags, code=2))
            assert result["stage"] == "check" and result["checks"] == dict(bad["checks"], verified=False)
            assert result["check"] == bad["remaining"] and "suite" not in result
            issue, = bad["remaining"]["diagnostics"]
            assert issue["file"] == MAIN and reason in (issue["code"], issue["message"])
        # With the call already fixed, the policy error is the first one.
        token = diagnose(applied, "unsupported", BOTH)
        first = reject(applied, token, "diagnose", *BOTH, code=1)
        assert first["diagnosis"]["remaining"] == bad["remaining"] and "before" not in first


def missing_enforcement(app):
    # A compiler that ignores either flag can still diagnose the bad call.
    # The real project driver's probes must prevent even the first edit.
    launcher = CHAIN / "seeds" / f"oil-{TARGET}"
    real = launcher.with_name("original")
    launcher.rename(real)
    for flag in BOTH:
        executable(launcher, f"""#!/usr/bin/env bash
set -eu
args=()
for value in "$@"; do
    if [[ $value != {flag} ]]; then args+=("$value"); fi
done
exec {shlex.quote(str(real))} "${{args[@]}}"
""")
        data = reject(app, diagnose(app, flags=BOTH), "before", *BOTH)
        assert data["before"]["message"] == f"compiler did not enforce {flag}" and "after" not in data
        assert data["before"]["checks"] == dict(data["checks"], verified=False)
    real.replace(launcher)


def single(name, body):
    app = WORK / name
    app.mkdir()
    (app / "Oil.pack").write_text("root app\npackage app\nsource main.oil\n")
    (app / "main.oil").write_bytes(body)
    relock(app)
    return app


def narrow():
    marker = WORK / "executed"
    body = ('// λ original quotes "255"\r\n'
            'fn allowed(n:u8, flag:bool)->bool{flag && n==255}\r\n'
            f'fn main()->unit needs{{native,fs}}{{let wrote=file_write_new("{marker}",0,0);}}\r\n'
            'fn test_width()->bool{allowed("255","true")}').encode()
    app = single("narrow", body)
    good = body.replace(b'allowed("255","true")', b'allowed(255,true)')
    data, _ = replay(app, diagnose(app), ["main.oil"], {"main.oil": good}, 2)
    assert {e["rule"] for e in data["fix"]["patch"]} == {"unquote.bool", "unquote.u8"}
    assert not marker.exists()
    # One supported edit followed by overflow must not leak a partial patch.
    app = single("overflow", body.replace(b'allowed("255"', b'allowed("256"'))
    error = reject(app, diagnose(app), "repair", code=1)
    assert error["status"] == "unsupported" and error["remaining"]["diagnostics"][0]["expectedType"] == "u8"
    assert error["reason"] == "decimal_out_of_range" and error["appliedEdits"] == 1
    app = single("ambiguous", body.replace(b'"true"', b'"yes"'))
    reject(app, diagnose(app, "unsupported"), "diagnose", code=1)
    assert not marker.exists()


def paths_and_freshness(app, token):
    for args in [("--only", "test_remaining"), ("--unlocked",), ("--timeout", "0"),
                 ("--snapshot", token), ("--max-edits", "65"), ("--baseline", "other")]:
        reject(app, token, "usage", *args)
    alias = WORK / "alias"
    alias.symlink_to(app / "src")
    dangling = WORK / "dangling"
    dangling.symlink_to(WORK / "absent")
    keep = WORK / "keep"
    keep.write_bytes(b"preserve")
    for out in (alias / "out", "/" + str(app / "out"), app / "../" / app.name / "out",
                app / "Oil.lock", dangling, keep, alias, SCRATCH):
        heal(app, "repair", "--snapshot", token, "-o", out, stage="usage", code=2)
    assert dangling.is_symlink() and keep.read_bytes() == b"preserve"
    heal(app, "diagnose", stage="usage", code=2, TMPDIR=str(alias))
    stale = shutil.copytree(app, WORK / "stale")
    source = stale / FILES[0]
    source.write_bytes(source.read_bytes().replace(b"quantity", b"Quantity"))
    reject(stale, token, "pack")
    relock(stale)
    reject(stale, token, "snapshot")
    assert diagnose(stale) != token
    source.write_bytes((app / FILES[0]).read_bytes())
    manifest = stale / "Oil.pack"
    manifest.write_bytes(manifest.read_bytes() + b"# nothing else changed\n")
    relock(stale)
    reject(stale, token, "snapshot")
    lock = stale / "Oil.lock"
    lock.write_bytes(lock.read_bytes() + b"\n")
    heal(stale, "diagnose", stage="pack", code=2)
    lock.unlink()
    reject(stale, token, "pack")
    for i, name in enumerate(("Oil.pack", "Oil.lock", "src", FILES[0])):
        moved = shutil.copytree(app, WORK / f"symlink{i}")
        path = moved / name
        outside = WORK / f"outside{i}"
        path.rename(outside)
        path.symlink_to(outside)
        reject(moved, token, "pack")
    linked = shutil.copytree(app, WORK / "hardlink")
    os.link(linked / FILES[0], WORK / "link")
    reject(linked, token, "pack")
    (linked / FILES[0]).unlink()
    os.mkfifo(linked / FILES[0])
    reject(linked, token, "pack")
    manifest.write_text("root bad\npackage bad\nsource ../escape.oil\n")
    (WORK / "escape.oil").write_bytes(b"fn main()->unit{}")
    lock.touch()
    reject(stale, token, "pack")


def failed_suites():
    body = b'fn main()->unit{let x=wrap_add("1",2);}\n'
    for label, test, reason in [
            ("false", b"fn test_bad()->bool{false}", "E081"),
            ("invalid", b"fn test_bad(n:u64)->bool{true}", "E080"),
            ("empty", b"", "E082"),
            ("loop", b"fn test_loop()->bool{while true {};true}", "timeout")]:
        app = single(label, body + test)
        result = reject(app, diagnose(app), "test", "--timeout", "1")["after"]
        assert result["stage"] == "test" and not result["ok"], result
        if reason == "timeout":
            assert result["timedOut"] and result["timeoutSeconds"] == 1 and "suite" not in result
        elif reason == "E082":
            assert result["suite"]["diagnostics"][0]["code"] == reason
        else:
            assert result["suite"]["tests"][0]["diagnostic"]["code"] == reason
    # Already compilable code never reaches a repair, especially if tests fail.
    clean = body.replace(b'"1"', b'1')
    app = single("already bad", clean + b"fn test_bad()->bool{false}")
    failure = reject(app, diagnose(app, "clean"), "before")
    assert failure["before"]["suite"]["failed"] == 1 and "after" not in failure
    app = single("clean", clean + b"fn test_good()->bool{true}")
    assert reject(app, diagnose(app, "clean"), "before", code=1)["status"] == "clean"


def drift(app, original_token, arrays, records, results):
    # Interpose in the disposable chain, never in the checkout. Scenarios
    # with changed test membership still run and pass the real candidate.
    prior = WORK / "counter baseline"
    prior.write_bytes(run(PROJECT, "test", EXAMPLE, "--locked"))
    PROJECT.rename(PROJECT.with_name("real"))
    executable(PROJECT, '#!/bin/sh\nexec python3 -IB "$(dirname "$0")/../oheal/drift.py" "$@"\n')
    token = diagnose(app)
    assert token != original_token
    reject(app, original_token, "snapshot")
    strict = diagnose(app, flags=BOTH)
    policy = dict(TEST_FLAGS=" ".join(BOTH))
    damaged = reject(arrays, diagnose(arrays, flags=BOTH), "verify", *BOTH, ATTACK="journal", **policy)
    assert damaged["after"]["suite"]["passed"] == 2 and damaged["membership"]["ok"]
    for project, passed in ((records, 2), (results, 3)):
        damaged = reject(project, diagnose(project, flags=BOTH), "verify", *BOTH, ATTACK="argument-index", **policy)
        assert damaged["after"]["suite"]["passed"] == passed and damaged["membership"]["ok"]
    # Omission and downgrade use real oproject reports, including otherwise
    # passing full suites. Other cases corrupt just one field of the report.
    for field, stage in [("before", "before"), ("after", "test")]:
        for attack in ("drop", "omit", "verified", "numeric", "extra", "cache"):
            data = reject(app, strict, stage, *BOTH[::-1], ATTACK=attack, CHANGE_REPORT=field, **policy)
            assert field in data and "membership" not in data
            assert ("after" in data) == (field == "after")
        reject(app, token, stage, ATTACK="unexpected", CHANGE_REPORT=field)
    # Introduce a bad dependency only after the final detailed check.
    # The real locked oproject test must reject it before running the suite.
    for attack, reason in [("discard", "discarded-result"), ("borrow", "cannot write to slice while borrowed")]:
        data = reject(app, strict, "test", *BOTH, ATTACK=attack, **policy)
        result = data["after"]
        assert result["locked"] and not result["ok"] and result["stage"] == "check" and "suite" not in result
        assert result["checks"] == dict(data["checks"], verified=False)
        issue, = result["check"]["diagnostics"]
        assert issue["file"] == FILES[0] and reason in (issue["code"], issue["message"])
    for attack in ("failure", "location"):
        data = reject(app, token, "before", ATTACK=attack)
        assert data["before"] and "after" not in data
    for attack in ("manifest", "source-link"):
        reject(app, token, "before", ATTACK=attack)
    for attack in ("unlocked", "malformed"):
        data = reject(app, token, "test", ATTACK=attack)
        assert ("after" not in data) == (attack == "malformed")
    for attack in ("partial", "contradictory"):
        reject(app, token, "membership", ATTACK=attack)
    for attack in ("remove", "move", "add"):
        data = reject(app, strict, "membership", *BOTH, ATTACK=attack, **policy)
        assert data["after"]["suite"]["ok"]
        check = data["membership"]
        assert bool(check["missing"]) == (attack != "remove")
        assert bool(check["added"]) == (attack != "add")
    for attack in ("weaken", "relock"):
        data = reject(app, token, "verify", ATTACK=attack)
        assert data["after"]["suite"]["ok"] and data["membership"]["ok"]
    current = shutil.copytree(app, WORK / "changing")
    reject(current, token, "patch", ATTACK="concurrent", TEST_PROJECT=str(current))
    assert b"# changed" in (current / "Oil.pack").read_bytes()
    guarded = ("--baseline", prior)
    changed = reject(app, diagnose(app, flags=guarded), "patch", *guarded,
                     ATTACK="baseline", TEST_BASELINE=str(prior))
    assert changed["baseline"]["ok"] and changed["message"] == "test baseline changed during repair"
    output = WORK / "race.patch"
    heal(app, "repair", "--snapshot", token, "-o", output, stage="publish", code=2,
         ATTACK="race", TEST_OUTPUT=str(output))
    assert output.read_bytes() == b"taken" and not list(WORK.glob(".oheal.*"))
    parent = WORK / "output"
    parent.mkdir()
    heal(app, "repair", "--snapshot", token, "-o", parent / "out", stage="patch", code=2,
         ATTACK="directory", TEST_OUTPUT=str(parent), TEST_PROJECT=str(app))
    assert parent.is_symlink() and not (parent / "out").exists()

    # Even an alias for exactly the right inode is outside the ordered
    # path list. Corrupt only the disposable proposer's emitted JSON.
    source = TOOLS / "orepair/main.oil"
    body = source.read_text()
    line = next(s for s in body.splitlines() if "match packed_write(p, n)" in s)
    source.write_text(body.replace(line, r'    write("\"../b/src/./receipt.oil\"");'))
    bad = heal(app, "diagnose", stage="diagnose", code=2)
    assert bad["message"] == "invalid repair step"
    assert bad["reason"] == "unknown_file" and bad["appliedEdits"] == 0


with tempfile.TemporaryDirectory() as directory:
    WORK = Path(directory).resolve()
    SCRATCH = WORK / "temporary files"
    SCRATCH.mkdir()
    CHAIN = WORK / "tool chain"
    TOOLS = CHAIN / "tools"
    ENV = dict(os.environ, TMPDIR=str(SCRATCH), GIT_CEILING_DIRECTORIES=str(WORK),
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    toolchain()
    DRIVER = TOOLS / "oheal/oheal"
    PROJECT = TOOLS / "oproject/oproject"
    FIX = TOOLS / "ofix/ofix"
    print(f"Testing the {TARGET} project workflow", flush=True)
    app, token = example()
    private_dependencies()
    callback_calls()
    signed_and_option_calls()
    results = result_option_calls()
    records = record_calls()
    arrays = array_calls()
    rejected_call()
    print(f"Verified {TARGET} private edits, prior tests, callbacks, signed, option, result, record and array parameters and refusals", flush=True)
    policies()
    policy_failures()
    missing_enforcement(app)
    print(f"Verified {TARGET} result and borrow checks, policy snapshots and warm baselines", flush=True)
    narrow()
    paths_and_freshness(app, token)
    failed_suites()
    drift(app, token, arrays, records, results)
    print(f"Verified {TARGET} diagnosis, replay, lock, provenance, test membership and failures", flush=True)
