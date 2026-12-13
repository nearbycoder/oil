"""Check the Linux preview using an independent encoder and real file failures."""
import fcntl
import hashlib
import json
import os
import platform
import random
import resource
import select
import signal
import struct
import subprocess
import tempfile
import zlib
from contextlib import contextmanager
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


def diagnostics(work, compiler):
    for name in ("dir_lock", "dir_unlock"):
        for effect, call, message in [
            ("native", f"let held = {name}();", "missing effect"),
            ("fs", f"let held = {name}(0);", "invalid arguments"),
            ("fs", f"{name}();", "discarded result"),
        ]:
            bad = work / "bad.oil"
            bad.write_text(f"fn main() -> unit needs {{ {effect} }} {{ {call} }}")
            p = subprocess.run([*compiler, "check", "--json", "--checked", bad],
                               capture_output=True, timeout=10)
            assert p.returncode == 2, p
            assert message in json.loads(p.stdout)["diagnostics"][0]["message"], p


def build(work, test, runners, indexed=False):
    images, programs = {}, {}
    sums = {Path(path).name: sha for sha, path in
            (entry.split() for entry in (BOOT / "SHA256SUMS").read_text().splitlines())}
    for arch, prefix in runners.items():
        seed = BOOT / "seeds" / f"oil-linux-{arch}"
        assert hashlib.sha256(seed.read_bytes()).hexdigest() == sums[seed.name]
        sources = [ROOT / "store.oil"]
        if indexed:
            sources.append(ROOT / "index.oil")
        sources.append(test)
        compiler = [*prefix, seed]
        if test == HERE / "store.oil":
            diagnostics(work, compiler)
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


def invoke(program, cwd, op, status=0, limit=None, extra=()):
    def setup():
        os.umask(0o077)
        if op == "busy":
            # Force the lock fd to move above stderr. Repeated failed opens
            # must close both the low fd and its private duplicate.
            os.close(0)
            resource.setrlimit(resource.RLIMIT_NOFILE, (12, 12))
        if limit is not None:
            if op == "fail":
                signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    p = subprocess.run([*program, op, *extra], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                       timeout=30, preexec_fn=setup)
    assert p.returncode == status and not p.stdout, p
    if status >= 0:
        assert not p.stderr, p


def creation(directory, writer, reader):
    directory.mkdir()
    target = directory / "test.kv"
    marker = directory / ".oil.init"
    empty = image([])
    name = b"test.kv\0"
    # Kill at the marker, header and checksum. Continue in a fresh process.
    for limit in (0, 3, len(name), 16, len(empty) - 1):
        invoke(writer, directory, "empty", status=-signal.SIGXFSZ, limit=limit)
        assert marker.read_bytes() == name[:limit]
        if limit < len(name):
            assert not target.exists()
        else:
            assert target.read_bytes() == empty[:limit]
        invoke(reader, directory, "empty")
        assert target.read_bytes() == empty and not marker.exists()
        target.unlink()

    # Interrupt after the full write but before marker removal.
    marker.write_bytes(name)
    target.write_bytes(empty)
    inode = target.stat().st_ino
    invoke(reader, directory, "empty")
    assert target.stat().st_ino == inode and not marker.exists()
    for tag, data, error in (
        (b"other\0", empty[:11], "ambiguous"),
        (name[:-1], empty[:11], "corrupt"),
        (name, b"X" + empty[1:11], "corrupt"),
        (name, image(ORIGINAL), "ambiguous"),
    ):
        marker.write_bytes(tag)
        target.write_bytes(data)
        invoke(reader, directory, error)
        assert marker.read_bytes() == tag and target.read_bytes() == data
    marker.unlink()
    target.write_bytes(empty[:11])
    invoke(reader, directory, "corrupt")
    assert target.read_bytes() == empty[:11]


def expect_line(process, value):
    assert select.select([process.stdout], [], [], 10)[0], value
    assert process.stdout.readline() == value + b"\n", value


