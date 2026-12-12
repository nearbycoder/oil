"""Exercise basename-only Linux file calls on native and emulated Oil seeds."""
import os
import platform
import stat
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = HERE.parents[1] / "seeds"


def check(command, root):
    def call(op, path, size=0, variant="", *, error=None, data=None):
        argv = [*command, op, path, str(size), variant]
        r = subprocess.run(argv, cwd=root, input=b"", capture_output=True, timeout=10, umask=0o027)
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
