"""Exercise real process exits, file publication failures and cross-target reopen."""
import hashlib
import os
import platform
import resource
import signal
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT.parents[1]
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for arch, var in (("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")):
    if arch != HOST and os.environ.get(var):
        RUNNERS[arch] = [str(Path(os.environ[var]).resolve())]


def build(work, source):
    images, programs = {}, {}
    sums = {path: sha for sha, path in
            (line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines())}
    inputs = ["--checked", ROOT.parent / "store/store.oil", ROOT / "jobs.oil", source]
    for host, runner in RUNNERS.items():
        seed = f"seeds/oil-linux-{host}"
        assert hashlib.sha256((BOOT / seed).read_bytes()).hexdigest() == sums[seed]
        compiler = [*runner, BOOT / seed]
        subprocess.run([*compiler, "check", "--json", *inputs], check=True, timeout=60)
        for target in ("x64", "arm64"):
            output = work / f"{source.stem}-{host}-{target}"
            subprocess.run([*compiler, "build", *inputs, "-o", output,
                            "--target", f"linux-{target}"], check=True, timeout=60)
            data = output.read_bytes()
            assert images.setdefault(target, data) == data
            if target == host:
                programs[host] = [*runner, output]
    return programs


def short_write():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (32, 32))


def invoke(cwd, program, *args, status=0, limit=False):
    p = subprocess.run([*program, *args], cwd=cwd, capture_output=True, timeout=20,
                       preexec_fn=short_write if limit else None)
    assert p.returncode == status and not p.stderr, p
    return p.stdout


def page(key, value):
    return struct.pack("<QQ", key, len(value)) + value


def image(serial, tick, rows, version=1):
    # Encode from scratch, including a valid store checksum for invalid jobs.
    header = struct.pack("<4sIQQ", b"OILJ", version, serial, tick)
    data = struct.pack("<4sIQ", b"OILK", 1, len(rows) + 1) + page(0, header)
    for key, *fields in rows:
        data += page(key, struct.pack(f"<{len(fields)}Q", *fields))
    return data + struct.pack("<I", zlib.crc32(data))


def exercise(cwd, writer, reader):
    cwd.mkdir()
    path = cwd / "test.kv"
    high = (1 << 64) - 1
    first = (1, 10, 1, 20, 0, 1, 0)
    last = (3, 0, 1, 20, 0, 1, 0)
    original = image(3, 10, [first, (2, high, 2, 15, 1, 3, 0), last])
    assert invoke(cwd, writer, "abandon", status=77) == b""
    assert path.read_bytes() == original
    assert invoke(cwd, reader, "fail", limit=True) == b""
    assert path.read_bytes() == original and not (cwd / ".oil.tmp").exists()
    assert invoke(cwd, reader, "recover") == b""
    assert path.read_bytes() == image(3, 16, [first, (2, high, 1, 21, 2, 3, 5), last])
    assert invoke(cwd, writer, "drain") == b""
    assert path.read_bytes() == image(3, 30, [
        (1, 10, 5, 30, 1, 1, 0), (2, high, 4, 22, 3, 3, 110), (3, 0, 3, 20, 1, 1, high)])
    assert invoke(cwd, reader, "cleanup") == b""
    assert path.read_bytes() == image(3, 30, [])
    assert invoke(cwd, writer, "bounds") == b""

    pending = [(i, 0, 1, 0, 0, 1, 0) for i in range(1, 129)]
    path.write_bytes(image(127, 0, pending[:-1]))
    assert invoke(cwd, writer, "full") == b""
    assert path.read_bytes() == image(128, 2, pending[1:])
    path.write_bytes(image(high // 2, 0, []))
    assert invoke(cwd, writer, "exhausted") == b""

    for data in [
        image(1, 0, [first], version=2), image(0, 0, [first]),
        image(1, 0, [first[:-1]]), image(1, 0, [(*first, 0)]),
        image(1, 0, [(1, 0, 6, 0, 1, 1, 0)]),  # unknown state
        image(1, 0, [(1, 0, 1, 0, 1, 1, 1)]),  # retry past the limit
        image(1, 0, [(1, 0, 2, 3, 0, 1, 0)]),  # unissued lease
        image(1, 0, [(1, 0, 3, 1, 1, 1, 0)]),  # completion in the future
    ]:
        path.write_bytes(data)
        assert invoke(cwd, writer, "bad") == b""
        assert path.read_bytes() == data


def verify(work):
    checks = build(work, ROOT / "tests/queue.oil")
    examples = build(work, ROOT / "examples/count.oil")
    for arch, program in checks.items():
        other = next((p for name, p in checks.items() if name != arch), program)
        cwd = work / arch
        exercise(cwd, program, other)
        example = examples[arch]
        assert invoke(cwd, example, "submit", "a") == b"queued 1\n"
        (cwd / "input.txt").write_bytes(b"banana\n")
        assert invoke(cwd, example, "work") == b"matches 3\n"
        assert invoke(cwd, example, "work") == b"idle\n"
        print(f"Verified checked Oil jobs, restart, expiry, retries and rollback on linux-{arch}")
    if len(checks) == 2:
        print("Both Linux seeds produced identical images per target and reopened each other's queues")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable Python assertions")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp).resolve())
