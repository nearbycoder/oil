"""Replay public JSON patches and exercise the private protocol with real seed reports."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


GUARD, REPAIR, SEED, *RUNNER = [Path(p).resolve() for p in sys.argv[1:]]
DRIVER = Path(__file__).resolve().with_name("ofix")
STRICT = ("--must-use", "--strict-borrows")
LIB = b'fn limit(n:u64,flag:bool)->u64{if flag {n} else {0}}\n'
WIDTHS = b'fn total(a:u8,b:u16,c:u32)->u64{a+b+c}\n'
MAXIMA = b'total("255","65535","4294967295")'
RULES = {f"unquote.u{width}": 1 << width for width in (8, 16, 32, 64)}
MAIN = 'fn main()->unit needs {native,fs,stdout}{let tag="😀é"; print('.encode()


def run(*args, data=b"", status=0):
    cmd = [*RUNNER, *args] if args[0] != DRIVER else args
    proc = subprocess.run(cmd, input=data, capture_output=True, timeout=20,
                          env=dict(os.environ, TMPDIR="../scratch"))
    assert proc.returncode == status and not proc.stderr, (proc, data[:500])
    return proc.stdout


def snapshot(bundle):
    return sha256(b"".join(os.fsencode(p) + b"\0" + s + b"\0" for p, s in bundle.items())).hexdigest()


def tree():
    result = {}
    for p in Path(".").rglob("*"):
        info = p.lstat()
        data = os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
        result[p] = info.st_ino, info.st_mode, info.st_mtime_ns, data
    return result


def driver(status, *args, data=b"", reason=None):
    before = tree()
    rc = {"clean": 0, "repaired": 0, "budget": 1, "unsupported": 1, "rejected": 2}[status]
    raw = run(DRIVER, *args, data=data, status=rc)
    assert tree() == before and not list(SCRATCH.iterdir()), args
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1 and b"ofix." not in raw, raw
    reply = json.loads(raw)
    assert reply["schema"] == "oil.fix.v1" and reply["status"] == status, reply
    assert reply["ok"] is (rc == 0), reply
    if reason:
        assert reply["reason"] == reason, reply
    if rc == 2:
        assert reply["stage"] and reply["patch"] == reply["dirtySources"] == [], reply
        assert "candidateSnapshot" not in reply
    return reply


def replay(reply, paths):
    """Apply original ranges in advertised order. Recheck all copies, even partial fixes."""
    before = {str(p): Path(p).read_bytes() for p in paths}
    assert reply["snapshot"] == snapshot(before)
    after = before.copy()
    patch = reply["patch"]
    assert reply["checks"] == len(patch) + 1 <= reply["maxEdits"] + 1
    assert sorted(e["step"] for e in patch) == list(range(1, len(patch) + 1))
    assert patch == sorted(patch, key=lambda e: (list(before).index(e["file"]), -e["byte"]))
    for e in patch:
        path, lo, hi = e["file"], e["byte"], e["endByte"]
        old, new = e["expected"].encode(), e["replacement"].encode()
        assert 0 <= lo < hi <= len(before[path])
        assert old == before[path][lo:hi] == after[path][lo:hi] == b'"' + new + b'"'
        if e["rule"] == "unquote.bool":
            assert new in (b"true", b"false")
        else:
            assert 0 <= int(new) < RULES[e["rule"]] and str(int(new)).encode() == new
        after[path] = after[path][:lo] + new + after[path][hi:]
    assert reply["candidateSnapshot"] == snapshot(after)
    assert reply["dirtySources"] == [
        {"file": p, "sha256": sha256(old).hexdigest(), "candidateSha256": sha256(after[p]).hexdigest()}
        for p, old in before.items() if old != after[p]]
    with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
        groups, names = {}, {}
        for p, source in after.items():
            folder, leaf = os.path.split(p)
            dest = Path(tmp) / str(groups.setdefault(folder, len(groups))) / leaf
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(source)
            names[str(dest)] = p
        report = json.loads(run(SEED, "check", "--json", "--detail", *names, status=0 if reply["ok"] else 2))
        for issue in report["diagnostics"]:
            issue["file"] = names[issue["file"]]
            if "declaration" in issue:
                d = issue["declaration"]
                d["file"] = names[d["file"]]
        assert reply["remaining"] == report, (reply, report)
    return after


def public():
    Path("src").mkdir()
    Path("lib").mkdir()
    lib = Path("lib/shared.oil").absolute()
    lib.write_bytes(LIB)
    prefix = Path("src/shared.oil")
    prefix.write_bytes(b'// use ignored; "false"\r\nfn amount()->u64{limit("5","false")}')
    app = Path('src/call "λ" \\ \nfile.oil')
    marker = Path("executed").absolute()
    side = f'fn side()->u64 needs {{native,fs}}{{let wrote=file_write_new("{marker}",0,0); 7}}\n'.encode()
    side += b'fn reveal()->bytes needs {native,fs}{let n=side(); "true"}\n'
    app.write_bytes(side + MAIN + b'wrap_add(limit("42", // "true"\r\n "true"),wrap_add(side(),"1")))}')
    paths = [prefix, app, lib]
    stale_report = run(SEED, "check", "--json", "--detail", *paths, status=2)
    first = driver("repaired", *paths)
    assert first["checks"] == 6 and first["maxEdits"] == 8, first
    assert first == driver("repaired", "--snapshot", first["snapshot"], *paths, data=b"untrusted stdin")
    actual = replay(first, paths)
    assert actual[str(prefix)] == prefix.read_bytes().replace(b'limit("5","false")', b'limit(5,false)')
    assert actual[str(app)] == side + MAIN + b'wrap_add(limit(42, // "true"\r\n true),wrap_add(side(),1)))}'
    for budget in (0, 1, 3, 4, 5):
        result = driver("budget" if budget < 5 else "repaired", "--max-edits", str(budget), *paths)
        assert result["checks"] == budget + 1
        replay(result, paths)
    driver("rejected", "--snapshot", first["snapshot"], *reversed(paths), reason="stale_snapshot")
    lib.write_bytes(LIB.replace(b"flag", b"gate"))
    driver("rejected", "--snapshot", first["snapshot"], *paths, reason="stale_snapshot")
    lib.write_bytes(LIB)
    # A stale diagnostic on stdin cannot become a proposal, even with the
    # same file order. A subsequent unsupported error keeps the safe prefix.
    app.write_bytes(side + MAIN + b'limit(side(),"yes"))}')
    partial = driver("unsupported", *paths, data=stale_report, reason="ambiguous_boolean")
    assert partial["checks"] == 3
    assert replay(partial, paths)[str(app)] == app.read_bytes()
    for call, reason in [
        (b'limit(side(),"TRUE")', "ambiguous_boolean"), (b'limit(side())', "missing_argument"),
        (b'limit(5,true,side())', "excess_argument"), (b'limit(1,("true"))', "not_literal"),
        (b'limit(1,reveal())', "not_literal"),
        (b'limit(1,if true {"true"} else {"false"})', "not_literal"),
        (b'limit("01",true)', "noncanonical_decimal"),
        (b'limit("18446744073709551616",true)', "invalid_decimal"),
        (b'limit(1,1)', "type_pair"), (b'missing()', "diagnostic"),
    ]:
        app.write_bytes(side + MAIN + call + b")}")
        raw = driver("unsupported", app, lib, reason=reason)
        assert not raw["patch"]
        replay(raw, [app, lib])
    app.write_bytes(side + MAIN + b'limit(side(),"true"))}')
    assert b'limit(side(),true)' in replay(driver("repaired", app, lib), [app, lib])[str(app)]
    app.write_bytes(side + MAIN + b'limit(side(),true))}')
    replay(driver("clean", app, lib, data=stale_report), [app, lib])
    assert not marker.exists()

    many = Path("-many.oil")
    many.write_bytes(b"fn main()->unit{" + b"".join(
        f'let x{i}=wrap_add("{i}",0);'.encode() for i in range(65)) + b"}")
    full = driver("budget", "--max-edits", "64", "--", many, reason="edit_limit")
    assert full["checks"] == 65
    replay(full, [many])
    many.write_bytes(MAIN + b'wrap_add("18446744073709551615","0"))}')
    replay(driver("repaired", "--", many), [many])


def narrow():
    lib, app = Path("widths.oil"), Path("use-widths.oil")
    paths = [lib, app]
    lib.write_bytes(WIDTHS + b'fn largest()->u64{' + MAXIMA + b'}')
    app.write_bytes(MAIN + b'total("0","0","0"))}')
    reply = driver("repaired", *paths)
    after = replay(reply, paths)
    assert after[str(lib)] == WIDTHS + b'fn largest()->u64{total(255,65535,4294967295)}'
    assert after[str(app)] == MAIN + b'total(0,0,0))}'
    assert [edit["rule"] for edit in reply["patch"]] == ["unquote.u32", "unquote.u16", "unquote.u8"] * 2
    partial = driver("budget", "--max-edits", "4", *paths)
    replay(partial, paths)
    issue, = partial["remaining"]["diagnostics"]
    assert issue["expectedType"] == "u16"
    lib.write_bytes(WIDTHS.replace(b"a:u8", b"a:u16"))
    driver("rejected", "--snapshot", reply["snapshot"], *paths, reason="stale_snapshot")

    for width in (8, 16, 32):
        kind = f"u{width}"
        for annotation, value, reason in [
            (kind, str(1 << width), "decimal_out_of_range"),
            (kind, "01", "noncanonical_decimal"), (kind, "-1", "invalid_decimal"),
            (f"{kind}[0..={(1 << width) - 1}]", "1", "bounded_parameter"),
        ]:
            lib.write_text(f"fn take(n:{annotation})->u64{{n}}")
            app.write_bytes(MAIN + f'take("{value}"))}}'.encode())
            refusal = driver("unsupported", *paths, reason=reason)
            assert not refusal["patch"]
            replay(refusal, paths)


def guards():
    source = Path("main.oil")
    lib = Path("helpers.oil")
    lib.write_bytes(LIB)
    source.write_bytes(b'// use ignored;\r\n use //comment\n helpers ;\n' + MAIN + b'limit("42","true"))}')
    driver("rejected", source, reason="unlisted_import")
    other = Path("lib/helpers.oil")
    other.write_bytes(LIB)
    driver("rejected", source, other, reason="unlisted_import")
    for paths in ([source, lib], [lib, source]):
        replay(driver("repaired", *paths), paths)
    # A nested unlisted import must not even read an existing FIFO.
    os.mkfifo("blocked.oil")
    lib.write_bytes(b"use blocked;\n" + LIB)
    driver("rejected", source, lib, reason="unlisted_import")
    driver("rejected", "blocked.oil", reason="not_regular")
    lib.write_bytes(LIB)
    os.link(source, "alias.oil")
    os.symlink(source, "link.oil")
    for alias in (source, "./main.oil", source.absolute(), "alias.oil"):
        driver("rejected", source, alias, reason="duplicate_source")
    for file in ("link.oil", "lib"):
        driver("rejected", file, reason="not_regular")
    driver("rejected", "absent.oil", reason="read_source")
    if sys.platform.startswith("linux"):
        driver("rejected", b"malformed-\xff", reason="invalid_path")
    Path("bad").write_bytes(b"//\0")
    driver("rejected", "bad", reason="nul_in_source")
    Path("bad").write_bytes(b" " * (3 * 1024**2))
    driver("rejected", "bad", reason="source_limit")
    for args in [(), ("--",), ("--snapshot", "0", source), ("--report", source),
                 ("--max-edits", "1", "--max-edits", "2", source)]:
        driver("rejected", *args)
    for value in ("", "01", "-1", "65", "1.0", "nan"):
        driver("rejected", "--max-edits", value, source, reason="invalid_budget")


def protocol():
    """Directly drive the helpers so stale copies and forged proposals are testable."""
    original = [Path("declaration"), Path("program")]
    copies = [Path("a"), Path("b")]
    declarations = LIB + WIDTHS + b"fn largest()->u64{" + MAXIMA + b"}"
    original[0].write_bytes(declarations)
    original[1].write_bytes(MAIN + b'limit("42","true"))}')
    initial = run(GUARD, "capture", *copies, *original).strip()
    assert initial == run(REPAIR, "snapshot", *original).strip()
    journal = []
    for step in range(6):
        digest = run(REPAIR, "snapshot", *copies).strip()
        report = run(SEED, "check", "--json", "--detail", *copies, status=2 if step < 5 else 0)
        check = Path(f"check{step}")
        check.write_bytes(report)
        raw = run(REPAIR, "propose", digest, *copies, data=report)
        if step == 0:
            copies[0].write_bytes(declarations.replace(b"flag", b"gate"))
            rejected = run(REPAIR, "propose", digest, *copies, data=report, status=2)
            assert json.loads(rejected)["reason"] == "stale_snapshot"
            for key in (digest, run(REPAIR, "snapshot", *copies).strip()):
                rejected = run(GUARD, "step", key, "apply", check, *copies, data=raw, status=2)
                assert json.loads(rejected)["reason"] == "stale_snapshot"
            copies[0].write_bytes(declarations)
            plan = json.loads(raw)
            edit, = plan["edits"]
            forged = [raw + raw, raw.replace(b'"byte":', b'"b\\u0079te":1,"byte":'),
                      dict(plan, edits=[edit, edit]), dict(plan, rule="insert"), dict(plan, rule="unquote.u64")]
            for changes in [dict(file="outside"), dict(sha256="0" * 64), dict(byte=-1), dict(endByte=500),
                            dict(replacement="false"), dict(expected='"1"')]:
                forged.append(dict(plan, edits=[dict(edit, **changes)]))
            for value in forged:
                data = value if isinstance(value, bytes) else json.dumps(value).encode()
                run(GUARD, "step", digest, "apply", check, *copies, data=data, status=2)
                assert not Path("next").exists()
        result = run(GUARD, "step", digest, "apply", check, *copies, data=raw)
        if step < 5:
            assert result in (b"0\n", b"1\n")
            entry = Path(f"edit{step}")
            entry.write_bytes(raw)
            journal.extend([entry, check])
            Path("next").replace(copies[int(result)])
        else:
            assert result == b"done\n" and not Path("next").exists()
            Path("terminal").write_bytes(raw)
    args = [GUARD, "report", initial, "5", "5", "terminal", check, *journal, *copies, *original]
    reply = json.loads(run(*args))
    assert reply["status"] == "repaired"
    assert [edit["rule"] for edit in reply["patch"]] == [
        "unquote.u32", "unquote.u16", "unquote.u8", "unquote.bool", "unquote.u64"]
    replay(reply, original)
    # Tampering with a journal entry after the splice must also fail.
    entry = next(p for p in journal[::2] if b"unquote.u8" in p.read_bytes())
    saved = entry.read_bytes()
    entry.write_bytes(saved.replace(b"unquote.u8", b"unquote.u16"))
    assert b"invalid_rule" in run(*args, status=2)
    entry.write_bytes(saved)
    original[0].write_bytes(declarations.replace(b"u8", b"u16"))
    assert b"stale_snapshot" in run(*args, status=2)
    original[0].write_bytes(declarations)
    for p in copies:
        saved = p.read_bytes()
        p.write_bytes(saved.replace(b"limit", b"other"))
        failure = json.loads(run(*args, status=2))
        assert failure["reason"] == "candidate_mismatch" and failure["edits"] == [] and "patch" not in failure
        p.write_bytes(saved)


def narrow_guards():
    """Exercise valid-digest forgeries the real proposer would never emit."""
    lib, app, check = Path("params"), Path("args"), Path("diagnostic")
    paths = [lib, app]
    for width in (8, 16, 32):
        kind = f"u{width}"
        past = 1 << width
        for annotation, value, reason in [
            (kind, str(past), "decimal_out_of_range"),
            (f"{kind}[0..={past - 1}]", "42", "bounded_parameter"),
        ]:
            lib.write_text(f"fn take(n:{annotation})->u64{{n}}")
            app.write_bytes(MAIN + f'take("{value}"))}}'.encode())
            digest = run(REPAIR, "snapshot", *paths).strip().decode()
            report = run(SEED, "check", "--json", "--detail", *paths, status=2)
            check.write_bytes(report)
            refusal = json.loads(run(REPAIR, "propose", digest, *paths, data=report))
            assert refusal["status"] == "unsupported" and refusal["reason"] == reason
            issue, = json.loads(report)["diagnostics"]
            edit = {key: issue[key] for key in ("file", "byte", "endByte")}
            edit.update(sha256=sha256(app.read_bytes()).hexdigest(), expected=f'"{value}"', replacement=value)
            forged = dict(schema="oil.repair.v1", status="proposed", code="call.type",
                          snapshot=digest, rule="unquote." + kind, edits=[edit])
            for rule, expected in [("unquote." + kind, reason), ("unquote.u64", "invalid_rule")]:
                raw = json.dumps(dict(forged, rule=rule)).encode()
                result = run(GUARD, "step", digest, "apply", check, *paths, data=raw, status=2)
                assert json.loads(result)["reason"] == expected
                assert not Path("next").exists()
            # Widening the diagnostic too must not override the declaration.
            issue["expectedType"] = "u64"
            check.write_text(json.dumps(dict(json.loads(report), diagnostics=[issue])))
            raw = json.dumps(dict(forged, rule="unquote.u64")).encode()
            result = run(GUARD, "step", digest, "apply", check, *paths, data=raw, status=2)
            assert json.loads(result)["reason"] == "declaration_mismatch"
            assert not Path("next").exists()


def private_repairs():
    """Verify file-local private receiver visibility, signature isolation and fail-closed boundaries."""
    a, b = Path("priv_a.oil"), Path("priv_b.oil")

    # Distinct file-local private functions with the same name and swapped widths.
    a_src = b'private fn take(x:u16,y:u8)->u64{x+y}\nfn from_a()->u64{take("300","200")}\n'
    b_src = b'private fn take(y:u8,x:u16)->u64{x+y}\n' + MAIN + b'wrap_add(from_a(),take("200","300")))}\n'
    a.write_bytes(a_src)
    b.write_bytes(b_src)
    for paths in ([a, b], [b, a]):
        reply = driver("repaired", *paths)
        after = replay(reply, paths)
        assert after[str(a)] == a_src.replace(b'"300","200"', b'300,200')
        assert after[str(b)] == b_src.replace(b'"200","300"', b'200,300')
        rules_by_file = {
            str(p): [e["rule"] for e in reply["patch"] if e["file"] == str(p)]
            for p in (a, b)
        }
        assert rules_by_file[str(a)] == ["unquote.u8", "unquote.u16"]
        assert rules_by_file[str(b)] == ["unquote.u16", "unquote.u8"]

    # Bounded local private receiver must stay untouched even when another file has an unbounded one.
    a.write_bytes(b'private fn take(n:u8)->u64{n}\nfn from_a()->u64{take("42")}\n')
    b.write_bytes(b'private fn take(n:u8[0..=7])->u64{n}\n' + MAIN + b'wrap_add(from_a(),take("3")))}\n')
    partial = driver("unsupported", a, b, reason="bounded_parameter")
    assert len(partial["patch"]) == 1 and partial["patch"][0]["file"] == str(a)
    after = replay(partial, [a, b])
    assert after[str(a)] == b'private fn take(n:u8)->u64{n}\nfn from_a()->u64{take(42)}\n'
    assert after[str(b)] == b.read_bytes()

    a.write_bytes(b'private fn take(n:u8)->u64{n}\nfn from_a()->u64{take(42)}\n')
    for paths in ([a, b], [b, a]):
        refusal = driver("unsupported", *paths, reason="bounded_parameter")
        assert not refusal["patch"]
        replay(refusal, paths)

    # Converse: bounded private receiver in another file must not block a local unbounded one.
    a.write_bytes(b'private fn take(n:u8[0..=7])->u64{n}\nfn from_a()->u64{take(3)}\n')
    b.write_bytes(b'use priv_a;\nprivate fn take(n:u8)->u64{n}\n' + MAIN + b'wrap_add(from_a(),take("42")))}\n')
    for paths in ([a, b], [b, a]):
        reply = driver("repaired", *paths)
        assert [e["rule"] for e in reply["patch"]] == ["unquote.u8"]
        replay(reply, paths)

    # Wider private receiver in another file must not widen a local narrow private receiver.
    a.write_bytes(b'private fn take(n:u64)->u64{n}\n')
    b.write_bytes(b'private fn take(n:u8)->u64{n}\n' + MAIN + b'take("256"))}\n')
    for paths in ([a, b], [b, a]):
        refusal = driver("unsupported", *paths, reason="decimal_out_of_range")
        assert not refusal["patch"]
        replay(refusal, paths)

    # Inaccessible private receiver defined only in another file stays unedited.
    for prefix in (b"", b"use priv_a;\n"):
        b.write_bytes(prefix + MAIN + b'take("42"))}\n')
        for paths in ([a, b], [b, a]):
            refusal = driver("unsupported", *paths, reason="diagnostic")
            assert not refusal["patch"]
            replay(refusal, paths)

    # Contextual "private" identifiers: parameter name and function name.
    a.write_bytes(b'private fn take(private:u64)->u64{private}\n')
    b.write_bytes(b'private fn take(private:u8)->u64{private}\n' + MAIN + b'take("42"))}\n')
    replay(driver("repaired", a, b), [a, b])
    a.write_bytes(b'fn private(n:u8)->u64{n}\n')
    b.write_bytes(MAIN + b'private("42"))}\n')
    replay(driver("repaired", a, b), [a, b])
    a.write_bytes(b'private fn private(n:u64)->u64{n}\n')
    b.write_bytes(b'private fn private(n:u8)->u64{n}\n' + MAIN + b'private("42"))}\n')
    replay(driver("repaired", a, b), [a, b])
    b.write_bytes(MAIN + b'private("42"))}\n')
    replay(driver("unsupported", a, b, reason="diagnostic"), [a, b])

    # A visible callback can come before or after the ordinary repair target.
    a.write_bytes(b'private fn inc(x:u64)->u64{x}\n')
    b.write_bytes(b'private fn take(n:u8,f:fn(u64)->u64)->u64{f(n)}\n'
                  b'private fn inc(x:u64)->u64{x}\n' + MAIN + b'take("42",inc))}\n')
    replay(driver("repaired", a, b), [a, b])
    b.write_bytes(b'fn apply(n:u8,f:fn(u64)->u64)->u64{f(n)}\n' + MAIN + b'apply("42",inc))}\n')
    replay(driver("unsupported", a, b, reason="diagnostic"), [a, b])
    b.write_bytes(b'fn apply(f:fn(u64)->u64)->u64{f("42")}\n'
                  b'private fn inc(x:u64)->u64{x}\n' + MAIN + b'apply(inc))}\n')
    replay(driver("unsupported", b, reason="diagnostic"), [b])
    b.write_bytes(b'private fn take<T>(x:T,n:u8)->u64{n}\n' + MAIN + b'take(1,"42"))}\n')
    replay(driver("unsupported", b, reason="generic_parameter"), [b])
    receiver = b'private fn take(f:fn(u64)->u64,n:u8)->u64{f(n)}\n'
    local = b'private fn inc(x:u64)->u64{wrap_add(x,1)}\n'
    b.write_bytes(receiver + local + MAIN + b'take(inc,"42"))}\n')
    after = replay(driver("repaired", a, b), [a, b])
    assert after[str(b)] == receiver + local + MAIN + b'take(inc,42))}\n'

    # Preserve callback resolution, argument expressions and the declared
    # width. An earlier callback must not make any of these edits eligible.
    for header, call, reason in [
        (receiver, b'take(inc,"42")', "diagnostic"),  # inc is private to a
        (receiver + local, b'take(inc(1),"42")', "diagnostic"),
        (receiver + local.replace(b'->u64{', b'->u64 needs{stdout}{'), b'take(inc,"42")', "diagnostic"),
        (receiver + local + local, b'take(inc,"42")', "diagnostic"),
        (receiver + local, b'take(inc,"256")', "decimal_out_of_range"),
        (receiver.replace(b'n:u8', b'n:u8[0..=50]') + local, b'take(inc,"42")', "bounded_parameter"),
        (receiver + local + b'fn side()->bytes needs{stdout}{print(1);"42"}',
         b'take(inc,side())', "not_literal"),
        (receiver.replace(b'take(', b'take<T>(x:T,') + local, b'take(1,inc,"42")', "generic_parameter"),
    ]:
        b.write_bytes(header + MAIN + call + b")}\n")
        refusal = driver("unsupported", a, b, reason=reason)
        assert not refusal["patch"]
        replay(refusal, [a, b])


def signed_and_option_repairs():
    app = Path("prefix.oil")
    header = b'fn take(x:i8,y:option<bool>,n:u8)->u64{n}\n'
    body = MAIN + b'take(-1,some(true),"42"))}'
    app.write_bytes(header + body)
    result = driver("repaired", app)
    assert [e["rule"] for e in result["patch"]] == ["unquote.u8"]
    assert replay(result, [app])[str(app)] == header + body.replace(b'"42"', b'42')

    for program, reason in [
        (header + body.replace(b'-1', b'"1"'), "type_pair"),
        (header + body.replace(b'some(true)', b'"true"'), "type_pair"),
        (header + body.replace(b'"42"', b'"256"'), "decimal_out_of_range"),
        (header.replace(b'n:u8', b'n:u8[0..=99]') + body, "bounded_parameter"),
        (header + header + body, "diagnostic"),
    ]:
        app.write_bytes(program)
        refusal = driver("unsupported", app, reason=reason)
        assert not refusal["patch"]
        replay(refusal, [app])


def result_option_repairs():
    lib, app = Path("result-lib.oil"), Path("result-app.oil")
    paths = [app, lib]
    header = b'fn take(r:result<option<u64>,u64>,n:u8)->u64{match r{ok(v){n} err(e){e}}}\n'
    body = (b'fn read()->result<option<u64>,u64>{ok(some(7))}\n' + MAIN +
            b'take(read(),"42"))}')
    lib.write_bytes(header)
    app.write_bytes(body)
    result = driver("repaired", *paths)
    assert [e["rule"] for e in result["patch"]] == ["unquote.u8"]
    assert replay(result, paths) == {str(app): body.replace(b'"42"', b'42'), str(lib): header}
    unused = header.replace(b'ok(v){n}', b'ok(v){0}')
    for declaration, caller, reason in [
        (header, body.replace(b"option<u64>", b"option<bool>").replace(b"some(7)", b"some(true)"), "type_pair"),
        (header, body.replace(b'take(read(),', b'take(ok(some("7")),'), "diagnostic"),
        (header, body.replace(b'take(read(),', b'take("7",'), "type_pair"),
        (header.replace(b'option<u64>,u64', b'option<u64>,bool'), body, "diagnostic"),
        (header.replace(b'n:u8', b'n:u8[0..=99]'), body, "bounded_parameter"),
        (unused.replace(b'n:u8', b'n:i8'), body, "type_pair"),
        (unused.replace(b'n:u8', b'n:option<u64>'), body, "type_pair"),
        (unused.replace(b'n:u8', b'n:result<option<u64>,u64>'), body, "type_pair"),
        (header, body.replace(b'"42"', b'"256"'), "decimal_out_of_range"),
        (b'private ' + header, body, "diagnostic"),
    ]:
        lib.write_bytes(declaration)
        app.write_bytes(caller)
        refusal = driver("unsupported", *paths, reason=reason)
        assert refusal["patch"] == refusal["dirtySources"] == []
        replay(refusal, paths)


def record_repairs():
    lib, app = Path("record-lib.oil"), Path("record-app.oil")
    paths = [app, lib]
    record = b'record Entry<K,V>(key:K,item:option<V>);\n'
    header = b'fn take<Key>(row:Entry<Key,bool>,n:u8)->u64{n}\n'
    marker = Path("record-executed").absolute()
    side = f'fn side()->u64 needs{{native,fs}}{{let wrote=file_write_new("{marker}",0,0); 7}}\n'.encode()
    side += b'fn text()->bytes needs{native,fs}{let n=side();"42"}\n'
    body = side + MAIN + b'take(Entry(side(),some(false)),"42"))}'
    lib.write_bytes(record + header)
    app.write_bytes(body)
    pending = driver("budget", "--max-edits", "0", *paths)
    issue, = pending["remaining"]["diagnostics"]
    assert issue["argumentIndex"] == 1 and issue["parameter"] == "n" and not pending["patch"]
    result = driver("repaired", "--snapshot", pending["snapshot"], *paths)
    assert [e["rule"] for e in result["patch"]] == ["unquote.u8"]
    assert replay(result, paths) == {str(app): body.replace(b',"42"', b',42'), str(lib): record + header}
    for declaration, caller, reason in [
        (header, body.replace(b'some(false)', b'some("false")'), "type_pair"),
        (header, body.replace(b',"42"', b',text()'), "not_literal"),
        (header, body.replace(b',"42"', b',"256"'), "decimal_out_of_range"),
        (header.replace(b'n:u8', b'n:u8[0..=99]'), body, "bounded_parameter"),
        (b'private ' + header, body, "diagnostic"),
        (header + header, body, "diagnostic"),
    ]:
        lib.write_bytes(record + declaration)
        app.write_bytes(caller)
        refusal = driver("unsupported", *paths, reason=reason)
        assert refusal["patch"] == refusal["dirtySources"] == [] and not marker.exists()
        replay(refusal, paths)


def array_repairs():
    lib, app = Path("array-lib.oil"), Path("array-app.oil")
    paths = [app, lib]
    header = (b'fn take(a:[u64;2],r:result<[u64;2],u64>,tag:option<bool>,n:u8)->u64{'
              b'match r{ok(v){wrap_add(v[0],n)} err(i){i}}}\n')
    marker = Path("array-executed").absolute()
    side = f'fn side()->bytes needs{{native,fs}}{{let wrote=file_write_new("{marker}",0,0); "42"}}\n'.encode()
    body = side + MAIN + b'take([1,2,],array_set([1,2],0,9),some(true),"42"))}'
    lib.write_bytes(header)
    app.write_bytes(body)
    result = driver("repaired", *paths)
    assert [e["rule"] for e in result["patch"]] == ["unquote.u8"]
    assert replay(result, paths) == {str(app): body.replace(b',"42"', b',42'), str(lib): header}
    for declaration, caller, reason in [
        (header, body.replace(b'[1,2,]', b'[1]'), "type_pair"),
        (header, body.replace(b'array_set([1,2]', b'array_set([1]'), "type_pair"),
        (header, body.replace(b'some(true)', b'"true"'), "type_pair"),
        (header, body.replace(b',"42"', b',side()'), "not_literal"),
        (header, body.replace(b',"42"', b',"256"'), "decimal_out_of_range"),
        (header.replace(b'n:u8', b'n:u8[0..=99]'), body, "bounded_parameter"),
        (b'private ' + header, body, "diagnostic"),
    ]:
        lib.write_bytes(declaration)
        app.write_bytes(caller)
        refusal = driver("unsupported", *paths, reason=reason)
        assert refusal["patch"] == refusal["dirtySources"] == [] and not marker.exists()
        replay(refusal, paths)


def private_guards():
    """Verify guard step and report reject cross-file private redirections and stale source sets."""
    def locate_token(paths, index, needle):
        raw = paths[index].read_bytes()
        offset = raw.index(needle)
        prefix = sum(len(p.read_bytes()) + 1 for p in paths[:index])
        before = raw[:offset]
        line = before.count(b"\n") + 1
        column = offset - (before.rfind(b"\n") + 1) + 1
        return dict(file=str(paths[index]), byte=offset, endByte=offset + 1,
                    combinedByte=prefix + offset, line=line, column=column)

    a, b, c = Path("ga.oil"), Path("gb.oil"), Path("gc.oil")
    check, proposal, terminal = Path("gcheck"), Path("gprop"), Path("gterm")
    paths = [a, b]

    # 1. Cross-file private declaration redirection (with comment between private and fn)
    #    must fail closed in BOTH guard step (apply/stop) and guard report (journal/budget).
    a.write_bytes(b'private // local\nfn take(f:fn(u64,u64)->u64,n:u8)->u64{n}\n')
    b.write_bytes(b'private fn take(f:fn(u64,u64)->u64,n:u8[0..=7])->u64{n}\n'
                  b'fn plus(x:u64,y:u64)->u64{wrap_add(x,y)}\n'
                  b'fn main()->unit{let r=take(plus,"42");}\n')
    digest = run(REPAIR, "snapshot", *paths).strip().decode()
    report = json.loads(run(SEED, "check", "--json", "--detail", *paths, status=2))
    issue = dict(report["diagnostics"][0])
    issue["declaration"] = locate_token(paths, 0, b'n:u8')
    forged_check = json.dumps(dict(report, diagnostics=[issue])).encode()
    check.write_bytes(forged_check)
    edit = {key: issue[key] for key in ("file", "byte", "endByte")}
    edit.update(sha256=sha256(b.read_bytes()).hexdigest(), expected='"42"', replacement="42")
    forged_prop = json.dumps(dict(schema="oil.repair.v1", status="proposed", code="call.type",
                                  snapshot=digest, rule="unquote.u8", edits=[edit])).encode()
    for action in ("apply", "stop"):
        rejected = run(GUARD, "step", digest, action, check, *paths, data=forged_prop, status=2)
        assert json.loads(rejected)["reason"] == "private_declaration", rejected
        assert not Path("next").exists()
    proposal.write_bytes(forged_prop)
    # Also rejected during report verification (budget=0 / terminal proposal).
    rejected = run(GUARD, "report", digest, "0", "0", proposal, check, *paths, *paths, status=2)
    assert json.loads(rejected)["reason"] == "private_declaration", rejected

    # 2. Cross-file wider private receiver cannot widen a local narrow private receiver.
    a.write_bytes(b'private fn take(n:u64)->u64{n}\n')
    b.write_bytes(b'private fn take(n:u8)->u64{n}\nfn main()->unit{let r=take("256");}\n')
    digest = run(REPAIR, "snapshot", *paths).strip().decode()
    report = json.loads(run(SEED, "check", "--json", "--detail", *paths, status=2))
    issue = dict(report["diagnostics"][0], expectedType="u64")
    issue["declaration"] = locate_token(paths, 0, b'n:u64')
    check.write_text(json.dumps(dict(report, diagnostics=[issue])))
    edit = {key: issue[key] for key in ("file", "byte", "endByte")}
    edit.update(sha256=sha256(b.read_bytes()).hexdigest(), expected='"256"', replacement="256")
    forged_prop = json.dumps(dict(schema="oil.repair.v1", status="proposed", code="call.type",
                                  snapshot=digest, rule="unquote.u64", edits=[edit])).encode()
    rejected = run(GUARD, "step", digest, "apply", check, *paths, data=forged_prop, status=2)
    assert json.loads(rejected)["reason"] == "private_declaration", rejected
    assert not Path("next").exists()

    # 3. Split private modifier across file boundary must be rejected.
    a.write_bytes(b'private\n')
    b.write_bytes(b'fn take(n:u8)->u64{n}\n')
    c.write_bytes(b'fn main()->unit{let r=take("42");}\n')
    triple = [a, b, c]
    digest = run(REPAIR, "snapshot", *triple).strip().decode()
    raw_c = c.read_bytes()
    arg_start = raw_c.index(b'"42"')
    c_prefix = sum(len(p.read_bytes()) + 1 for p in triple[:2])
    forged_issue = dict(
        code="call.type", message="argument type mismatch", file=str(c),
        byte=arg_start, endByte=arg_start + 4, combinedByte=c_prefix + arg_start,
        line=1, column=arg_start + 1, callee="take", argumentIndex=0,
        expectedType="u8", actualType="bytes", parameter="n",
        declaration=locate_token(triple, 1, b'n:u8'),
    )
    check.write_text(json.dumps(dict(schema="oil.check.v1", ok=False, diagnostics=[forged_issue])))
    edit = dict(file=str(c), sha256=sha256(raw_c).hexdigest(), byte=arg_start,
                endByte=arg_start + 4, expected='"42"', replacement="42")
    forged_prop = json.dumps(dict(schema="oil.repair.v1", status="proposed", code="call.type",
                                  snapshot=digest, rule="unquote.u8", edits=[edit])).encode()
    rejected = run(GUARD, "step", digest, "apply", check, *triple, data=forged_prop, status=2)
    assert json.loads(rejected)["reason"] == "private_declaration", rejected
    assert not Path("next").exists()

    # 4. Cross-file public fn cannot override a same-file fn declaration; wrong callee,
    #    record field, wrong parameter index and generic declarations are rejected.
    a.write_bytes(b'fn take(x:u64,n:u8)->u64{n}\nfn other(x:u64,n:u8)->u64{n}\n'
                  b'record Take(x:u64,n:u8);\nfn take_g<T>(x:T,n:u8)->u64{n}\n')
    b.write_bytes(b'private fn take(x:u64,n:u8[0..=7])->u64{n}\n'
                  b'fn main()->unit{let r=take(0,"42");}\n')
    digest = run(REPAIR, "snapshot", *paths).strip().decode()
    raw_b = b.read_bytes()
    arg_start = raw_b.index(b'"42"')
    b_prefix = len(a.read_bytes()) + 1
    b_line_start = raw_b.rfind(b"\n", 0, arg_start) + 1
    base_issue = dict(
        code="call.type", message="argument type mismatch", file=str(b),
        byte=arg_start, endByte=arg_start + 4, combinedByte=b_prefix + arg_start,
        line=2, column=arg_start - b_line_start + 1, callee="take", argumentIndex=1,
        expectedType="u8", actualType="bytes", parameter="n",
    )
    edit = dict(file=str(b), sha256=sha256(raw_b).hexdigest(), byte=arg_start,
                endByte=arg_start + 4, expected='"42"', replacement="42")
    forged_prop = json.dumps(dict(schema="oil.repair.v1", status="proposed", code="call.type",
                                  snapshot=digest, rule="unquote.u8", edits=[edit])).encode()
    raw_a = a.read_bytes()
    for marker, reason in [
        (b'fn take(x:u64,n:u8)', "declaration_mismatch"),
        (b'fn other(x:u64,n:u8)', "declaration_mismatch"),
        (b'record Take(x:u64,n:u8)', "declaration_mismatch"),
    ]:
        pos = raw_a.index(marker) + marker.index(b'n:u8')
        before = raw_a[:pos]
        decl = dict(file=str(a), byte=pos, endByte=pos + 1, combinedByte=pos,
                    line=before.count(b"\n") + 1, column=pos - (before.rfind(b"\n") + 1) + 1)
        check.write_text(json.dumps(dict(schema="oil.check.v1", ok=False,
                                         diagnostics=[dict(base_issue, declaration=decl)])))
        rejected = run(GUARD, "step", digest, "apply", check, *paths, data=forged_prop, status=2)
        assert json.loads(rejected)["reason"] == reason, (marker, rejected)
        assert not Path("next").exists()

    # Generic function declaration rejected even when callee name matches.
    a.write_bytes(b'fn take<T>(x:T,n:u8)->u64{n}\n')
    b.write_bytes(b'fn main()->unit{let r=take(0,"42");}\n')
    digest = run(REPAIR, "snapshot", *paths).strip().decode()
    report = json.loads(run(SEED, "check", "--json", "--detail", *paths, status=2))
    issue, = report["diagnostics"]
    check.write_text(json.dumps(report))
    edit = {key: issue[key] for key in ("file", "byte", "endByte")}
    edit.update(sha256=sha256(b.read_bytes()).hexdigest(), expected='"42"', replacement="42")
    forged_prop = json.dumps(dict(schema="oil.repair.v1", status="proposed", code="call.type",
                                  snapshot=digest, rule="unquote.u8", edits=[edit])).encode()
    rejected = run(GUARD, "step", digest, "apply", check, *paths, data=forged_prop, status=2)
    assert json.loads(rejected)["reason"] == "generic_parameter", rejected
    assert not Path("next").exists()

    # 5. Freshness against the same source set: a check generated on [b] alone has
    #    a different combinedByte than [a, b] and must fail closed in guard step.
    a.write_bytes(b'private fn pad()->u64{1}\n')
    b.write_bytes(b'fn main()->unit{let r=wrap_add("42",1);}\n')
    stale_single = run(SEED, "check", "--json", "--detail", b, status=2)
    check.write_bytes(stale_single)
    digest = run(REPAIR, "snapshot", *paths).strip().decode()
    issue, = json.loads(stale_single)["diagnostics"]
    edit = {key: issue[key] for key in ("file", "byte", "endByte")}
    edit.update(sha256=sha256(b.read_bytes()).hexdigest(), expected='"42"', replacement="42")
    forged_prop = json.dumps(dict(schema="oil.repair.v1", status="proposed", code="call.type",
                                  snapshot=digest, rule="unquote.u64", edits=[edit])).encode()
    rejected = run(GUARD, "step", digest, "apply", check, *paths, data=forged_prop, status=2)
    assert json.loads(rejected)["reason"] == "location_mismatch", rejected
    assert not Path("next").exists()

    # Stale clean check with wrong sourceBytes must fail closed in guard step.
    b.write_bytes(b'fn main()->unit{let r=wrap_add(42,1);}\n')
    stale_clean = run(SEED, "check", "--json", "--detail", b, status=0)
    check.write_bytes(stale_clean)
    digest = run(REPAIR, "snapshot", *paths).strip().decode()
    clean_prop = json.dumps(dict(schema="oil.repair.v1", status="clean",
                                 reason="no_diagnostics", edits=[])).encode()
    rejected = run(GUARD, "step", digest, "apply", check, *paths, data=clean_prop, status=2)
    assert json.loads(rejected)["reason"] == "unexpected_input", rejected

    # 6. Multi-step journal replay in guard report must reject a stale check from
    #    before step 0 shrank an earlier file, or a stale edit sha256, or stale final check.
    orig_a, orig_b = Path("orig_ga.oil"), Path("orig_gb.oil")
    copy_a, copy_b = Path("copy_ga.oil"), Path("copy_gb.oil")
    orig_a.write_bytes(b'private fn take(a:[u64;2],x:i64,t:result<option<bytes>,u64>,f:fn()->u64,n:u8)->u64{'
                       b'let _discard_tag=t; wrap_add(f(),n)}\n'
                       b'private fn base()->u64{1}\nfn helper()->u64{take([1,2,],-1,ok(none),base,"10")}\n')
    orig_b.write_bytes(b'private fn take(r:result<[u64;2],u64>,x:option<bool>,t:result<option<bytes>,u64>,'
                       b'f:fn()->u64,n:u16)->u64{let _discard_tag=t;'
                       b'match r{ok(a){wrap_add(f(),n)} err(i){i}}}\nprivate fn base()->u64{2}\n'
                       b'fn main()->unit{let r=wrap_add(helper(),take(array_set([3,4],1,5),none,ok(some("200")),base,"200"));}\n')
    originals, copies = [orig_a, orig_b], [copy_a, copy_b]
    initial = run(GUARD, "capture", *copies, *originals).strip().decode()
    journal = []
    for step_idx in range(3):
        key = run(REPAIR, "snapshot", *copies).strip().decode()
        rep = run(SEED, "check", "--json", "--detail", *STRICT, *copies, status=2 if step_idx < 2 else 0)
        cpath = Path(f"gc{step_idx}")
        cpath.write_bytes(rep)
        prop = run(REPAIR, "propose", key, *copies, data=rep)
        res = run(GUARD, "step", key, "apply", cpath, *copies, data=prop)
        if step_idx < 2:
            epath = Path(f"ge{step_idx}")
            epath.write_bytes(prop)
            journal.extend([epath, cpath])
            Path("next").replace(copies[int(res)])
        else:
            assert res == b"done\n"
            terminal.write_bytes(prop)
            final_check = cpath
    base_args = [GUARD, "report", initial, "2", "2", terminal, final_check, *journal, *copies, *originals]
    ok_reply = json.loads(run(*base_args))
    assert ok_reply["status"] == "repaired"
    after = replay(ok_reply, originals)
    assert after[str(orig_a)] == orig_a.read_bytes().replace(b'"10"', b'10')
    assert after[str(orig_b)] == orig_b.read_bytes().replace(b'base,"200"', b'base,200')
    saved_copy = copy_b.read_bytes()
    copy_b.write_bytes(saved_copy.replace(b'[3,4]', b'[3,0]'))
    failure = json.loads(run(*base_args, status=2))
    assert failure["reason"] == "candidate_mismatch" and failure["edits"] == [] and "patch" not in failure
    copy_b.write_bytes(saved_copy)

    # Corrupt step 1's check combinedByte (as if from before step 0 shrank copy_a by 2 bytes).
    saved_c1 = journal[3].read_bytes()
    doc = json.loads(saved_c1)
    doc["diagnostics"][0]["combinedByte"] += 2
    journal[3].write_text(json.dumps(doc))
    rejected = run(*base_args, status=2)
    assert json.loads(rejected)["reason"] == "location_mismatch", rejected
    journal[3].write_bytes(saved_c1)

    # Corrupt step 1's proposal file sha256.
    saved_e1 = journal[2].read_bytes()
    pdoc = json.loads(saved_e1)
    pdoc["edits"][0]["sha256"] = "0" * 64
    journal[2].write_text(json.dumps(pdoc))
    rejected = run(*base_args, status=2)
    assert json.loads(rejected)["reason"] == "stale_file", rejected
    journal[2].write_bytes(saved_e1)

    # Corrupt step 1's journal pair to redirect copy_b's call to copy_a's private fn.
    doc = json.loads(saved_c1)
    doc["diagnostics"][0]["expectedType"] = "u8"
    raw_copy_a = copy_a.read_bytes()
    n_pos = raw_copy_a.index(b'n:u8')
    doc["diagnostics"][0]["declaration"] = dict(
        file=str(copy_a), byte=n_pos, endByte=n_pos + 1,
        combinedByte=n_pos, line=1, column=n_pos + 1,
    )
    journal[3].write_text(json.dumps(doc))
    pdoc = json.loads(saved_e1)
    pdoc["rule"] = "unquote.u8"
    journal[2].write_text(json.dumps(pdoc))
    rejected = run(*base_args, status=2)
    assert json.loads(rejected)["reason"] == "private_declaration", rejected
    journal[3].write_bytes(saved_c1)
    journal[2].write_bytes(saved_e1)

    # Stale final unsupported check with wrong combinedByte must fail in guard report.
    orig_u1, orig_u2 = Path("orig_u1.oil"), Path("orig_u2.oil")
    copy_u1, copy_u2 = Path("copy_u1.oil"), Path("copy_u2.oil")
    orig_u1.write_bytes(b'private fn take(n:u8)->u64{n}\n')
    orig_u2.write_bytes(b'fn main()->unit{let r=take("42");}\n')
    u_orig, u_copy = [orig_u1, orig_u2], [copy_u1, copy_u2]
    u_init = run(GUARD, "capture", *u_copy, *u_orig).strip().decode()
    u_stale = run(SEED, "check", "--json", "--detail", copy_u2, status=2)
    check.write_bytes(u_stale)
    unsup_prop = json.dumps(dict(schema="oil.repair.v1", status="unsupported",
                                 reason="diagnostic", edits=[])).encode()
    terminal.write_bytes(unsup_prop)
    rejected = run(GUARD, "report", u_init, "8", "0", terminal, check, *u_copy, *u_orig, status=2)
    assert json.loads(rejected)["reason"] == "location_mismatch", rejected

    # Same-file wrong-parameter-index redirection (index 0 instead of 1) fails in guard step.
    a.write_bytes(b'private fn take(n:u8,m:u8[0..=7])->u64{n+m}\n'
                  b'fn main()->unit{let r=take(1,"42");}\n')
    digest = run(REPAIR, "snapshot", a).strip().decode()
    report = json.loads(run(SEED, "check", "--json", "--detail", a, status=2))
    issue = dict(report["diagnostics"][0], parameter="n")
    issue["declaration"] = locate_token([a], 0, b'n:u8')
    check.write_text(json.dumps(dict(report, diagnostics=[issue])))
    edit = {key: issue[key] for key in ("file", "byte", "endByte")}
    edit.update(sha256=sha256(a.read_bytes()).hexdigest(), expected='"42"', replacement="42")
    forged_prop = json.dumps(dict(schema="oil.repair.v1", status="proposed", code="call.type",
                                  snapshot=digest, rule="unquote.u8", edits=[edit])).encode()
    rejected = run(GUARD, "step", digest, "apply", check, a, data=forged_prop, status=2)
    assert json.loads(rejected)["reason"] == "declaration_mismatch", rejected
    assert not Path("next").exists()

    # Keep the scalar parameter and call at their real coordinates. Even
    # with fresh hashes, a malformed signature or ambiguous receiver must
    # fail both the live guard and replay of a pending budget proposal.
    header = (b'private fn take<Key>(e:Entry<Key,bool>,a:[u64;2],r:result<[u64;2],u64>,x:i8[-1..=2],y:option<u64>,'
              b't:result<option<bool>,u64>,f:fn(u64)->u64,n:u8)->u64{let _discard_tag=t;match r{ok(v){f(n)} err(i){i}}}\n')
    body = b'record Entry<K,V>(key:K,item:option<V>);\n' + header + (
        b'fn inc(x:u64)->u64{x}\n'
        b'fn main()->unit{let r=take(Entry(7,none),[1,2],array_set([3,4],0,5),-1,none,ok(some(false)),inc,"42");}\n')
    a.write_bytes(body)
    digest = run(REPAIR, "snapshot", a).strip()
    check.write_bytes(run(SEED, "check", "--json", "--detail", *STRICT, a, status=2))
    plan = json.loads(run(REPAIR, "propose", digest, a, data=check.read_bytes()))
    proposal.write_text(json.dumps(plan))
    assert run(GUARD, "step", digest, "stop", check, a, data=proposal.read_bytes()) == b"done\n"
    pending = json.loads(run(GUARD, "report", digest, "0", "0", proposal, check, a, a))
    assert pending["status"] == "budget" and not pending["patch"]
    malformed = (body.replace(b'Entry<Key,bool>', b'Entry<Key, i64>'), body.replace(b'<Key>', b'     '),
                 body.replace(b'<Key>', b'<K,y>'), body.replace(b'<Key,bool>', b'<Key,,ool>'),
                 body.replace(b'fn(u64)', b'fn(i64)'), body.replace(b'option<u64>', b'option<i64>'),
                 body.replace(b'option<bool>', b'option< u64>'), body.replace(b'option<bool>', b'option< Key>'),
                 body.replace(b'bool>,u64>', b'bool>, u8>'), body.replace(b'bool>,u64>', b'bool> u64>'),
                 body.replace(b'some(false)', b'some("yes")'), body.replace(b'option<bool>', b'option<bool '),
                 body.replace(b'option<bool>', b'bool        '),
                 body.replace(b'i8[-1', b'u8[-1'), body.replace(b'i8[-1', b'i8[+1'),
                 body.replace(b'n:u8', b'n:i8'), body + header,
                 body.replace(b'a:[u64;2]', b'a:[u64;3]'), body.replace(b'[3,4]', b'[3, ]'),
                 body.replace(b';2],u64>', b';8],u64>'), body.replace(b';2],u64>', b';2],i64>'),
                 body.replace(b'a:[u64;2]', b'a:[u64,2]'), body.replace(b'private fn', b'fn x(){ fn'))
    unbound = (body.replace(b'<Key>', b'<Kez>'), body.replace(b'<Key,bool>', b'<u64,bool>'))
    for bad in (*malformed, *unbound):
        a.write_bytes(bad)
        digest = run(REPAIR, "snapshot", a).strip().decode()
        plan["snapshot"] = digest
        plan["edits"][0]["sha256"] = sha256(bad).hexdigest()
        proposal.write_text(json.dumps(plan))
        reason = "generic_parameter" if bad in unbound else "declaration_mismatch"
        status, code = ("unsupported", 0) if bad in unbound else ("rejected", 2)
        denied = json.loads(run(REPAIR, "propose", digest, a, data=check.read_bytes(), status=code))
        assert denied["status"] == status and denied["reason"] == reason and not denied["edits"]
        for action in ("apply", "stop"):
            rejected = run(GUARD, "step", digest, action, check, a, data=proposal.read_bytes(), status=2)
            assert json.loads(rejected)["reason"] == reason and not Path("next").exists()
        rejected = run(GUARD, "report", digest, "0", "0", proposal, check, a, a, status=2)
        assert json.loads(rejected)["reason"] == reason


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp).resolve()
    SCRATCH = folder / "scratch"
    SCRATCH.mkdir()
    (folder / "input").mkdir()
    os.chdir(folder / "input")
    if not RUNNER:
        public()
        narrow()
        guards()
        private_repairs()
        signed_and_option_repairs()
        result_option_repairs()
        record_repairs()
        array_repairs()
        print("Verified original-range patches, budgets, refusals, private visibility, import isolation and untouched inputs")
    protocol()
    narrow_guards()
    private_guards()
    print(f"Verified capture, narrow and private guards, stale reports, rechecks and replay on {SEED.name}")
