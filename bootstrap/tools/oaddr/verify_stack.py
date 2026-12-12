"""Batch, JSON and exact-build checks, using the independent range decoders."""
from hashlib import sha256
import json
import os
from struct import pack_into, unpack_from
import sys


MASK = (1 << 64) - 1


def source_options(paths):
    return [arg for path in paths for arg in ("--source", path)]


def snapshot(exe, side, paths):
    data = [exe.read_bytes(), side.read_bytes(), b"\0".join(path.read_bytes() for path in paths)]
    return sha256(b"".join(sha256(part).digest() for part in data)).hexdigest()


def verify_frames(query, target, exe, side, paths, rows, escape=str, base=None):
    """Check every range against the original bytes, including split functions."""
    funcs, lines = rows
    image = ["--image", exe]
    sources = source_options(paths)
    digest = snapshot(exe, side, paths)
    assert query("--snapshot", *image, *sources, side) == (digest + "\n").encode()
    opts = [*image, *sources, "--expect", digest]
    mach = target == "macos-arm64"
    bias = (1 << 32 if base is None else base) if mach else 0
    if base is not None:
        opts += ["--load-address", hex(base)]
    data = [path.read_bytes() for path in paths]

    def location(loc, context):
        file, line, column = loc.rsplit(":", 2)
        i = [escape(path) for path in paths].index(file)
        line, column = int(line), int(column)
        parts = data[i].split(b"\n")
        start = sum(len(part) + 1 for part in parts[:line-1])
        at = start + column - 1
        where = dict(fileIndex=i, byte=at, line=line, column=column)
        if context:
            begin = max(start, at - 80)
            where["textByte"] = begin
            where["text"] = data[i][begin:at+160].split(b"\n")[0].decode()
        return where

    frames, entries = [], []

    def add(raw, row=None, saved=False):
        pc = raw - int(saved)
        frame = dict(index=len(entries), kind="return" if saved else "pc",
                     address=hex(raw), lookup=hex(pc), mapped=row is not None)
        if row:
            a, b, fn, loc = row
            start, end, _, decl = next(item for item in funcs if item[0] <= a < item[1])
            frame.update(function=fn, offset=hex(pc-bias-start), functionStart=hex(bias+start),
                         functionEnd=hex(bias+end), rangeStart=hex(bias+a), rangeEnd=hex(bias+b),
                         declaration=location(decl, False), statement=a != start, location=location(loc, True))
        frames.append(frame)
        entries.append(f"return {raw}" if saved else ("pc " if len(entries) % 2 else "") + hex(raw).upper())

    add(0)
    for row in reversed(lines):
        add(bias + row[0], row)
        add(bias + row[1], row, True)
    add(MASK)
    add(bias + lines[-1][0], lines[-1])
    body = "\r\n".join(entries).encode()  # no final newline
    stack = side.with_suffix(".stack")
    stack.write_bytes(body)
    report = query("--json", "--stack", stack, *opts, side, status=1)
    assert report == query(*opts, "--stack", "-", "--json", "--", side, data=body, status=1)
    assert report == query("--json", "--stack", "-", *opts, side, data=body + b"\n", status=1)
    expected = dict(schema="oil.addr.v1", target=target, loadAddress=hex(bias if mach else 0x400000),
                    imageBytes=exe.stat().st_size, imageFnv1a64=hex(unpack_from("<Q", side.read_bytes(), 24)[0]),
                    imageChecked=True, snapshot=digest,
                    files=[dict(bytes=len(part), path=str(p)) for part, p in zip(data, paths)],
                    frames=frames)
    assert json.loads(report) == expected
    assert report.count(b"\n") == 1
    # Positional queries and stack rows share the resolver. No source
    # context is disclosed without the matching trusted snapshot.
    pc = hex(bias + lines[-1][0])
    load = ["--load-address", hex(base)] if base is not None else []
    positional = query("--json", *load, *image, side, pc, pc)
    assert positional == query(*image, *load, "--stack", "-", "--json", side, data=f"{pc}\npc {pc}\n".encode())
    frame = json.loads(positional)["frames"][0]
    assert "text" not in frame["location"]
    unchecked = json.loads(query("--json", *load, side, pc))
    assert not unchecked["imageChecked"] and unchecked["snapshot"] is None
    assert unchecked["frames"] == [frame]


