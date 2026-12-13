"""Check the Linux preview using an independent encoder and real file failures."""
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

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BOOT = ROOT.parents[1]
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for arch, var in (("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")):
    if arch != HOST and os.environ.get(var):
        RUNNERS[arch] = [str(Path(os.environ[var]).resolve())]

DATA = bytes(range(256)) * 16
MAX = (1 << 64) - 1
ORIGINAL = [(0, b""), (42, DATA[:5]), (MAX, DATA)]
UPDATED = [(0, DATA[:1]), (1, DATA), (42, DATA[:3])]


def image(rows, version=1, suffix=b""):
    header = struct.pack("<4sIQ", b"OILK", version, len(rows))
    body = b"".join(struct.pack("<QQ", key, len(value)) + value for key, value in rows)
    data = header + body + suffix
    return data + struct.pack("<I", zlib.crc32(data))


def build(work, test, runners):
    images, programs = {}, {}
    sums = {Path(path).name: sha for sha, path in
            (entry.split() for entry in (BOOT / "SHA256SUMS").read_text().splitlines())}
    for arch, prefix in runners.items():
        seed = BOOT / "seeds" / f"oil-linux-{arch}"
        assert hashlib.sha256(seed.read_bytes()).hexdigest() == sums[seed.name]
        sources = [ROOT / "store.oil", test]
        compiler = [*prefix, seed]
        subprocess.run([*compiler, "check", "--json", "--checked", *sources],
                       check=True, timeout=60)
        for target in ("x64", "arm64"):
            binary = work / f"{test.stem}-{arch}-{target}"
            subprocess.run([*compiler, "build", "--checked", *sources, "-o", binary,
                            "--target", f"linux-{target}"], check=True, timeout=60)
            data = binary.read_bytes()
            assert images.setdefault(target, data) == data, (arch, target)
            if arch == target:
                programs[arch] = [*prefix, binary]
    return programs


def invoke(program, cwd, op, status=0, limit=None):
    def setup():
        os.umask(0o077)
        if limit is not None:
            if op == "fail":
                signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    p = subprocess.run([*program, op], cwd=cwd, capture_output=True,
                       timeout=30, preexec_fn=setup)
    assert p.returncode == status and not p.stdout, p
    if status >= 0:
        assert not p.stderr, p


def lifecycle(directory, writer, reader):
    directory.mkdir()
    target = directory / "test.kv"
    temp = directory / ".oil.tmp"
    old, new = image(ORIGINAL), image(UPDATED)
    invoke(writer, directory, "seed")
    assert target.read_bytes() == old and target.stat().st_mode & 0o777 == 0o600
    invoke(reader, directory, "original")

    # Exit before publication. The in-memory transaction vanishes.
    invoke(writer, directory, "before", status=75)
    assert target.read_bytes() == old and not temp.exists()
    invoke(reader, directory, "original")

    # Ignore SIGXFSZ once to exercise the regular I/O error + rollback path.
    invoke(writer, directory, "fail", limit=127)
    assert target.read_bytes() == old and not temp.exists()

    # Kill the writer at a partial header, a partial page, and a partial CRC.
    for limit in (3, 4096, len(new) - 1):
        invoke(writer, directory, "after", status=-signal.SIGXFSZ, limit=limit)
        assert target.read_bytes() == old and temp.read_bytes() == new[:limit]
        invoke(reader, directory, "original")
        assert not temp.exists()

    # An intact temporary stopped just before rename has no authority.
    temp.write_bytes(new)
    invoke(reader, directory, "original")
    assert not temp.exists() and target.read_bytes() == old

    # Exit after rename, without close. Reopening must expose the entire update.
    alias = directory.parent / (directory.name + "-alias")
    os.link(target, alias)
    invoke(reader, directory, "after", status=76)
    invoke(writer, directory, "updated")
    assert alias.read_bytes() == old and target.read_bytes() == new and not temp.exists()


def malformed(directory, program):
    directory.mkdir()
    target = directory / "test.kv"
    temp = directory / ".oil.tmp"
    temp.write_bytes(image(ORIGINAL))
    invoke(program, directory, "ambiguous")
    assert not target.exists()
    good = image(UPDATED)
    # Also re-checksum syntactically malformed input to reach structural checks.
    invalid = [
        b"", good[:19], good[:-1], good[:-1] + bytes([good[-1] ^ 1]),
        good[:128] + bytes([good[128] ^ 1]) + good[129:], image([], version=2),
        image([(2, b"a"), (2, b"b")]), image([(2, b"a"), (1, b"b")]),
        image([(1, DATA + b"!")]), image([(i, b"") for i in range(129)]),
        image([], suffix=b"garbage"), bytes(526357),
    ]
    for body in (
        good[:16],  # declared pages with no data
        good[:24] + struct.pack("<Q", MAX) + good[32:-4],
        good[:24] + struct.pack("<Q", 4096) + good[32:36],
    ):
        invalid.append(body + struct.pack("<I", zlib.crc32(body)))
    for data in invalid:
        target.write_bytes(data)
        invoke(program, directory, "corrupt")
        assert target.read_bytes() == data and temp.read_bytes() == image(ORIGINAL)
    target.unlink()
    target.symlink_to(temp)
    invoke(program, directory, "nonregular")
    assert target.is_symlink() and temp.read_bytes() == image(ORIGINAL)
    target.unlink()
    target.mkdir()
    invoke(program, directory, "nonregular")
    assert target.is_dir() and temp.exists()


def verify(work):
    programs = build(work, HERE / "store.oil", RUNNERS)
    examples = build(work, ROOT / "examples" / "counters.oil", RUNNERS)
    for arch, writer in programs.items():
        reader = next((p for k, p in programs.items() if k != arch), writer)
        lifecycle(work / arch, writer, reader)
        malformed(work / f"{arch}-invalid", writer)
        full = work / f"{arch}-capacity"
        full.mkdir()
        invoke(writer, full, "fill")
        assert (full / "test.kv").read_bytes() == image([(i, DATA) for i in range(128)])
        invoke(reader, full, "full")
        for count in (41, 42):
            process = subprocess.run(examples[arch], cwd=full, check=True,
                                     timeout=30, capture_output=True)
            assert process.stdout == f"{count}\n17\n".encode() and not process.stderr
        print(f"Verified checked Oil store on linux-{arch}")
    if len(programs) > 1:
        print("Verified byte-identical cross builds and both directions of restart")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable Python assertions")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp).resolve())
