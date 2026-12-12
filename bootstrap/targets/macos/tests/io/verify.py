"""Exercise the file operations used by a native Oil compiler in a fresh directory."""

import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
DARWIN = platform.system() == "Darwin"


def run(*args, data=b"", status=0):
    proc = subprocess.run(args, input=data, capture_output=True, timeout=30)
    if proc.returncode != status or proc.stderr:
        raise RuntimeError(f"{args}: expected exit {status}, got {proc.returncode}, "
                           f"stderr {proc.stderr[:300]!r}")
    return proc.stdout


def check_effects(compiler):
    for call in ('file_info(".",0,false)', 'redirect("out",2)'):
        for effect in ("native", "fs"):
            Path("bad.oil").write_text(
                f"fn main()->unit needs{{{effect}}}{{let value={call};}}")
            reply = json.loads(run(compiler, "check", "--json", "bad.oil", status=2))
            assert reply["diagnostics"][0]["code"] == "effect", reply


def check_imports(compiler):
    # Resolve the sibling beside its caller, even from a different directory.
    project = Path('project "λ"')
    project.mkdir()
    entry, dep = project / "entry.oil", project / "value.oil"
    entry.write_text("use value;\nfn main()->unit needs{stdout}{print(answer())}")

    def reject(message, path, line, column):
        reply = json.loads(run(compiler, "check", "--json", entry, status=2))
        assert reply["ok"] is False and len(reply["diagnostics"]) == 1, reply
        issue = reply["diagnostics"][0]
        assert (issue["message"], issue["file"], issue["line"], issue["column"]) == (
            message, str(path), line, column), issue
        failed = subprocess.run([compiler, "build", entry, "-o", "invalid"],
                                capture_output=True, timeout=30)
        assert failed.returncode == 2 and failed.stderr and not failed.stdout, failed
        assert not os.path.lexists("invalid")
        return issue

    issue = reject("cannot open import", dep, 1, 1)
    assert issue["code"] == "io" and issue["errno"] == 2 and issue["byte"] == 0, issue
    dep.symlink_to(entry.name)
    reject("symlink import", entry, 1, 5)
    dep.unlink()
    dep.mkdir()
    reject("expected regular import file", entry, 1, 5)
    dep.rmdir()
    dep.write_text("// cycle\nuse entry;")
    reject("cyclic import", dep, 2, 5)
    dep.write_text("fn answer()->u64{\n  unknown\n}")
    issue = reject("unknown binding", dep, 2, 3)
    assert issue["byte"] == dep.read_bytes().index(b"unknown"), issue
    assert issue["combinedByte"] == entry.stat().st_size + 1 + issue["byte"], issue

    dep.write_text("fn answer()->u64{42}")
    report = json.loads(run(compiler, "check", entry, "--json"))
    assert report["ok"] and report["count"] == 2, report
    assert report["sourceBytes"] == entry.stat().st_size + 1 + dep.stat().st_size, report
    app = project / "app"
    run(compiler, "build", entry, "-o", app)
    image = app.read_bytes()
    assert report["imageBytes"] == len(image), report
    assert run(app) == b"42\n"
    dep.write_text("fn answer()->u64{7}")
    link = project / "alias"
    link.symlink_to(app.name)
    for output in (app, link):
        assert run(compiler, "build", entry, "-o", output, status=2) == b""
        assert app.read_bytes() == image and os.readlink(link) == app.name


def metadata(path, follow):
    s = os.stat(path, follow_symlinks=follow)
    dev = (os.major(s.st_dev) << 32) | os.minor(s.st_dev)
    values = [s.st_mode, s.st_size, s.st_blocks, dev, s.st_ino,
              s.st_nlink, s.st_uid, s.st_gid]
    for stamp in (s.st_mtime_ns, s.st_atime_ns, s.st_ctime_ns):
        seconds, nanos = divmod(stamp, 10**9)
        values.extend([seconds % (1 << 64), nanos])
    return values + [s.st_blksize]


def check_info(source):
    os.link(source, "hard")
    os.symlink(source, "link")
    os.symlink("missing", "dangling")
    os.mkdir("dir")
    os.mkfifo("pipe")
    # The kernel may round these timestamps. Compare with its actual values.
    os.utime(source, ns=(1_630_000_000_012_345_678, -123_456_789))
    for path in (source, "hard", "link", "dangling", "dir", "pipe"):
        for follow in (False, True):
            if follow and path == "dangling":
                continue
            output = run("./stat", path, "follow" if follow else "self")
            fields = list(map(int, output.splitlines()))
            expected = metadata(path, follow)
            assert len(fields) == 16 and fields[:15] == expected, (path, follow, fields, expected)
            assert fields[15] & 0x7ff == 0x7ff, fields
    for missing in ("missing", "dangling"):
        assert run("./stat", source, "bounds", missing) == b""


def check_redirect(source, payload):
    # Repeated input opens under a small descriptor budget expose leaked handles.
    # Starting with the destination closed also exercises open returning fd 0 or 1.
    def redirect(path, mode, mask=0o022, close="", data=b"", status=0):
        script = f'ulimit -n 32; umask {mask:03o}; exec ./redirect "$@" {close}'
        return run("/bin/sh", "-ec", script, "test", path, mode, data=data, status=status)

    assert redirect(source, "read", data=b"discarded") == payload
    assert redirect("link", "read", close="0<&-") == payload
    assert redirect("missing", "read", status=2) == b""
    for mode, permissions in (("exe", 0o755), ("data", 0o666)):
        for mask, close in ((0o022, ""), (0o077, "1>&-")):
            dst = Path(f"{mode} output {mask}")
            assert redirect(dst, mode, mask, close, data=payload) == b""
            assert stat.S_IMODE(dst.stat().st_mode) == permissions & ~mask, dst
            assert dst.read_bytes() == payload
        for path in (source, "link", "dangling", "dir", "missing/child"):
            assert redirect(path, mode, data=b"overwrite", status=2) == b""
            assert source.read_bytes() == payload and not os.path.lexists("missing")
            assert os.readlink("link") == str(source) and os.readlink("dangling") == "missing"
    for mode in ("invalid", "large"):
        assert redirect("bad mode", mode, status=2) == b""
        assert not os.path.lexists("bad mode")


def main(compiler):
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        check_effects(compiler)
        check_imports(compiler)
        for name in ("stat", "redirect"):
            run(compiler, "build", HERE / f"{name}.oil", "-o", name)
            if DARWIN:
                subprocess.run(["/usr/bin/codesign", "--verify", "--strict", name],
                               check=True, timeout=30)
        source = Path("input λ")
        payload = bytes(range(256)) * 17 + b"\x00last"
        source.write_bytes(payload)
        check_info(source)
        check_redirect(source, payload)
    print("Verified sibling imports, diagnostics, file_info, effects and exclusive redirects")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
