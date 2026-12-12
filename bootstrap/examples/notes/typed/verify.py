"""Build from current Oil source and check both live and reopened notebooks."""
import os
import platform
import resource
import signal
import stat
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[2]
HIGH = 2**64 - 1
BODY = bytes(range(256)) * 256


def build(base, host, guest, runners):
    # The checked-in seed can compile the compiler. The examples use the
    # resulting stage so record updates work before the next seed refresh.
    seed = BOOT / "seeds" / f"oil-linux-{host}"
    images = {}
    programs = {}
    for arch, runner in runners.items():
        stage = base / f"oil-{arch}"
        subprocess.run([seed, "build", BOOT / "oil.oil", "-o", stage, "--target", f"linux-{arch}"],
                       check=True, timeout=30)
        for entry in ("main", "session"):
            sources = [HERE.parent / "storage.oil", HERE / "store.oil", HERE / f"{entry}.oil"]
            for target in (host, guest):
                exe = base / f"{entry}-{arch}-{target}"
                subprocess.run([*runner, stage, "build", *sources, "-o", exe, "--target",
                                f"linux-{target}"], check=True, timeout=30)
                image = exe.read_bytes()
                assert images.setdefault((entry, target), image) == image, (entry, arch, target)
                if arch == target:
                    programs[arch, entry] = [*runner, exe]
    return programs


def short_write():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (127, 127))


def run(command, cwd, *args, body=b"", out=b"", status=0, error="", limited=False):
    got = subprocess.run([*command, *map(str, args)], cwd=cwd, input=body, capture_output=True,
                         timeout=10, preexec_fn=short_write if limited else None)
    assert (got.returncode, got.stdout, got.stderr) == (status, out, error.encode()), (
        got.args, got.returncode, got.stdout[:100], got.stderr)


def path(cwd, key):
    return cwd / f"note-{key}.bin"


def check_files(cwd, expected):
    assert set(cwd.iterdir()) == {path(cwd, key) for key in expected}
    for key, data in expected.items():
        note = path(cwd, key)
        mode = note.lstat().st_mode
        assert stat.S_ISREG(mode) and stat.S_IMODE(mode) == 0o600, note
        assert note.read_bytes() == data, note


def lifecycle(cli, cwd):
    cwd.mkdir(mode=0o700)
    run(cli, cwd, "stats", out=b"0 0\n")
    for args in [(), ("create",), ("stats", "1"), ("unknown", "1"), ("get", "1", "2")]:
        run(cli, cwd, *args, status=2, error="usage: notes stats | (create|get|update|delete) ID\n")
    for key, at in [("", 0), ("0", 0), ("01", 0), ("-1", 0), ("1/", 1), ("2 3", 1),
                    (HIGH + 1, 19), ("9" * 21, 20)]:
        run(cli, cwd, "create", key, body=b"?", status=1, error=f"invalid ID at byte {at}\n")
    for op in ("get", "update", "delete"):
        run(cli, cwd, op, HIGH, status=1, error=f"missing ID {HIGH}\n")
    for data in (b"", BODY + b"!", BODY * 2):
        run(cli, cwd, "create", HIGH, body=data, status=1,
            error=f"bad body length {min(len(data), 65537)}\n")
    run(cli, cwd, "create", HIGH, body=BODY, limited=True, status=2, error="I/O errno 27\n")
    check_files(cwd, {})

    run(cli, cwd, "create", HIGH, body=b"\0\xffa", out=b"1 3\n")
    for data in (b"", b"other"):
        run(cli, cwd, "create", HIGH, body=data, status=1, error=f"duplicate ID {HIGH}\n")
    run(cli, cwd, "update", HIGH, body=b"", status=1, error="bad body length 0\n")
    run(cli, cwd, "update", HIGH, body=BODY, limited=True, status=2, error="I/O errno 27\n")
    check_files(cwd, {HIGH: b"\0\xffa"})
    run(cli, cwd, "get", HIGH, out=b"\0\xffa")
    run(cli, cwd, "update", HIGH, body=BODY, out=b"1 65536\n")
    run(cli, cwd, "get", HIGH, out=BODY)
    check_files(cwd, {HIGH: BODY})
    run(cli, cwd, "delete", HIGH, out=b"0 0\n")
    run(cli, cwd, "stats", out=b"0 0\n")
    check_files(cwd, {})


