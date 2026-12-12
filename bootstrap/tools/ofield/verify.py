"""Apply byte edits to disposable copies and independently check the result."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

TOOL, SEED, *RUNNER = sys.argv[1:]
TYPES = (b"record Item(count:u64[1..=12], enabled:bool, serial:u64);\r\n"
         b"record Other(count:u64);\r\nenum Event { Item(u64) }")
BODY = '''fn make()->Item { Item(serial:0, enabled:true, count:3,) }
fn revise(p:Item)->Item {
    let other = Other(count:3);
    let message = "é Item(count:3, ..p)";
    let spare = Item(3,false,other.count);
    Item(enabled:p.enabled, count : // count:3
         3, ..if p.enabled { p } else { spare },)
}
fn nested()->Item { Item(enabled:false,..Item(count:3,..make())) }
fn main()->unit needs {stdout} {
    let event = Event.Item(3);
    let p = revise(make());
    print(p.count);
    print(if p.enabled { "on" } else { "off" });
    print(p.serial);
    print(nested().count)
}'''.replace("\n", "\r\n").encode()


def run(*args, status=0):
    proc = subprocess.run([*RUNNER, *args], capture_output=True, input=b"", timeout=20)
    assert proc.returncode == status and not proc.stderr, proc
    return proc.stdout


def fingerprint(paths):
    contents = b"".join(os.fsencode(p) + b"\0" + p.read_bytes() + b"\0" for p in paths)
    return hashlib.sha256(contents).hexdigest()


def snapshot(paths):
    digest = fingerprint(paths)
    assert run(TOOL, "snapshot", *paths) == digest.encode() + b"\n"
    return digest


def rejected(reason, *args):
    response = json.loads(run(TOOL, *args, status=2))
    assert response == {"schema": "oil.field.v1", "status": "rejected",
                        "reason": reason, "edits": []}, (args, response)


def check(paths):
    report = json.loads(run(SEED, "check", "--json", *paths))
    assert report["ok"] and not report["diagnostics"], report


def applied(paths, owner, field, old, new, expected, output, file_index=-1):
    digest = snapshot(paths)
    check(paths)
    raw = run(TOOL, "propose", digest, owner, "Item", field, old, new, *paths)
    assert fingerprint(paths) == digest
    result = json.loads(raw)
    edit, = result.pop("edits")
    assert result == {"schema": "oil.field.v1", "status": "proposed", "snapshot": digest,
                      "function": owner, "record": "Item", "field": field}, result
    target = paths[file_index]
    source = target.read_bytes()
    assert edit["file"] == str(target)
    assert edit["sha256"] == hashlib.sha256(source).hexdigest()
    a, b = edit["byte"], edit["endByte"]
    assert 0 <= a < b <= len(source)
    assert source[a:b] == edit["expected"].encode() == old.encode()
    assert edit["replacement"] == new
    candidate = source[:a] + edit["replacement"].encode() + source[b:]
    assert candidate == expected and candidate != source
    with tempfile.TemporaryDirectory() as tmp:
        copies = [Path(tmp) / p.name for p in paths]
        for original, copy in zip(paths, copies):
            copy.write_bytes(candidate if original == target else original.read_bytes())
        check(copies)
        image = Path(tmp) / "image"
        run(SEED, "build", *copies, "-o", image)
        assert run(image) == output


def fixtures(root):
    types, empty, app = root / "types.oil", root / "empty.oil", root / 'line "λ" \\ app.oil'
    types.write_bytes(TYPES)
    empty.write_bytes(b"")
    app.write_bytes(BODY)
    paths = [types, empty, app]
    applied(paths, "revise", "count", "3", "12", BODY.replace(b"3, ..if", b"12, ..if"),
            b"12\non\n0\n3\n")
    applied(paths, "nested", "count", "3", "1", BODY.replace(b"3,..make", b"1,..make"),
            b"3\non\n0\n1\n")
    applied(paths, "make", "enabled", "true", "false", BODY.replace(b"enabled:true", b"enabled:false"),
            b"3\noff\n3\n3\n")
    maximum = "18446744073709551615"
    applied(paths, "make", "serial", "0", maximum, BODY.replace(b"serial:0", b"serial:" + maximum.encode()),
            b"3\non\n18446744073709551615\n3\n")
    digest = snapshot(paths)
    args = ("propose", digest, "revise", "Item", "count", "3", "7")
    rejected("stale_snapshot", *args, *reversed(paths))
    for path, data in [(types, TYPES.replace(b"12", b"11")), (empty, b"//"), (app, BODY[:-1])]:
        prior = path.read_bytes()
        path.write_bytes(data)
        rejected("stale_snapshot", *args, *paths)
        assert path.read_bytes() == data
        path.write_bytes(prior)
    for new, reason in [("3", "no_change"), ("0", "out_of_range"), ("13", "out_of_range"),
                        ("-3", "invalid_u64"), ("03", "invalid_u64"), ("", "invalid_u64"),
                        ("1, ..p)", "invalid_u64"), ("true", "invalid_u64"),
                        ("18446744073709551616", "invalid_u64")]:
        rejected(reason, *args[:-1], new, *paths)
    rejected("old_mismatch", *args[:-2], "2", "7", *paths)
    rejected("invalid_bool", "propose", digest, "make", "Item", "enabled", "true", "1", *paths)
    for name, record, field, reason in [
        ("absent", "Item", "count", "function_not_found"),
        ("revise", "Event", "count", "record_not_found"),
        ("revise", "Item", "missing", "field_not_found"),
        ("main", "Item", "count", "label_not_found"),
        ("revise", "Item", "enabled", "not_literal"),
    ]:
        rejected(reason, "propose", digest, name, record, field, "3", "4", *paths)
    assert fingerprint(paths) == digest


def private_owners(root):
    left, empty, right, app = paths = [root / name for name in ("left", "empty", "right", "app")]
    one = (b"record Item(count:u8[1..=12],enabled:bool);\r\n"
           b"private fn make()->Item{Item(count:3,enabled:true)}fn left()->Item{make()}")
    two = b"private fn make()->Item{Item(count:4,..left())}fn right()->Item{make()}"
    left.write_bytes(one)
    empty.write_bytes(b"")
    right.write_bytes(two)
    app.write_bytes(b"fn main()->unit needs{stdout}{print(left().count);print(right().count)}")
    applied(paths, "0:make", "count", "3", "12", one.replace(b"count:3", b"count:12"), b"12\n4\n", 0)
    applied(paths, "2:make", "count", "4", "10", two.replace(b"count:4", b"count:10"), b"3\n10\n", 2)
    base = snapshot(paths)
    # Neither an old literal nor the only explicit label can choose a file.
    rejected("ambiguous_declaration", "propose", base, "make", "Item", "count", "3", "5", *paths)
    rejected("ambiguous_declaration", "propose", base, "make", "Item", "enabled", "true", "false", *paths)
    rejected("label_not_found", "propose", base, "2:make", "Item", "enabled", "true", "false", *paths)
    rejected("old_mismatch", "propose", base, "2:make", "Item", "count", "3", "5", *paths)
    rejected("function_not_found", "propose", base, "1:make", "Item", "count", "3", "5", *paths)
    rejected("record_not_found", "propose", base, "0:make", "0:Item", "count", "3", "5", *paths)
    for bad in (":make", "0:", "00:make", "+0:make", "-1:make", "x:make", "0:1:make",
                "4:make", "2048:make", "18446744073709551616:make"):
        rejected("usage", "propose", base, bad, "Item", "count", "3", "5", *paths)
    assert fingerprint(paths) == base

    left.write_bytes(one.replace(b"make", b"create"))
    applied(paths, "make", "count", "4", "5", two.replace(b"count:4", b"count:5"), b"3\n5\n", 2)
    # Shared functions can span inputs. An explicit file selection must
    # never return an edit in a different file, even for a unique owner.
    left.write_bytes(b"record Item(count:u8);fn make()->Item{")
    tail = b"Item(count:3)}fn main()->unit needs{stdout}{print(make().count)}"
    right.write_bytes(tail)
    applied([left, right], "make", "count", "3", "7", tail.replace(b"count:3", b"count:7"), b"7\n")
    rejected("split_function", "propose", snapshot([left, right]), "0:make", "Item", "count", "3", "7",
             left, right)

    left.write_bytes(b"record Item(count:u8);")
    right.write_bytes(b"private fn make()->Item{Item(count:3)}")
    link = root / "hardlink"
    os.link(right, link)
    symlink = root / "symlink"
    symlink.symlink_to(right)
    for alias in (right, link, symlink):
        files = [left, right, alias]
        rejected("duplicate_file", "snapshot", *files)
        rejected("duplicate_file", "propose", fingerprint(files), "1:make", "Item", "count", "3", "7", *files)
    print(f"Verified private owners, file qualifiers and alias refusals with {SEED}")


def unsigned_fields(src):
    for bits in (8, 16, 32):
        maximum = (1 << bits) - 1
        interval = f"02..={maximum - 1}"
        code = (f"record Item(prefix:u8[0..=1],count:u{bits},step:u{bits}[{interval}]);"
                "fn make()->Item{Item(prefix:0,count:0,step:3)}"
                "fn revise(p:Item)->Item{Item(step:4,..p)}"
                "fn main()->unit needs{stdout}{let p=revise(make());print(p.count);print(p.step)}")
        src.write_text(code)
        applied([src], "make", "count", "0", str(maximum),
                code.replace("count:0", f"count:{maximum}").encode(), f"{maximum}\n4\n".encode())
        for endpoint in (2, maximum - 1):
            applied([src], "revise", "step", "4", str(endpoint),
                    code.replace("step:4", f"step:{endpoint}").encode(), f"0\n{endpoint}\n".encode())

        # Refuse invalid replacements and invalid old values alike.
        for owner, field, good, bad in [("make", "count", 0, maximum + 1),
                                        ("revise", "step", 4, maximum),
                                        ("revise", "step", 4, 1)]:
            src.write_text(code)
            rejected("out_of_range", "propose", snapshot([src]), owner, "Item", field,
                     str(good), str(bad), src)
            src.write_text(code.replace(f"{field}:{good}", f"{field}:{bad}"))
            rejected("out_of_range", "propose", snapshot([src]), owner, "Item", field,
                     str(bad), str(good), src)
            run(SEED, "check", "--json", src, status=2)

        # The indexer recognizes range tokens even in incomplete declarations.
        # Verify the endpoints and the contiguous '..=' operator independently.
        for invalid in (f"2..={maximum + 1}", "5..=4", "2. .=9", "2..=18446744073709551616"):
            src.write_text(code.replace(interval, invalid))
            rejected("invalid_range", "propose", snapshot([src]), "revise", "Item", "step", "4", "5", src)
            run(SEED, "check", "--json", src, status=2)


def expression_bounds(root):
    constants, app = root / "limits.oil", root / "bounds.oil"
    constants.write_text("const L:u64=2; const H:u64=L*2;")
    paths = [constants, app]
    # Each interval is actually [2, 4]. Reading H as an ASCII digit or
    # taking just the 12 from 12-8 would incorrectly allow 8.
    for interval in ("u8[2..=H]", "u16[L..=4]", "u32[1+1..=4]", "u64[2..=12-8]",
                     "u8[2..=(4)]", "u16[(L|0)..=(H*2)/2]"):
        code = (f"record Item(count:{interval},step:u8[1..=4]);"
                "fn make()->Item{Item(count:3,step:1)}"
                "fn revise(p:Item)->Item{Item(count:3,..p)}"
                "fn main()->unit needs{stdout}{print(revise(make()).step)}")
        app.write_text(code)
        digest = snapshot(paths)
        # A following field with literal endpoints remains editable.
        applied(paths, "make", "step", "1", "4", code.replace("step:1", "step:4").encode(), b"4\n")
        for owner in ("make", "revise"):
            for new in ("2", "8"):
                rejected("unsupported_bound", "propose", digest, owner, "Item", "count", "3", new, *paths)
        assert fingerprint(paths) == digest
        app.write_text(code.replace("count:3", "count:8"))
        issue, = json.loads(run(SEED, "check", "--json", *paths, status=2))["diagnostics"]
        assert issue["message"] == "field outside declared range", issue
        rejected("unsupported_bound", "propose", snapshot(paths), "make", "Item", "count", "8", "3", *paths)


def guards(src):
    def attempt(source, reason):
        src.write_bytes(source)
        rejected(reason, "propose", snapshot([src]), "f", "Item", "count", "3", "4", src)
        assert src.read_bytes() == source

    start = TYPES + b"\nfn f(p:Item)->Item{"
    for expression in [b"p.count", b"(3)", b"3+0", b"wrap_add(3,0)", b"if true{3}else{2}"]:
        attempt(start + b"Item(count:" + expression + b",..p)}", "not_literal")
    for args, reason in [
        (b"3,false,0", "label_not_found"), (b"..p", "label_not_found"),
        (b"count:3,..Item(count:p.count,..p)", "ambiguous_label"),
        (b"count:3,count:4,..p", "ambiguous_label"), (b"count:3", "invalid_constructor"),
        (b"count:3,..", "invalid_constructor"), (b"..p,count:3", "invalid_constructor"),
        (b"count:3,false,0", "invalid_constructor"), (b"count:3,..p,..p", "invalid_constructor"),
        (b"count:3,bad:0,..p", "invalid_constructor"),
    ]:
        attempt(start + b"Item(" + args + b")}", reason)
    good = start + b"Item(count:3,..p)}"
    attempt(good + b"model f{}", "ambiguous_declaration")
    rejected("ambiguous_declaration", "propose", snapshot([src]), "0:f", "Item", "count", "3", "4", src)
    for suffix, code in [(b"fn f()->unit{}", "duplicate_declaration"), (b"fn g(){", "expected_arrow")]:
        src.write_bytes(good + suffix)
        doc = json.loads(run(TOOL, "propose", snapshot([src]), "f", "Item", "count", "3", "4",
                             src, status=2))
        assert doc["schema"] == "oil.index.v1" and doc["error"]["code"] == code and "edits" not in doc
    src.write_bytes(b"//\0")
    rejected("nul_in_source", "snapshot", src)
    # The snapshot fits, but changing the literal to two digits would put
    # the candidate beyond the indexer's source limit.
    src.write_bytes((good + b"//").ljust(2097152))
    rejected("source_limit", "propose", snapshot([src]), "f", "Item", "count", "3", "12", src)
    src.write_bytes(b" " * 2097153)
    rejected("source_limit", "snapshot", src)
    rejected("read_source", "snapshot", src.parent / "absent.oil")
    rejected("invalid_path", "snapshot", b"\xff")
    rejected("usage", "propose")
    rejected("usage", "snapshot")
    rejected("usage")
    help_text = run(TOOL, "--help")
    assert b"propose SNAPSHOT FUNCTION RECORD FIELD OLD NEW FILE..." in help_text
    assert b"FILE_INDEX:FUNCTION" in help_text


with tempfile.TemporaryDirectory() as folder:
    fixtures(Path(folder))
    private_owners(Path(folder))
    unsigned_fields(Path(folder) / "widths.oil")
    expression_bounds(Path(folder))
    guards(Path(folder) / "guards.oil")
    print(f"Verified field proposals, refusals and independently compiled edits with {SEED}")
