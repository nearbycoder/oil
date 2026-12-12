"""Independent byte-level oracle, compiler checks and controlled test programs."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

folder, host, other, emulator = sys.argv[1:]
work = Path(folder).resolve()
driver = Path("tools/obatch/obatch").resolve()
seed = Path("seeds", "oil-" + host).resolve()
ofield = work / "ofield"


def run(*cmd, status=0, **kwargs):
    proc = subprocess.run(cmd, input=b"", capture_output=True, timeout=30, **kwargs)
    assert proc.returncode == status and not proc.stderr, proc
    return proc.stdout


def digest(paths, sources):
    framed = b"".join(os.fsencode(p) + b"\0" + s + b"\0" for p, s in zip(paths, sources))
    return hashlib.sha256(framed).hexdigest()


def snapshot(paths):
    value = digest(paths, [p.read_bytes() for p in paths])
    for tool in (driver, ofield):
        assert run(tool, "snapshot", *paths) == value.encode() + b"\n"
    return value


def proposal(base, paths, requests):
    return ("propose", base, *(arg for req in requests for arg in ("--set", *req)), "--", *paths)


def refused(reason, *args):
    raw = run(driver, *args, status=2)
    assert raw.count(b"\n") == 1
    result = json.loads(raw)
    detail = result.pop("detail", None)
    assert result == {"schema": "oil.batch.v1", "status": "rejected",
                      "reason": reason, "edits": []}, (args, result)
    return detail


def check(compiler, paths):
    report = json.loads(run(*compiler, "check", "--json", "--all", *paths))
    assert report["ok"] and not report["diagnostics"], report
    return report


def other_worker(paths, requests, base, before, after, status=0):
    args = [word for req in requests for word in req]
    before.mkdir()
    after.mkdir()
    return run(emulator, work / "other", str(before) + "/", str(after) + "/", base,
               str(len(requests)), *args, *paths, status=status)


def plan_refused(reason, paths, base, requests):
    refused(reason, *proposal(base, paths, requests))
    if emulator:
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            before, after = Path(tmp) / "before", Path(tmp) / "after"
            raw = other_worker(paths, requests, base, before, after, status=2)
            assert json.loads(raw) == {"schema": "oil.field.v1", "status": "rejected",
                                       "reason": reason, "edits": []}
            assert not any(after.iterdir())


def cross_check(paths, requests, base, target, doc, output):
    # Independently inspect both private bundles produced by the other CPU.
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        a, b = (Path(tmp) / side for side in ("before", "after"))
        raw = other_worker(paths, requests, base, a, b)
        assert json.loads(b"{" + raw + b"}") == {
            k: doc[k] for k in ("snapshot", "candidateSnapshot", "edits")}
        compiler = [emulator, "seeds/oil-" + other]
        for directory, contents in ((a, [p.read_bytes() for p in paths]), (b, target)):
            copies = sorted(directory.iterdir())
            assert [p.read_bytes() for p in copies] == contents
            check(compiler, copies)
        if output is not None:
            image = Path(tmp) / "image"
            run(*compiler, "build", *sorted(b.iterdir()), "-o", image)
            assert run(emulator, image) == output


def verified(paths, requests, types, target, output=None):
    original = [p.read_bytes() for p in paths]
    stamps = [p.stat().st_mtime_ns for p in paths]
    base = snapshot(paths)
    raw = run(driver, *proposal(base, paths, requests))
    assert raw.count(b"\n") == 1
    doc = json.loads(raw)
    assert doc["schema"] == "oil.batch.v1" and doc["status"] == "verified"
    assert doc["snapshot"] == base and doc["candidateSnapshot"] == digest(paths, target)
    assert [p.read_bytes() for p in paths] == original
    assert [p.stat().st_mtime_ns for p in paths] == stamps
    assert len(doc["edits"]) == len(requests)
    # Every span must agree with a standalone ofield proposal against
    # exactly the same base, regardless of other requests or their order.
    pending = dict(zip(requests, types))
    last = (-1, 0)
    actual = original.copy()
    for edit in doc["edits"]:
        i, a, b = edit["fileIndex"], edit["byte"], edit["endByte"]
        assert 0 <= i < len(paths) and (i, a) >= last
        last = i, b
        assert edit["file"] == str(paths[i])
        assert edit["sha256"] == hashlib.sha256(original[i]).hexdigest()
        req = tuple(edit[k] for k in ("function", "record", "field", "expected", "replacement"))
        assert edit["type"] == pending.pop(req)
        ref = json.loads(run(ofield, "propose", base, *req, *paths))
        assert ref["snapshot"] == base
        single, = ref["edits"]
        assert single == {key: edit[key] for key in single}
        assert 0 <= a < b <= len(original[i]) and original[i][a:b] == req[3].encode()
        start = a + len(actual[i]) - len(original[i])
        assert edit["candidateByte"] == start
        assert edit["candidateEndByte"] == start + len(req[4])
        assert target[i][start:edit["candidateEndByte"]] == req[4].encode()
        actual[i] = actual[i][:start] + req[4].encode() + actual[i][start + b - a:]
    assert not pending and actual == target
    assert check([seed], paths) == doc["before"]
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        copies = [Path(tmp) / str(i) for i in range(len(paths))]
        for p, src in zip(copies, actual):
            p.write_bytes(src)
        assert check([seed], copies) == doc["after"]
        if output is not None:
            # Only run a known test fixture, outside the driver.
            image = Path(tmp) / "image"
            run(seed, "build", *copies, "-o", image)
            assert run(image) == output
    if emulator:
        cross_check(paths, requests, base, target, doc, output)
    return raw


def multiple():
    paths = [work / name for name in ("types", "empty", 'make "λ"\\.oil', "revise\n.oil", "app")]
    types = b"record Frame(code:u8[02 ..= 10],enabled:bool,port:u16,size:u32,id:u64);"
    make = '''fn make()->Frame {
  let note = "é use fake; Frame(code:3, enabled:true)";
  Frame(id:0,enabled:true,port:1,size:9,code: // code:3
      3,)
}'''.replace("\n", "\r\n").encode()
    revise = b"""fn revise(old:Frame)->Frame {
  Frame(port:300, ..Frame(code:4, ..if old.enabled { old } else { old }))
}"""
    app = b"""fn show(f:Frame)->unit needs{stdout}{
  print(f.code);print(if f.enabled{"on"}else{"off"});print(f.port);print(f.size);print(f.id)
}
fn main()->unit needs{stdout}{
  let original=make();let updated=revise(original);show(original);show(updated)
}"""
    for p, src in zip(paths, (types, b"", make, revise, app)):
        p.write_bytes(src)
    requests = [("revise", "Frame", "code", "4", "10"), ("make", "Frame", "size", "9", "4294967295"),
                ("make", "Frame", "code", "3", "2"), ("revise", "Frame", "port", "300", "0"),
                ("make", "Frame", "enabled", "true", "false"), ("make", "Frame", "port", "1", "65535"),
                ("make", "Frame", "id", "0", "18446744073709551615")]
    new_make = (make.replace(b"id:0,enabled:true,port:1,size:9",
                             b"id:18446744073709551615,enabled:false,port:65535,size:4294967295")
                .replace(b"      3,", b"      2,"))
    new_revise = revise.replace(b"port:300", b"port:0").replace(b"code:4", b"code:10")
    raw = verified(paths, requests, ["u8[02..=10]", "u32", "u8[02..=10]", "u16", "bool", "u16", "u64"],
                   [types, b"", new_make, new_revise, app],
                   b"2\noff\n65535\n4294967295\n18446744073709551615\n10\noff\n0\n4294967295\n18446744073709551615\n")
    base = snapshot(paths)
    assert run(driver, *proposal(base, paths, reversed(requests))) == raw
    refused("stale_snapshot", *proposal(base, paths[::-1], requests))
    refused("stale_snapshot", *proposal(base, paths[1:], requests))
    for p, changed in [(paths[0], types.replace(b"10", b"11")), (paths[1], b"//"),
                       (paths[-1], app.replace(b"off", b"OFF"))]:
        old = p.read_bytes()
        p.write_bytes(changed)
        refused("stale_snapshot", *proposal(base, paths, requests))
        assert p.read_bytes() == changed
        p.write_bytes(old)

    for reason, req in [
        ("duplicate_edit", requests[0]), ("duplicate_edit", ("revise", "Frame", "code", "4", "5")),
        ("old_mismatch", ("revise", "Frame", "code", "10", "9")),
        ("invalid_bool", ("make", "Frame", "enabled", "true", "1")),
        ("out_of_range", ("make", "Frame", "code", "3", "1")),
        ("out_of_range", ("make", "Frame", "port", "1", "65536")),
        ("out_of_range", ("make", "Frame", "size", "9", "4294967296")),
        ("invalid_u64", ("make", "Frame", "id", "0", "18446744073709551616")),
        ("invalid_u64", ("make", "Frame", "id", "0", "1,..old)")),
        ("no_change", ("make", "Frame", "code", "3", "3")),
        ("label_not_found", ("revise", "Frame", "enabled", "true", "false")),
    ]:
        refused(reason, *proposal(base, paths, [requests[0], req]))
    assert snapshot(paths) == base
    print("Verified seven edits in five files, immutable inheritance, stale snapshots and atomic refusals")


def private_owners():
    paths = [work / name for name in ("row", "left", "gap", "right", "entry")]
    row = b"record Row(step:u8[1..=12],ready:bool);"
    left = b"private fn make()->Row{Row(step:3,ready:true)}fn left()->Row{make()}"
    right = (b"private fn base()->Row{Row(step:1,ready:false)}\r\n"
             b"private fn make()->Row{Row(step:3,..base())}fn right()->Row{make()}")
    app = (b"fn main()->unit needs{stdout}{print(left().step);print(right().step);"
           b'print(if right().ready{"yes"}else{"no"})}')
    for p, src in zip(paths, (row, left, b"", right, app)):
        p.write_bytes(src)
    # Both private functions have the same literal. Shortening false to
    # true in a unique private helper also shifts the later span in right.
    first = ("1:make", "Row", "step", "3", "12")
    second = ("3:make", "Row", "step", "3", "4")
    safe = ("base", "Row", "ready", "false", "true")
    requests = [second, safe, first]
    types = ["u8[1..=12]", "bool", "u8[1..=12]"]
    new_left = left.replace(b"step:3", b"step:12")
    new_right = right.replace(b"false", b"true").replace(b"step:3", b"step:4")
    raw = verified(paths, requests, types, [row, new_left, b"", new_right, app], b"12\n4\nyes\n")
    base = snapshot(paths)
    assert run(driver, *proposal(base, paths, reversed(requests))) == raw
    for reason, bad in [
        ("ambiguous_declaration", ("make", *first[1:])),
        ("ambiguous_declaration", ("make", "Row", "ready", "true", "false")),
        ("function_not_found", ("2:make", *first[1:])),
        ("label_not_found", ("3:make", "Row", "ready", "true", "false")),
        ("old_mismatch", ("3:make", "Row", "step", "1", "4")),
        ("usage", ("01:make", *first[1:])),
        ("usage", ("5:make", *first[1:])),
        ("usage", ("1:3:make", *first[1:])),
        ("duplicate_edit", ("3:base", *safe[1:])),
    ]:
        plan_refused(reason, paths, base, [safe, bad])
    assert snapshot(paths) == base
    # Reordering requires a fresh snapshot and reassigns the indices.
    paths[1], paths[3] = paths[3], paths[1]
    plan_refused("stale_snapshot", paths, base, requests)
    verified(paths, requests, types,
             [row, new_right.replace(b"step:4", b"step:12"), b"", left.replace(b"step:3", b"step:4"), app],
             b"4\n12\nyes\n")
    # Equal digests and spans in distinct files are independent edits.
    twin = b"private fn make()->Row{Row(step:3,ready:true)}"
    paths[1].write_bytes(twin)
    paths[3].write_bytes(twin)
    empty_main = b"fn main()->unit{}"
    paths[4].write_bytes(empty_main)
    verified(paths, [second, first], ["u8[1..=12]"] * 2,
             [row, twin.replace(b"step:3", b"step:12"), b"", twin.replace(b"step:3", b"step:4"), empty_main])
    paths[3].write_bytes(twin.replace(b"ready:true", b"..Row(step:1,ready:true)"))
    plan_refused("ambiguous_label", paths, snapshot(paths), [first, second])
    print("Verified file-qualified private edits, reordering and atomic selector refusals")


def repository_examples():
    p = Path("tests/narrow/widths.oil")
    target = p.read_bytes().replace(b"length: 4294967295", b"length: 0").replace(b"count: 65535", b"count: 20")
    verified([p], [("main", "Packet", "count", "65535", "20"), ("main", "Packet", "length", "4294967295", "0")],
             ["u16", "u32"], [target])
    refused("ambiguous_label", *proposal(snapshot([p]), [p], [("main", "Packet", "kind", "255", "0")]))
    p = Path("tests/updates/pass/preserve.oil")
    verified([p], [("revise", "Sample", "elapsed", "8", "4")], ["u64[1..=8]"],
             [p.read_bytes().replace(b"elapsed: 8,", b"elapsed: 4,")])
    print("Verified checked-in narrow and immutable update programs")


def unsupported_bounds():
    types, app = work / "bounds.oil", work / "make.oil"
    paths = [types, app]
    source = b"fn make()->Row{Row(step:3,ready:false)} fn main()->unit{}"
    app.write_bytes(source)
    safe = ("make", "Row", "ready", "false", "true")
    # All these intervals are [2, 4]. Even an in-range change to step
    # must refuse the entire batch, including the valid first edit.
    for interval in ("LO..=4", "2..=HI", "(2)..=4", "2..=(4)", "2..=12-8"):
        types.write_text(f"const LO:u64=2;const HI:u64=4;record Row(step:u8[{interval}],ready:bool);")
        verified(paths, [safe], ["bool"], [types.read_bytes(), source.replace(b"false", b"true")])
        base = snapshot(paths)
        for new in ("4", "8"):
            request = ("make", "Row", "step", "3", new)
            plan_refused("unsupported_bound", paths, base, [safe, request])
            single = json.loads(run(ofield, "propose", base, *request, *paths, status=2))
            assert single == {"schema": "oil.field.v1", "status": "rejected",
                              "reason": "unsupported_bound", "edits": []}
        assert snapshot(paths) == base
    print("Verified atomic refusals for named, grouped and computed range endpoints")


def guards():
    assert b"FILE_INDEX:FUNCTION" in run(driver, "--help")
    p, q = work / "source", work / "tail"
    good = b"record R(a:u8,b:bool);fn make()->R{R(a:3,b:true)}"
    p.write_bytes(good)
    req = ("make", "R", "a", "3", "12")
    q.write_bytes(b"fn main()->unit{} fn wrong()->u8{256} fn also_wrong()->u16{65536}")
    detail = refused("base_check", *proposal(snapshot([p, q]), [p, q], [req]))
    assert [d["file"] for d in detail["diagnostics"]] == ["0001", "0001"]
    assert all(d["code"] == "range" for d in detail["diagnostics"])
    q.write_bytes(b"fn main()->unit{")
    assert refused("index", *proposal(snapshot([p, q]), [p, q], [req]))["error"]["code"] == "unclosed_body"
    for prefix in (b"use sibling;", b"// prefix\nuse sibling;"):
        q.write_bytes(prefix + b"fn main()->unit{}")
        for files in ([p, q], [q, p]):
            refused("imports", *proposal(snapshot(files), files, [req]))
    q.write_bytes(b"fn main()->unit{}")
    for bad, why in [(b"(3)", "not_literal"), (b"3+0", "not_literal"), (b"256", "old_mismatch")]:
        p.write_bytes(good.replace(b"a:3", b"a:" + bad))
        refused(why, *proposal(snapshot([p, q]), [p, q], [req]))
    p.write_bytes(good)
    for alias in (p, str(p.parent) + "/./" + p.name, work / "alias"):
        if alias == work / "alias":
            os.link(p, alias)
        refused("duplicate_file", "snapshot", p, alias)
    fifo = work / "fifo"
    os.mkfifo(fifo)
    refused("not_regular", "snapshot", fifo)
    refused("read_source", "snapshot", work / "absent")
    refused("invalid_path", "snapshot", b"\xff")
    refused("usage")
    refused("usage", "snapshot")
    refused("usage", "propose", "bad", "--", p)
    refused("usage", "propose", "bad", "--set", *req, p)
    refused("edit_limit", *proposal("bad", [p], [req] * 129))
    p.write_bytes(b"//\0")
    refused("nul_in_source", "snapshot", p)
    p.write_bytes((good + b"fn main()->unit{}//").ljust(2097151))
    # Each change alone fits. The complete candidate exceeds 2 MiB.
    refused("source_limit", *proposal(snapshot([p]), [p], [req, ("make", "R", "b", "true", "false")]))
    p.write_bytes(b" " * 2097153)
    refused("source_limit", "snapshot", p)
    print("Verified compiler diagnostics, import refusal, aliases, malformed inputs and cumulative limits")


def never_run():
    # A filename that looks like a checker switch must stay a source path.
    canary = work / "should-not-exist"
    path = json.dumps(str(canary), ensure_ascii=False).encode()
    src = (b"record R(a:u8);fn main()->unit needs{fs,native}{let v=R(a:5);"
           b"let result=file_write_new(" + path + b",0,0);}")
    (work / "--detail").write_bytes(src)
    base = digest(["--detail"], [src])
    result = json.loads(run(driver, *proposal(base, ["--detail"], [("main", "R", "a", "5", "7")]), cwd=work))
    assert result["status"] == "verified" and result["edits"][0]["file"] == "--detail"
    assert not canary.exists()
    print("Verified check-only handling of a program with filesystem effects")


def late_failures():
    # Stop at the first driver command after the base report exists. This
    # avoids timing a race, adding hooks to the driver or faking a compiler.
    hook = r'''
unset tmp
set -T
after_base() {
    if [[ $BASH_SUBSHELL == 0 && -n ${tmp:-} && -s $tmp/base.json ]]; then
        trap - DEBUG
        if [[ $FAULT == candidate_check ]]; then
            printf '%s' 'fn bad()->u8{256}' >> "$tmp/candidate/0000"
        else
            printf '%s' '//changed' >> "$APP"
        fi
    fi
}
trap after_base DEBUG
source "$0" "$@"
'''
    app = work / "late"
    original = b"record T(x:u8);fn main()->unit{let v=T(x:3);}"
    for reason in ("candidate_check", "stale_snapshot"):
        app.write_bytes(original)
        args = proposal(snapshot([app]), [app], [("main", "T", "x", "3", "255")])
        result = json.loads(run("bash", "-c", hook, driver, *args, status=2,
                                env=dict(os.environ, APP=str(app), FAULT=reason)))
        assert result["status"] == "rejected" and result["reason"] == reason and result["edits"] == []
        if reason == "candidate_check":
            assert result["detail"]["diagnostics"][0]["code"] == "range"
        assert app.read_bytes() == original + (b"//changed" if reason == "stale_snapshot" else b"")
    print("Verified a failed candidate check and source drift during verification")


def capacity():
    paths = [str(i) for i in range(2048)]
    data = [b"record T(x:u8);private fn f0()->T{T(x:3)}"] + [b""] * 2046
    functions = "private fn f0()->T{T(x:3)}" + "".join(f"fn f{i}()->T{{T(x:3)}}" for i in range(1, 128))
    data.append(functions.encode() + b"fn main()->unit{}")
    owners = ["2047:f0"] + [f"f{i}" for i in range(1, 128)]
    requests = [(owner, "T", "x", "3", "255") for owner in reversed(owners)]
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        for name, src in zip(paths, data):
            (Path(tmp) / name).write_bytes(src)
        args = proposal(digest(paths, data), paths, requests)
        doc = json.loads(run(driver, *args, cwd=tmp))
        assert doc["status"] == "verified" and len(doc["edits"]) == 128
        for i, edit in enumerate(doc["edits"]):
            assert edit["fileIndex"] == 2047 and edit["function"] == owners[i]
            assert edit["candidateByte"] == edit["byte"] + i * 2
        data[-1] = data[-1].replace(b"x:3", b"x:255")
        assert doc["candidateSnapshot"] == digest(paths, data)
    refused("file_limit", "snapshot", *paths, "extra")
    print("Verified 128 edits in reverse order across 2,048 inputs")


multiple()
private_owners()
repository_examples()
unsupported_bounds()
guards()
never_run()
late_failures()
capacity()
print(f"Passed obatch on {host}" + (f" and {other}" if emulator else ""))
