"""Exercise basename-only Linux file calls on native and emulated Oil seeds."""
import json
import os
import platform
import resource
import signal
import stat
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = HERE.parents[1] / "seeds"


def descriptor_limit():
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))


def short_write():
    # Force an initial 127-byte write followed by EFBIG on the next call.
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (127, 127))


def check(command, root, *, cycle_timeout=10):
    def call(op, path, size=0, variant="", *, error=None, data=None, limited=False):
        argv = [*command, op, path, str(size), variant]
        r = subprocess.run(argv, cwd=root, input=b"", capture_output=True, timeout=cycle_timeout if op == "cycle" else 10,
                           umask=0o027, preexec_fn=short_write if limited else descriptor_limit)
        if error is not None:
            expected = f"err {error}\n".encode()
        elif op == "read":
            assert data is not None
            expected = f"{len(data)}\n".encode() + data
        else:
            expected = f"{0 if op == 'remove' else size}\n".encode()
        assert r.returncode == 0 and not r.stderr and r.stdout == expected, (
            argv, r.returncode, r.stderr, r.stdout[:120], expected[:120])

    raw = bytes(range(256)) * 33
    name = "file with space"
    path = root / name
    for op in ("read", "replace", "remove"):
        call(op, name, 8, error=2)
    for count in (0, 1, 127, 4095, 4096, 4097, 8192, 8207):
        call("new", name, count)
        assert path.read_bytes() == raw[:count]
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        call("new", name, 99, error=17)
        call("read", name, count, data=raw[:count])
        call("read", name, count + 1, data=raw[:count])
        if count:
            call("read", name, count - 1, error=27)
        call("replace", name, 3)
        assert path.read_bytes() == raw[:3]
        call("replace", name, count)
        assert path.read_bytes() == raw[:count]
        call("remove", name)
        assert not path.exists()
    for component in ("a", "a.b", ".x", "...", "ñ", "x" * 255, ".oil.tmp", ".oil.tm2"):
        call("new", component, 8)
        call("read", component, 8, data=raw[:8])
        call("replace", component, 3)
        call("remove", component)
    call("new", name, 0, "last")
    call("replace", name, 3)
    call("read", name, 3, "overlap", data=raw[:3])
    call("read", name, 3, "trailing", data=raw[:3])
    call("remove", name, 0, "last")
    call("new", "abc", 8, "overlap")
    assert (root / "abc").read_bytes() == b"abc\0" + raw[4:8]
    call("remove", "abc")
    assert not list(root.iterdir())
    check_bounds(call, root)
    check_types(call, root)
    check_updates(call, root)
    call("cycle", "lifetime", 128)
    # The input overlaps the filename as well as the destination. The
    # component must be copied to separate storage before any writes.
    size = 4194304
    call("new", "abc", size)
    data = b"abc\0" + (bytes(range(256)) * 16384)[4:]
    assert (root / "abc").read_bytes() == data
    call("read", "abc", size, data=data)
    call("remove", "abc")
    assert not list(root.iterdir())


def check_bounds(call, root):
    outside = root.parent / (root.name + "-canary")
    outside.write_bytes(b"unchanged")
    canary = root / "a"
    canary.write_bytes(b"original")
    for op in ("new", "read", "replace", "remove"):
        for name in ("", ".", "..", "sub/name", "a/", "../" + outside.name):
            call(op, name, 3, error=22)
        for variant in ("badpath", "badbyte", "unterminated"):
            call(op, "a", 3, variant, error=22)
        call(op, "x" * 256, 3, error=36)
    for op in ("new", "read", "replace"):
        filename = "absent" if op == "new" else "a"
        for variant in ("badstart", "badcount", "past"):
            call(op, filename, 1, variant, error=22)
        call(op, filename, 0, "past", error=22)
        call(op, filename, 4194305, error=22)
    assert outside.read_bytes() == b"unchanged"
    assert canary.read_bytes() == b"original"
    assert list(root.iterdir()) == [canary]
    canary.unlink()
    outside.unlink()