def exclusion(directory, writer, reader):
    directory.mkdir()
    target = directory / "test.kv"
    temp = directory / ".oil.tmp"
    alias = directory.with_name(directory.name + "-alias")
    alias.symlink_to(directory)
    invoke(writer, directory, "seed")
    old = image(ORIGINAL)
    partial = image(UPDATED)[:127]
    other = directory / "independent"
    other.mkdir()
    fd = os.open(directory, os.O_DIRECTORY)

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        invoke(writer, directory, "busy")
        fcntl.flock(fd, fcntl.LOCK_UN)
        for mode in ("hold", "kill"):
            with subprocess.Popen([*writer, mode], cwd=directory, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                try:
                    expect_line(child, b"held")
                    # A contender must never discard the owner's temporary.
                    temp.write_bytes(partial)
                    invoke(reader, alias, "busy")
                    assert temp.read_bytes() == partial and target.read_bytes() == old
                    assert not (directory / "another").exists()
                    invoke(reader, other, "empty")
                    if mode == "hold":
                        child.stdin.write(b"\x01")
                        child.stdin.flush()
                        expect_line(child, b"closed")
                        invoke(reader, directory, "original")
                        assert child.communicate(b"\x01", timeout=10) == (b"", b"")
                        assert child.returncode == 0
                    else:
                        child.kill()
                        assert child.wait(timeout=10) == -signal.SIGKILL
                        invoke(reader, directory, "original")
                    assert not temp.exists() and target.read_bytes() == old
                finally:
                    if child.poll() is None:
                        child.kill()
    finally:
        os.close(fd)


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
        b"", good[:19], good[:-1],
        good[:128] + bytes([good[128] ^ 1]) + good[129:], image([], version=2),
        image([(2, b"a"), (2, b"b")]), image([(2, b"a"), (1, b"b")]),
        image([(1, DATA + b"!")]), image([(i, b"") for i in range(129)]),
        image([], suffix=b"garbage"), bytes(526357),
    ]
    # Damage each byte of the little-endian checksum independently.
    for index in range(len(good) - 4, len(good)):
        invalid.append(good[:index] + bytes([good[index] ^ 1]) + good[index + 1:])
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


def pair(a, b):
    return struct.pack("<xQQ", a, b)


OLD = [(0, pair(8, MAX)), (2, b"\0"), (42, pair(8, 0)), (MAX, pair(MAX, 8))]
NEW = [(0, pair(0, 9)), (1, pair(MAX, 0)), (2, pair(1, 9)), (MAX, b"\0")]


