"""Exercise private-directory note persistence with fresh Oil processes."""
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
MODULE = HERE.parent / "storage.oil"
MAX_ID = 2**64 - 1
BODY = bytes(range(256)) * 256


def record(note_id):
    return f"note-{note_id}.bin"


def limits():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))


def file_limit():
    limits()
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (127, 127))


def invoke(command, cwd, operation):
    result = subprocess.run([*command, operation], cwd=cwd, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=30,
                            preexec_fn=file_limit if operation.startswith("failed-") else limits)
    assert (result.returncode, result.stdout, result.stderr) == (
        0, operation.encode() + b"\n", b""), result


def files(directory):
    bodies = {}
    for path in directory.iterdir():
        metadata = path.lstat()
        assert stat.S_ISREG(metadata.st_mode), path
        assert stat.S_IMODE(metadata.st_mode) == 0o600, path
        bodies[path.name] = path.read_bytes()
    return bodies


def lifecycle(command, directory, other=None):
    directory.mkdir(mode=0o700)
    expected = {record(n): bytes((n, 0, 255)) for n in range(1, 161)}
    expected.update({record(MAX_ID): BODY, record(2**63): b"", record(2**32 + 1): b"\xff"})
    invoke(command, directory, "create")
    assert files(directory) == expected
    # Every call starts a new process in the same data directory. When the
    # emulator is enabled, switch architecture between the write and read.
    reader = other or command
    invoke(reader, directory, "load")
    invoke(reader, directory, "bounds")
    assert files(directory) == expected

    # A write capped at 127 bytes must not publish a truncated update.
    invoke(command, directory, "failed-create")
    assert files(directory) == expected
    invoke(command, directory, "failed-update")
    assert files(directory) == expected

    # Hold a link to the previous inode outside the data directory. Atomic
    # replacement must leave its bytes alone even after the new file is deleted.
    alias = directory.parent / (directory.name + "-old")
    alias.hardlink_to(directory / record(1))
    invoke(reader, directory, "update")
    assert alias.read_bytes() == expected[record(1)]
    expected.update({record(MAX_ID): b"\xff\0\t", record(1): BODY,
                     record(2): b"", record(2**63): b"*"})
    assert files(directory) == expected
    invoke(command, directory, "delete")
    invoke(reader, directory, "absent")
    assert files(directory) == {}
    assert alias.read_bytes() == b"\x01\0\xff"


def invalid_files(command, directory):
    directory.mkdir(mode=0o700)
    outside = directory.parent / (directory.name + "-outside")
    outside.write_bytes(b"private")
    absent = directory.parent / (directory.name + "-missing")
    too_large, link, dangling, folder, fifo = (directory / record(i) for i in range(400, 405))
    too_large.write_bytes(BODY + b"!")
    link.symlink_to(outside)
    dangling.symlink_to(absent)
    folder.mkdir()
    os.mkfifo(fifo)
    before = {p.name: p.lstat().st_ino for p in directory.iterdir()}
    invoke(command, directory, "bad-files")
    assert {p.name: p.lstat().st_ino for p in directory.iterdir()} == before
    assert too_large.read_bytes() == BODY + b"!"
    assert outside.read_bytes() == b"private" and not absent.exists()
    assert link.is_symlink() and dangling.is_symlink() and folder.is_dir() and fifo.is_fifo()


def verify_effects(compiler, directory):
    test = directory / "contract.oil"
    for effects, call, expected in [
        ("native", "notes_create(1, 0, 1)", b"missing effect"),
        ("fs", "notes_load(1, 0, 1)", b"missing effect"),
        ("native", "notes_update(1, 0, 1)", b"missing effect"),
        ("fs", "notes_delete(1)", b"missing effect"),
        ("native, fs", 'notes_load("path", 0, 1)', b"invalid arguments"),
    ]:
        test.write_text(f"fn main() -> unit needs {{ {effects} }} {{ let outcome = {call}; }}\n")
        result = subprocess.run([*compiler, "check", MODULE, test],
                                capture_output=True, timeout=15)
        assert result.returncode == 2 and expected in result.stderr, result


def main():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    guest, variable = ("arm64", "QEMU_AARCH64") if host == "x64" else ("x64", "QEMU_X86_64")
    runners = {host: []}
    if os.environ.get(variable):
        runners[guest] = [str(Path(os.environ[variable]).resolve())]
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        images = {}
        programs = {}
        for arch, runner in runners.items():
            compiler = [*runner, BOOT / "seeds" / f"oil-linux-{arch}"]
            verify_effects(compiler, base)
            for target in (host, guest):
                exe = base / f"notes-{arch}-{target}"
                subprocess.run([*compiler, "build", MODULE, HERE / "test.oil", "-o", exe,
                                "--target", f"linux-{target}"], check=True, timeout=30)
                binary = exe.read_bytes()
                assert images.setdefault(target, binary) == binary, (arch, target)
                if arch == target:
                    programs[arch] = [*runner, exe]
        for arch, cmd in programs.items():
            lifecycle(cmd, base / arch)
            invoke(cmd, base / arch, "sizes")
            assert files(base / arch) == {}
            invalid_files(cmd, base / (arch + "-invalid"))
            print(f"Verified persistent binary note storage on linux-{arch}")
        if guest in programs:
            lifecycle(programs[host], base / "mixed", programs[guest])
            print("Verified cross-architecture restarts and byte-identical compiler outputs")


if __name__ == "__main__":
    main()