def capacity(cli, cwd):
    cwd.mkdir(mode=0o700)
    # 64 twenty-digit IDs fill the directory buffer exactly.
    expected = {}
    for i in range(64):
        expected[HIGH - i] = bytes([i])
        run(cli, cwd, "create", HIGH - i, body=expected[HIGH - i], out=f"{i + 1} {i + 1}\n".encode())
    run(cli, cwd, "stats", out=b"64 64\n")
    run(cli, cwd, "create", HIGH, body=b"x", status=1, error=f"duplicate ID {HIGH}\n")
    run(cli, cwd, "create", 1, body=b"x", status=1, error="note limit 64\n")
    run(cli, cwd, "update", HIGH, body=b"ok", out=b"64 65\n")
    expected[HIGH] = b"ok"
    check_files(cwd, expected)
    run(cli, cwd, "delete", HIGH - 1, out=b"63 64\n")
    del expected[HIGH - 1]
    run(cli, cwd, "create", 1, body=b"x", out=b"64 65\n")
    expected[1] = b"x"
    check_files(cwd, expected)
    # Reject both kinds of overflow on open, with and without room to
    # read the extra directory entry into the listing buffer.
    path(cwd, HIGH - 1).write_bytes(b"extra")
    run(cli, cwd, "stats", status=1, error="note limit 64\n")
    for i in range(2, 5):
        path(cwd, HIGH - i).rename(path(cwd, i))
    run(cli, cwd, "stats", status=1, error="note limit 64\n")


def invalid(cli, cwd):
    cwd.mkdir(mode=0o700)
    for name in ("stray", "note-0.bin", "note-01.bin", "note-2.txt", "junk-1.bin", f"note-{HIGH + 1}.bin"):
        entry = cwd / name
        entry.write_bytes(b"keep")
        run(cli, cwd, "create", 9, body=b"?", status=2, error="invalid store at ID 0\n")
        assert entry.read_bytes() == b"keep" and not path(cwd, 9).exists()
        entry.unlink()
    bad = path(cwd, 5)
    for data in (b"", BODY + b"!"):
        bad.write_bytes(data)
        run(cli, cwd, "update", 5, body=b"?", status=2, error="invalid store at ID 5\n")
        assert bad.read_bytes() == data
        bad.unlink()
    outside = cwd.parent / "outside"
    outside.write_bytes(b"private")
    bad.symlink_to(outside)
    run(cli, cwd, "delete", 5, status=2, error="invalid store at ID 5\n")
    assert bad.is_symlink() and outside.read_bytes() == b"private"
    bad.unlink()
    os.mkfifo(bad)
    run(cli, cwd, "get", 5, status=2, error="invalid store at ID 5\n")
    assert bad.is_fifo()


def main():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    guest, variable = ("arm64", "QEMU_AARCH64") if host == "x64" else ("x64", "QEMU_X86_64")
    runners = {host: []}
    if os.environ.get(variable):
        runners[guest] = [Path(os.environ[variable]).resolve()]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        programs = build(base, host, guest, runners)
        for arch in runners:
            root = base / arch
            root.mkdir()
            cli = programs[arch, "main"]
            lifecycle(cli, root / "lifecycle")
            capacity(cli, root / "capacity")
            invalid(cli, root / "invalid")
            data = root / "session"
            data.mkdir()
            run(programs[arch, "session"], data, out=b"session passed\n")
            check_files(data, {7: b"\xff\0", HIGH: b"\0"})
            other = guest if arch == host and guest in runners else host
            reader = programs[other, "main"]
            run(reader, data, "stats", out=b"2 3\n")
            run(reader, data, "get", HIGH, out=b"\0")
            run(reader, data, "update", 7, body=BODY, out=b"2 65537\n")
            run(cli, data, "get", 7, out=BODY)
            print(f"Verified typed notebook sessions, CLI, capacity and failure handling on linux-{arch}")
        if guest in runners:
            print("Verified restarts in both directions and identical builds from both staged compilers")


if __name__ == "__main__":
    main()