@contextmanager
def paused(program, cwd, mode, ready):
    with subprocess.Popen([*program, mode], cwd=cwd, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            expect_line(process, ready)
            yield process
        finally:
            if process.poll() is None:
                process.kill()


def resume(process):
    process.stdin.write(b"\x01")
    process.stdin.flush()


def finished(process):
    out, err = process.communicate(timeout=45)
    assert (process.returncode, out, err) == (0, b"", b""), (process.args, out, err)


def snapshots(directory, writer, reader, legacy):
    directory.mkdir()
    target = directory / "test.kv"
    alias = directory.with_name(directory.name + "-alias")
    alias.symlink_to(directory)
    invoke(reader, directory, "missing")
    assert not list(directory.iterdir())
    invoke(writer, directory, "seed")
    assert target.read_bytes() == image(OLD, 2)
    invoke(reader, directory, "validate")
    invoke(legacy, directory, "corrupt")  # no implicit downgrade
    # An uncommitted writer may die after changing both indexed fields.
    with paused(writer, directory, "hold", b"writing") as owner:
        invoke(reader, directory, "old")
        owner.kill()
        assert owner.wait(timeout=10) == -signal.SIGKILL
    invoke(reader, directory, "old")
    assert target.read_bytes() == image(OLD, 2)
    with paused(writer, directory, "hold", b"writing") as owner:
        # Two simultaneously active snapshots, one reached via a directory alias.
        with paused(reader, alias, "read", b"reading") as one, \
                paused(writer, directory, "read", b"reading") as two:
            invoke(legacy, directory, "busy")
            assert target.read_bytes() == image(OLD, 2)
            resume(owner)
            expect_line(owner, b"published")
            assert target.read_bytes() == image(NEW, 2)
            invoke(reader, directory, "new")
            invoke(legacy, alias, "busy")
            for child in (one, two):
                resume(child)
                finished(child)  # retains OLD until close, then sees NEW
        owner.kill()
        assert owner.wait(timeout=10) == -signal.SIGKILL
    invoke(reader, directory, "new")
    assert target.read_bytes() == image(NEW, 2)

    def generation(n):
        return image([(i, struct.pack("<QQ224x", i, n)) for i in range(512)], 2)

    target.write_bytes(generation(0))
    with paused(writer, directory, "churn", b"ready") as owner, \
            paused(reader, alias, "watch", b"watching") as observer:
        resume(owner)
        resume(observer)
        finished(owner)
        finished(observer)
    assert target.read_bytes() == generation(24)


def recovery(directory, writer, reader, legacy):
    directory.mkdir()
    target = directory / "test.kv"
    temp = directory / ".oil.tmp"
    marker = directory / ".oil.init"
    tag = b"/test.kv\0"
    empty = image([], 2)
    # A 255-byte table name needs the entire 257-byte tagged marker.
    name = "x" * 255
    invoke(writer, directory, "name", extra=(name + "x",))
    assert not list(directory.iterdir())
    invoke(writer, directory, "name", status=-signal.SIGXFSZ, limit=256, extra=(name,))
    assert marker.read_bytes() == b"/" + name.encode() and not (directory / name).exists()
    marker.write_bytes(b"/" + name.encode() + b"\0")
    (directory / name).write_bytes(empty[:16])
    invoke(reader, directory, "name", extra=(name,))
    assert (directory / name).read_bytes() == empty and not marker.exists()
    (directory / name).unlink()
    for limit in (1, 4, len(tag), 19):
        invoke(writer, directory, "empty", status=-signal.SIGXFSZ, limit=limit)
        invoke(reader, directory, "init")
        invoke(legacy, directory, "ambiguous")  # the v1 writer cannot claim this marker
        assert marker.read_bytes() == tag[:limit]
        if limit < len(tag):
            assert not target.exists()
        else:
            assert target.read_bytes() == empty[:limit]
        invoke(reader, directory, "empty")
        assert target.read_bytes() == empty and not marker.exists()
        target.unlink()
    marker.write_bytes(tag)
    target.write_bytes(empty)
    invoke(reader, directory, "init")
    assert marker.read_bytes() == tag and target.read_bytes() == empty
    invoke(writer, directory, "seed")
    old, new = image(OLD, 2), image(NEW, 2)
    invoke(writer, directory, "fail", limit=27)
    assert target.read_bytes() == old and not temp.exists()
    for limit in (3, 27, len(new) - 1):
        invoke(writer, directory, "publish", status=-signal.SIGXFSZ, limit=limit)
        invoke(reader, directory, "old")
        assert target.read_bytes() == old and temp.read_bytes() == new[:limit]
        invoke(reader, directory, "validate")
        assert not temp.exists() and target.read_bytes() == old
    temp.write_bytes(new)
    invoke(reader, directory, "old")
    assert temp.read_bytes() == new and target.read_bytes() == old
    for data in (b"", new[:19], new[:-1], new[:-1] + bytes([new[-1] ^ 1]),
                 image(OLD, 3), image(NEW[::-1], 2), image([(0, DATA + b"!")], 2),
                 image([(i, b"") for i in range(4097)], 2), bytes(526357)):
        target.write_bytes(data)
        invoke(reader, directory, "bad")
        invoke(writer, directory, "wrong")
        assert target.read_bytes() == data and temp.read_bytes() == new
    target.unlink()
    target.symlink_to(temp)
    invoke(reader, directory, "invalid")
    assert target.is_symlink() and temp.read_bytes() == new


def probe(program, directory, rows, version=2):
    # Compare complete query results, including tie order and skipped short rows.
    columns = [[(key, key) for key, _ in rows]]
    for offset in (0, 8, 3, 4088):
        columns.append(sorted((struct.unpack_from("<Q", value, offset)[0], key)
                              for key, value in rows if len(value) >= offset + 8))
    expected = [len(c) for c in columns[1:]]
    for column in columns:
        for lo, hi in ((0, MAX), (0, 0), (MAX, MAX), (3, 6), (1 << 63, MAX)):
            keys = [key for value, key in column if lo <= value <= hi]
            expected.extend([len(keys), *keys])
    process = subprocess.run([*program, "probe"], cwd=directory, capture_output=True,
                             timeout=30, check=True)
    assert not process.stderr and process.stdout == b"".join(f"{n}\n".encode() for n in expected)
    assert (directory / "test.kv").read_bytes() == image(rows, version)


def indexes(directory, writer, reader):
    directory.mkdir()
    target = directory / "test.kv"
    invoke(writer, directory, "capacity")
    rows = [(i, struct.pack("<QQ", i % 32, MAX - i) + bytes(2144 if i == 17 else 96))
            for i in range(4096)]
    assert target.stat().st_size == 526356
    probe(reader, directory, rows)
    target.unlink()
    invoke(writer, directory, "mixed")
    model = {}
    for i in range(1024):
        key = (i * 73 + 9) % 512
        model[key] = DATA[:(i // 512 * 67 + i * 37) % 256]
        if i >= 512 and i % 8 == 0:
            del model[key]
    probe(reader, directory, sorted(model.items()))
    rng = random.Random(407)
    special = [0, MAX, 3, 4, 5, 6, 1 << 63]
    for count, version in ((0, 2), (1, 1), (128, 1), (1973, 2)):
        keys = sorted([*special, *(rng.getrandbits(64) for _ in range(count))][:count])
        rows = []
        for i, key in enumerate(keys):
            n = 4096 if i < 8 else rng.randrange(64)
            a, b = rng.choice(special), rng.getrandbits(64)
            value = struct.pack("<QQ", a, b) + bytes(rng.randrange(256) for _ in range(max(0, n - 16)))
            rows.append((key, value[:n]))
        target.write_bytes(image(rows, version))
        probe(reader, directory, rows, version)
        if version == 1:
            invoke(writer, directory, "wrong")
            assert target.read_bytes() == image(rows, 1)


def parcels(directory, writer, reader):
    directory.mkdir()
    rows = [(i + 1, struct.pack("<QQQ", 480 + i * 37 % 480, 1 + i % 32,
                                100 + i * 71 % 4901)) for i in range(4096)]
    invoke(writer, directory, "load")
    assert (directory / "parcels.kv").read_bytes() == image(rows, 2)
    process = subprocess.run(reader, cwd=directory, timeout=30, check=True, capture_output=True)
    assert process.stdout == b"45\n105522\n128\n" and not process.stderr, process


def verify(work):
    programs = build(work, HERE / "store.oil", RUNNERS)
    examples = build(work, ROOT / "examples" / "counters.oil", RUNNERS)
    tables = build(work, HERE / "table.oil", RUNNERS, indexed=True)
    reports = build(work, ROOT / "examples" / "parcels.oil", RUNNERS, indexed=True)
    for arch, writer in programs.items():
        reader = next((p for k, p in programs.items() if k != arch), writer)
        creation(work / f"{arch}-create", writer, reader)
        exclusion(work / f"{arch}-lock", writer, reader)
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
        other = next((k for k in tables if k != arch), arch)
        snapshots(work / f"{arch}-snapshots", tables[arch], tables[other], reader)
        recovery(work / f"{arch}-table-recovery", tables[arch], tables[other], reader)
        indexes(work / f"{arch}-indexes", tables[arch], tables[other])
        parcels(work / f"{arch}-parcels", reports[arch], reports[other])
        print(f"Verified checked Oil store, snapshots, tables and indexes on linux-{arch}")
    if len(programs) > 1:
        print("Verified byte-identical cross builds and both directions of restart")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable Python assertions")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp).resolve())
