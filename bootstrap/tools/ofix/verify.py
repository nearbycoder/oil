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
LIB = b'fn limit(n:u64,flag:bool)->u64{if flag {n} else {0}}\n'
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
            assert e["rule"] == "unquote.u64" and 0 <= int(new) < 2**64 and str(int(new)).encode() == new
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
    original[0].write_bytes(LIB)
    original[1].write_bytes(MAIN + b'limit("42","true"))}')
    initial = run(GUARD, "capture", *copies, *original).strip()
    assert initial == run(REPAIR, "snapshot", *original).strip()
    journal = []
    for step in range(3):
        digest = run(REPAIR, "snapshot", *copies).strip()
        report = run(SEED, "check", "--json", "--detail", *copies, status=2 if step < 2 else 0)
        raw = run(REPAIR, "propose", digest, *copies, data=report)
        if step == 0:
            copies[0].write_bytes(LIB.replace(b"flag", b"gate"))
            rejected = run(REPAIR, "propose", digest, *copies, data=report, status=2)
            assert json.loads(rejected)["reason"] == "stale_snapshot"
            for key in (digest, run(REPAIR, "snapshot", *copies).strip()):
                rejected = run(GUARD, "step", key, "apply", *copies, data=raw, status=2)
                assert json.loads(rejected)["reason"] == "stale_snapshot"
            copies[0].write_bytes(LIB)
            plan = json.loads(raw)
            edit, = plan["edits"]
            forged = [raw + raw, raw.replace(b'"byte":', b'"b\\u0079te":1,"byte":'),
                      dict(plan, edits=[edit, edit]), dict(plan, rule="insert"), dict(plan, rule="unquote.u64")]
            for changes in [dict(file="outside"), dict(sha256="0" * 64), dict(byte=-1), dict(endByte=500),
                            dict(replacement="false"), dict(expected='"1"')]:
                forged.append(dict(plan, edits=[dict(edit, **changes)]))
            for value in forged:
                data = value if isinstance(value, bytes) else json.dumps(value).encode()
                run(GUARD, "step", digest, "apply", *copies, data=data, status=2)
                assert not Path("next").exists()
        result = run(GUARD, "step", digest, "apply", *copies, data=raw)
        if step < 2:
            assert result == b"1\n"
            entry = Path(f"edit{step}")
            entry.write_bytes(raw)
            journal.append(entry)
            Path("next").replace(copies[1])
        else:
            assert result == b"done\n" and not Path("next").exists()
            Path("terminal").write_bytes(raw)
            Path("check").write_bytes(report)
    args = [GUARD, "report", initial, "2", "2", "terminal", "check", *journal, *copies, *original]
    reply = json.loads(run(*args))
    assert reply["status"] == "repaired"
    replay(reply, original)
    original[0].write_bytes(LIB.replace(b"flag", b"gate"))
    assert b"stale_snapshot" in run(*args, status=2)
    original[0].write_bytes(LIB)
    for p in copies:
        saved = p.read_bytes()
        p.write_bytes(saved.replace(b"limit", b"other"))
        assert b"candidate_mismatch" in run(*args, status=2)
        p.write_bytes(saved)


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp).resolve()
    SCRATCH = folder / "scratch"
    SCRATCH.mkdir()
    (folder / "input").mkdir()
    os.chdir(folder / "input")
    if not RUNNER:
        public()
        guards()
        print("Verified original-range patches, budgets, refusals, import isolation and untouched inputs")
    protocol()
    print(f"Verified capture, proposal guards, stale reports, rechecks and replay on {SEED.name}")