def check_types(call, root):
    regular = root / "source"
    regular.write_bytes(b"untouched")
    (root / "linked").symlink_to("source")
    (root / "missing-link").symlink_to("missing")
    (root / "dir").mkdir()
    os.mkfifo(root / "pipe")
    for name in ("linked", "missing-link", "dir", "pipe"):
        for op in ("read", "replace", "remove"):
            call(op, name, 8, error=22)
        call("new", name, 8, error=17)
    assert (root / "linked").readlink() == Path("source")
    assert (root / "missing-link").readlink() == Path("missing")
    assert stat.S_ISFIFO((root / "pipe").stat().st_mode)
    for name in ("linked", "missing-link", "pipe"):
        (root / name).unlink()
    (root / "dir").rmdir()
    assert regular.read_bytes() == b"untouched"
    regular.unlink()


def check_updates(call, root):
    target = root / "state"
    link = root / "archive"
    pending = root / ".oil.tmp"
    secondary = root / ".oil.tm2"
    old = b"original"
    target.write_bytes(old)
    link.hardlink_to(target)
    inode = target.stat().st_ino
    call("new", "partial", 5000, error=27, limited=True)
    call("replace", target.name, 5000, error=27, limited=True)
    assert set(root.iterdir()) == {target, link}
    assert target.stat().st_ino == inode and target.read_bytes() == old

    # An existing regular file, symlink or directory at the exclusive
    # temporary name must survive every attempted update.
    pending.write_bytes(b"pending")
    call("replace", target.name, 5000, error=17)
    assert pending.read_bytes() == b"pending"
    secondary.write_bytes(b"second")
    call("replace", pending.name, 5000, error=17)
    assert pending.read_bytes() == b"pending" and secondary.read_bytes() == b"second"
    secondary.unlink()
    call("replace", pending.name, 5000, error=27, limited=True)
    assert not secondary.exists() and pending.read_bytes() == b"pending"
    pending.unlink()
    pending.symlink_to("archive")
    call("replace", target.name, 5000, error=17)
    assert pending.is_symlink() and pending.readlink() == Path("archive")
    pending.unlink()
    pending.mkdir()
    call("replace", target.name, 5000, error=17)
    pending.rmdir()
    assert target.stat().st_ino == inode and target.read_bytes() == old

    # Successful replacement installs a fresh inode. Existing hard links
    # and descriptors opened before the rename still see the old bytes.
    with target.open("rb") as previous:
        call("replace", target.name, 127, limited=True)
        assert previous.read() == old
    assert target.stat().st_ino != inode and target.read_bytes() == bytes(range(127))
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert link.stat().st_ino == inode and link.read_bytes() == old
    assert set(root.iterdir()) == {target, link}
    call("remove", target.name)
    assert link.read_bytes() == old
    call("remove", link.name)


def check_api(compiler, folder):
    source = folder / "bad.oil"

    def reject(effects, expr, why):
        source.write_text(f"fn main()->unit needs{{{effects}}}{{let r={expr};}}")
        r = subprocess.run([*compiler, "check", "--json", source],
                           capture_output=True, timeout=10)
        assert r.returncode == 2, (source.read_text(), r)
        issue = json.loads(r.stdout)["diagnostics"][0]
        assert issue["message"] == why, (source.read_text(), issue)

    for name in ("file_read_at", "file_write_new_at", "file_replace_at", "file_remove_at"):
        extra = "" if name == "file_remove_at" else ",256,8"
        for missing in ("native", "fs"):
            reject(missing, f"{name}(0{extra})", "missing effect")
        reject("native,fs", f'{name}("file"{extra})', "invalid arguments")
        reject("native,fs", f"{name}(0{extra},1)", "invalid arguments")


def verify():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    guest = "arm64" if host == "x64" else "x64"
    emulator = os.environ.get("QEMU_AARCH64" if guest == "arm64" else "QEMU_X86_64")
    runners = {host: []}
    if emulator:
        runners[guest] = [emulator]
    images = {}
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        for arch, runner in runners.items():
            compiler = [*runner, SEEDS / f"oil-linux-{arch}"]
            check_api(compiler, folder)
            for target in ("x64", "arm64"):
                exe = folder / f"{arch}-{target}"
                subprocess.run([*compiler, "build", HERE / "probe.oil", "-o", exe,
                                "--target", f"linux-{target}"], check=True, timeout=20)
                image = exe.read_bytes()
                assert images.setdefault(target, image) == image
                if arch == target:
                    root = folder / arch
                    root.mkdir(mode=0o700)
                    check([*runner, exe], root)
                    print(f"Verified component file I/O on linux-{arch}")


if __name__ == "__main__":
    verify()