def invalid_requests(query, exe, side, paths, rows):
    opts = ["--image", exe, "--json", "--stack", "-"]
    raw = side.read_bytes()
    pc = rows[0][0][0]
    ok = f"{pc:#x}\n".encode()
    digest = snapshot(exe, side, paths)
    sources = source_options(paths)
    pinned = [*opts, *sources, "--expect", digest]

    for bad in (b"", b"\n", b"1\n\n", b"\r", b"0x", b"0xg", b"0x10000000000000000",
                str(MASK+1).encode(), b"01 02", b"-1", b" 1", b"1 ", b"pc", b"pc  1", b"pc\t1",
                b"return 0", b"return 0x0", b"1\r", b"1\0", b"1\n\xff", b"#1 address", b"ret 2"):
        query(*opts, side, data=ok + bad if bad else bad, status=2)
    for extra in (["--stack", "-"], ["--lines"], ["--functions"], ["--snapshot"], ["--json"],
                  ["--image", exe], ["--load-address", "0"], ["--expect", digest], sources,
                  [*sources, "--expect", digest.upper()], [*sources, "--expect", digest[:-1]],
                  [*sources, "--expect", digest, "--expect", digest]):
        query(*opts, *extra, side, data=ok, status=2)
    for args in (["--stack", "-", side], ["--stack"], ["--json", side], ["--json", "--lines", side],
                 ["--snapshot", *sources, side], ["--image", exe, "--snapshot", side],
                 [*opts, side, "0"], [*opts, "--source"], [*opts, "--expect"], ["--json", side, ok.strip(), "z"],
                 ["--image", exe, "--stack", side.with_suffix(".missing"), side]):
        query(*args, data=ok, status=2)
    for files in (paths[:-1], paths[::-1], [*paths, paths[0]], [paths[0]] * len(paths)):
        query(*opts, *source_options(files), "--expect", digest, side, data=ok, status=2)

    # An unqueried file must still match. A same-width literal change
    # leaves paths, lengths, LF locations, names and statement starts intact.
    path = paths[0]
    original = path.read_bytes()
    path.write_bytes(original.replace(b"22", b"23"))
    assert query("--image", exe, "--snapshot", *sources, side).strip().decode() != digest
    query(*pinned, side, data=ok, status=2)
    changes = [original[:-1], original + b" ",
               original.replace(b"main", b"maim"), original.replace(b"\n", b" ", 1),
               original.replace(b"22", b"2\0")]
    for changed in changes:
        assert changed != original
        path.write_bytes(changed)
        query(*pinned, side, data=ok, status=2)
        query("--image", exe, "--snapshot", *sources, side, status=2)
    path.write_bytes(original)
    backup = path.with_suffix(".bak")
    path.rename(backup)
    query(*pinned, side, data=ok, status=2)
    path.symlink_to(backup)
    query(*pinned, side, data=ok, status=2)
    path.unlink()
    backup.rename(path)

    broken = side.with_suffix(".broken")
    first = 64 + sum(16 + len(os.fsencode(p)) for p in paths)
    lines = len(raw) - 8 * ((unpack_from("<Q", raw, 32)[0] + 63) // 64)
    sep = len(original)
    damaged = bytearray(raw)
    damaged[lines + sep//8] |= 1 << (sep % 8)
    broken.write_bytes(damaged)
    query(*opts, broken, data=ok, status=2)
    damaged = bytearray(raw)
    pack_into("<Q", damaged, first, pc - 4)
    broken.write_bytes(damaged)
    query("--functions", broken)  # structurally valid, wrong frame
    query(*opts, broken, data=ok, status=2)
    damaged = bytearray(raw)
    damaged[first+24] = ord("z")
    broken.write_bytes(damaged)
    query(*pinned, broken, data=ok, status=2)
    # Alter a valid statement offset to another valid, non-space byte.
    # Only the map portion of the trusted digest distinguishes the two.
    mark = first + sum(24 + len(name) for _, _, name, _ in rows[0])
    damaged = bytearray(raw)
    pack_into("<I", damaged, mark+4, unpack_from("<I", raw, mark+4)[0] + 1)
    broken.write_bytes(damaged)
    query(*opts, broken, data=ok)
    query(*pinned, broken, data=ok, status=2)
    # Recompute the map FNV even for invalid headers, segment sizes
    # and function boundaries. --image must independently reject each.
    image = exe.read_bytes()
    bad_exe = exe.with_suffix(".bad")
    for offset in (0, 8, 16, 18, 20, 24, 32, 40, 48, 56, 68, 72, 80, 88, 96, 104, 112, 124,
                   128, 136, 144, 152, 160, 168, pc - 0x400000, rows[0][1][0] - 0x400000 - 1, -1):
        data = bytearray(image)
        data[offset] ^= 1
        bad_exe.write_bytes(data)
        h = 14695981039346656037
        for byte in data:
            h = ((h ^ byte) * 1099511628211) & MASK
        damaged = bytearray(raw)
        pack_into("<Q", damaged, 24, h)
        broken.write_bytes(damaged)
        query("--image", bad_exe, "--stack", "-", "--json", broken, data=ok, status=2)


def frame_limit(query, exe, side, rows):
    opts = ["--stack", "-", "--image", exe, side]
    address = rows[1][0][1]
    line = f"return {address:020d}\r\n".encode()
    assert len(line) == 29
    result = query(*opts, data=line * 8192)
    first = result.splitlines(keepends=True)[0]
    assert first.startswith(f"{address:#x}\tbase+".encode()) and result == first * 8192
    for data in (line * 8192 + b"0", b"1\n" * 8193, b"1\n" * 8191 + b"return 0"):
        query(*opts, data=data, status=2)


def mac_frames(tmp, host, runners, run, query, app, dep):
    sys.path.insert(0, "targets/macos")
    from verify_maps import decode, signed
    bundle = tmp / "mac"
    run("targets/macos/rebuild.sh", "--maps", bundle)
    compiler = bundle / "oil-cross"
    exe, side = tmp / "mac-app", tmp / "mac-app.map"
    run(compiler, "build", "--map", side, app, "-o", exe)
    reader = tmp / f"oaddr-{host}"
    rows = decode(reader, exe, side, [app, dep])
    for base in (None, 0, MASK - rows[1][-1][1]):
        verify_frames(query, "macos-arm64", exe, side, [app, dep], rows, base=base)
    darwin = tmp / "mac-reader"
    subprocess_env = dict(os.environ, OIL_SEED=str(compiler))
    run("tools/oaddr/build.sh", darwin, "macos-arm64", env=subprocess_env)
    signed(darwin)
    if "linux-arm64" in runners:
        from verify_shared import execute
        # The Darwin adapter supports I/O but not Darwin fstatat.
        args = ["--stack", "-", "--image", exe, "--json", "--load-address", "0", side]
        data = f"pc {rows[0][0][0]}\nreturn {rows[1][-1][1]}\n0\n".encode()
        result = query(*args, data=data, status=1)
        for mode in ("normal", "retry"):
            p = execute(tmp, runners["linux-arm64"], darwin.read_bytes(), args=args, data=data, mode=mode)
            assert (p.returncode, p.stdout, p.stderr) == (1, result, b"")
    print("Verified Mach-O stack rebasing, signed reader, source snapshots and JSON")
    return exe, side, rows
