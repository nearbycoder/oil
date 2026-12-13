"""Batch, JSON and exact-build checks, using the independent range decoders."""
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack, pack_into, unpack_from
import sys


MASK = (1 << 64) - 1


def fingerprint(image):
    h = 14695981039346656037
    for byte in image:
        h = ((h ^ byte) * 1099511628211) & MASK
    return h


def source_options(paths):
    return [arg for path in paths for arg in ("--source", path)]


def snapshot(exe, side, paths):
    data = [exe.read_bytes(), side.read_bytes(), b"\0".join(path.read_bytes() for path in paths)]
    return sha256(b"".join(sha256(part).digest() for part in data)).hexdigest()


def source_position(source, index, line, column, context):
    parts = source.split(b"\n")
    start = sum(len(part) + 1 for part in parts[:line-1])
    at = start + column - 1
    where = dict(fileIndex=index, byte=at, line=line, column=column)
    if context:
        begin = max(start, at - 80)
        where["textByte"] = begin
        where["text"] = source[begin:at+160].split(b"\n")[0].decode()
    return where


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
        return source_position(data[i], i, int(line), int(column), context)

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
        damaged = bytearray(raw)
        pack_into("<Q", damaged, 24, fingerprint(data))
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
    # The first statement follows the prologue, not a call.
    windows = query("--neighbors", "--json", *opts, data=line * 8192)
    assert windows.count(b'"callReturn":false') == 8192
    for data in (line * 8192 + b"0", b"1\n" * 8193, b"1\n" * 8191 + b"return 0"):
        query(*opts, data=data, status=2)


PRIVATE_PATHS = [Path("tools/oaddr/fixtures/private") / f"{name}.oil" for name in ("main", "west", "east")]


def image_offset(target, pc):
    return pc if target == "macos-arm64" else pc - 0x400000


def call_target(target, image, pc):
    p = image_offset(target, pc)
    if target == "linux-x64":
        assert image[p] == 0xe8
        return pc + 5 + unpack_from("<i", image, p+1)[0]
    word, = unpack_from("<I", image, p)
    assert word >> 26 == 0b100101
    return pc + (((word & 0x3ffffff) ^ 0x2000000) - 0x2000000) * 4


def verify_private(query, target, exe, side, rows):
    """Follow main -> east/west -> helper -> note independently of the private map rows."""
    funcs, lines = rows
    image = exe.read_bytes()
    prologue, width = (11, 5) if target == "linux-x64" else (12, 4)
    mach = target == "macos-arm64"
    bias = (1 << 32) if mach else 0
    main, = [pc for pc, _, name, _ in funcs if name == "main"]
    places = {pc: (name, loc) for pc, _, name, loc in lines}
    calls = []
    # Both files have identical local names, declaration offsets and statement
    # coordinates. Main calls them in reverse import order.
    for i, path in enumerate(reversed(PRIVATE_PATHS[1:])):
        entry = call_target(target, image, main + prologue + i * width)
        helper = call_target(target, image, entry + prologue)
        call = helper + prologue
        note = call_target(target, image, call)
        assert places[entry] == (path.stem, f"{path}:1:4")
        assert places[helper] == ("helper", f"{path}:2:12")
        assert places[call] == ("helper", f"{path}:3:5")
        assert places[call + width] == ("helper", f"{path}:4:5")
        assert places[note] == ("note", f"{path}:6:12")
        assert places[note + prologue] == ("note", f"{path}:7:5")
        calls.append((path, call))
    verify_frames(query, target, exe, side, PRIVATE_PATHS, rows)

    # The same address names the next statement as a PC and the previous
    # call as a saved return. Check the actual call bytes in both windows.
    opts = ["--image", exe, "--expect", snapshot(exe, side, PRIVATE_PATHS),
            *source_options(PRIVATE_PATHS), "--json", "--neighbors"]
    pcs = [hex(bias + call + width) for _, call in calls]
    data = "".join(f"return {pc}\n" for pc in pcs).encode()
    assert query("--image", exe, side, *pcs) == query(side, *pcs)
    expected = "".join(f"{pc}\thelper+{prologue+width-1:#x}\t{path}:3:5\n"
                       for pc, (path, _) in zip(pcs, calls))
    assert query("--image", exe, "--stack", "-", side, data=data) == expected.encode()
    positional = json.loads(query(*opts, side, *pcs))["frames"]
    stack = json.loads(query(*opts, "--stack", "-", side, data=data))["frames"]
    for i, (path, call) in enumerate(calls):
        pc, saved = positional[i], stack[i]
        file = PRIVATE_PATHS.index(path)
        source = path.read_text().splitlines()
        for frame, line in [(pc, 4), (saved, 3)]:
            assert frame["function"] == "helper" and frame["functionStart"] == hex(bias + call - prologue)
            assert frame["declaration"]["fileIndex"] == frame["location"]["fileIndex"] == file
            assert frame["location"]["line"] == line and frame["location"]["text"] == source[line-1]
        offset = image_offset(target, call)
        ins = dict(address=hex(bias + call), end=pcs[i], bytes=image[offset:offset+width].hex(), call=True)
        assert saved["callReturn"] and saved["instructions"]["current"] == pc["instructions"]["previous"] == ins
        assert saved["instructions"]["next"] == pc["instructions"]["current"]

    # Swapping the two declarations still passes the image, name and LF
    # checks. Only the pinned map digest can detect the changed ownership.
    raw = bytearray(side.read_bytes())
    row = (80 if mach else 64) + sum(16 + len(os.fsencode(p)) for p in PRIVATE_PATHS)
    offsets = []
    for _, _, name, _ in funcs:
        if name == "helper":
            offsets.append(row + 8)
        row += 24 + len(name)
    a, b = offsets
    raw[a:a+8], raw[b:b+8] = raw[b:b+8], raw[a:a+8]
    bad = side.with_suffix(".swapped")
    for content, diagnostic in [(raw, b"oaddr: snapshot mismatch\n"),
                                (raw[:-1], b"oaddr: invalid or truncated map\n")]:
        bad.write_bytes(content)
        query(*opts, bad, *pcs, status=2, diagnostic=diagnostic)
        query(*opts, "--stack", "-", bad, data=data, status=2, diagnostic=diagnostic)


OPTION_PATHS = [Path("tools/oaddr/fixtures/generic-options") / f"{name}.oil" for name in ("main", "west", "east")]
OPTION_OUTPUT = b"42\n-\nT\nwest\nwest\n42\nF\n-\neast\nold\n0\n9\n"


def option_code(x64, east):
    """Instruction boundaries for the two Row arguments and the updated eight-word return."""
    if x64:
        # Payload/tag pairs in rax, rcx, rdx, rsi, rdi, r8, r9, r10.
        push = "50 51 52 56 57 4150 4151 4152".split()
        pop = "58 59 5a 5e 5f 4158 4159 415a".split()
        moves = "4889c8 4889d0 4889f0 4889f8 4c89c0 4c89c8 4c89d0".split()
        key = ["4c89c8", "4c89d1"]  # r9, r10 -> rax, rcx
        none = ["31c0", "b901000000"]
        drop, leave = "4881c480000000", ["c9", "c3"]
    else:
        push = [pack("<I", 0xf81f0fe0 + i).hex() for i in range(8)]
        pop = [pack("<I", 0xf84107e0 + i).hex() for i in range(8)]
        moves = [pack("<I", 0x91000000 + 32*i).hex() for i in range(1, 8)]
        key = ["c0000091", "e1000091"]  # x6, x7 -> x0, x1
        none = ["000080d2", "210080d2"]
        drop, leave = "ff030491", ["bf030091", "fd7bc1a8", "c0035fd6"]

    def slot(i, store=False):
        # Positive slots are arguments above the saved frame, negative
        # slots are locals below it. ARM64 uses 16 bytes per word.
        if x64:
            offset = 8 * (i + 1 if i > 0 else i)
            op = "4889" if store else "488b"
            if -128 <= offset < 128:
                return [op + "45" + pack("<b", offset).hex()]
            return [op + "85" + pack("<i", offset).hex()]
        if i > 0:
            return [pack("<I", 0xf94003a0 | (i << 11)).hex()]
        if i >= -16:
            return [pack("<I", 0xf84003a0 | ((16*i & 511) << 12)).hex()]
        return [pack("<I", 0xd10003a9 | (-i << 14)).hex(), "200100f9" if store else "200140f9"]

    def load(first, n=8):
        ops = []
        for i in reversed(range(n)):
            ops += slot(first + i if first > 0 else first - i)
            if i:
                ops.append(push[0])
        return ops + pop[1:n]

    def spill(first, n=8):
        ops = slot(first, True)
        for i in range(1, n):
            ops += [moves[i-1], *slot(first-i, True)]
        return ops

    # None marks a direct call whose destination must be decoded from the image.
    w, e = load(-1) + push[::-1], load(-9) + push[::-1]
    main = (e + w if east else w + e) + [None, drop] + spill(-17 if east else -25)
    forward = load(9) + push[::-1] + load(1) + push[::-1] + [None, drop] + leave
    alias = load(9) + spill(-17)
    saved = load(1) + key + spill(-25, 2)
    # Both updates evaluate none before saved, but assign opposite fields.
    overrides = pop[:2] + pop[4:6] if east else pop[4:6] + pop[:2]
    update = none + push[1::-1] + load(-25, 2) + push[1::-1] + load(-17) + overrides + leave
    return main, forward, alias, saved, update


def verify_options(query, target, exe, side, rows):
    """Follow main -> east/west -> copy using the actual call destinations."""
    funcs, lines = rows
    image = exe.read_bytes()
    x64 = target == "linux-x64"
    mach = target == "macos-arm64"
    bias = 0x10009c000 if mach else 0
    stamp = snapshot(exe, side, OPTION_PATHS)
    opts = ["--image", exe, "--expect", stamp, *source_options(OPTION_PATHS)]
    sources = [p.read_bytes() for p in OPTION_PATHS]
    breaks, resolved, stack, expected = [], [], [], []

    def statement(path, name, entry, line, code):
        loc = f"{path}:{line}:5"
        (start, end, _, _), = [r for r in lines if r[2:] == (name, loc)]
        (a, b, fn, where), = [r for r in funcs if r[0] == entry]
        decl, column = {"main": (6, 4), "copy": (5, 12)}.get(name, (1, 4))
        assert a < start < end <= b and fn == name and where == f"{path}:{decl}:{column}"
        breaks.extend(["--break", path, f"{line}:5"])
        resolved.append(f"{start:#x}\tresolved\t1\t{loc}\t{name}\t{loc}\n")
        index = OPTION_PATHS.index(path)
        hit = dict(mapped=True, function=name, functionStart=hex(bias+a), functionEnd=hex(bias+b),
                   rangeStart=hex(bias+start), rangeEnd=hex(bias+end), statement=True,
                   declaration=source_position(sources[index], index, decl, column, False),
                   location=source_position(sources[index], index, line, 5, True))
        pc, dest = start, None
        instructions = []
        for raw in code:
            off = image_offset(target, pc)
            call = raw is None
            if call:
                dest = call_target(target, image, pc)
                raw = image[off:off+(5 if x64 else 4)].hex()
            limit = pc + len(raw)//2
            assert image.startswith(bytes.fromhex(raw), off), (target, loc, hex(pc), raw)
            instructions.append(dict(address=hex(bias+pc), end=hex(bias+limit), bytes=raw, call=call))
            pc = limit
        assert pc == end, (target, loc, pc, end)

        # Probe instruction interiors, both sides of each saved return
        # and the non-call immediately after it (16 words of stack cleanup).
        for i, ins in enumerate(instructions):
            limit = int(ins["end"], 16)
            probes = [("pc", limit-1)]
            if ins["call"]:
                probes += [("return", limit-1), ("return", limit)]
            if i and instructions[i-1]["call"]:
                resume = int(ins["address"], 16)
                probes += [("pc", resume), ("return", resume+1), ("return", limit)]
            for kind, addr in probes:
                lookup = addr - int(kind == "return")
                frame = dict(hit, index=len(stack), kind=kind, address=hex(addr), lookup=hex(lookup),
                             offset=hex(lookup-bias-entry))
                if kind == "return":
                    frame["callReturn"] = ins["call"] and addr == limit
                stack.append(f"{kind} {addr}\n")
                expected.append((frame, instructions, i))
        return dest

    root, west, east = OPTION_PATHS
    main, = [pc for pc, _, fn, _ in funcs if fn == "main"]
    for path, line in [(east, 9), (west, 10)]:
        outer, inner, *body = option_code(x64, path == east)
        entry = statement(root, "main", main, line, outer)
        helper = statement(path, path.stem, entry, 2, inner)
        for n, code in enumerate(body, 6):
            statement(path, "copy", helper, n, code)

    offsets = ["--load-address", "0"] if mach else []
    assert query(*opts, *offsets, *breaks, side) == "".join(resolved).encode()
    slide = ["--load-address", hex(bias)] if mach else []
    report = json.loads(query(*opts, *slide, "--json", "--neighbors", "--stack", "-", side,
                              data="".join(stack).encode()))
    assert report["target"] == target and report["snapshot"] == stamp and report["imageChecked"]
    assert [f["path"] for f in report["files"]] == list(map(str, OPTION_PATHS))
    assert len(report["frames"]) == len(expected)
    for frame, (want, instructions, i) in zip(report["frames"], expected):
        window = frame.pop("instructions")
        assert frame == want, (frame, want)
        assert window["current"] == instructions[i], frame
        if i:
            assert window["previous"] == instructions[i-1]
        if i+1 < len(instructions):
            assert window["next"] == instructions[i+1]
    print(f"{target} verified {len(expected)} generic option frames across 16-word calls and private copies")


# The movabs immediate 0xd0ff1122e8445566 ends in both E8 rel32 and FF D0.
CALL_SOURCE = b"""fn tick() -> unit {}
fn id(x: u64) -> u64 { x }
fn apply(f: fn(u64) -> u64, x: u64) -> u64 { f(x) }
fn main() -> unit needs { stdout } {
    tick();
    tick();
    print(apply(id, 15059774520573580646));
    print("inline code?")
}
"""


def verify_neighbors(query, target, exe, side, path, rows, base=None):
    """Check actual instruction windows and both meanings of each address."""
    functions, lines = rows
    image = exe.read_bytes()
    x64 = target == "linux-x64"
    mach = target == "macos-arm64"
    bias = (1 << 32 if base is None else base) if mach else 0
    offset = 0 if mach else 0x400000
    args = ["--json", "--image", exe, "--expect", snapshot(exe, side, [path]), *source_options([path])]
    if base is not None:
        args += ["--load-address", hex(base)]
    # Independently lay out this fixture, including the immediate, the
    # callback and the inline literal gap on Linux. Mach-O has pure text.
    widths = {"tick": [], "id": [4], "apply": [4, 1, 4, 2, 4],
              "main": [5, 5, 7, 1, 10, 1, 5, 4, 1, 5, 4, 5, 5, 1, 5, 4]}
    gap = image.index(b"inline code?") + offset
    windows = {}
    for start, end, name, _ in functions:
        pc = start
        at, before = {}, {}
        for n in ([1, 3, 7, *widths[name], 1, 1] if x64 else [4] * ((end-start)//4)):
            if pc == gap:
                pc = (pc + len(b"inline code?") + 4) & ~3
            if pc >= end:
                break
            raw = image[pc-offset:pc-offset+n]
            if x64:
                call = raw.startswith(b"\xe8") or raw == b"\xff\xd0"
            else:
                call = raw == bytes.fromhex("00003fd6") or raw[3] >> 2 == 37
            at[pc] = before[pc+n] = dict(address=hex(bias+pc), end=hex(bias+pc+n), bytes=raw.hex(), call=call)
            pc += n
        assert pc == end
        for pc, ins in at.items():
            limit = int(ins["end"], 16) - bias
            for k in range(pc, limit):
                windows[k] = dict(previous=before.get(pc), current=ins, next=at.get(limit))

    start, end = functions[0][0], functions[-1][1]
    boundary = lines[-3][0]
    assert windows[boundary]["previous"]["call"] and windows[boundary]["current"]["call"]
    data = "".join(f"return {bias+p}\npc {bias+p}\n" for p in range(start, end+1)).encode()
    args_stack = [*args, "--stack", "-", side]
    plain = json.loads(query(*args_stack, data=data, status=1))
    report = json.loads(query("--neighbors", *args_stack, data=data, status=1))
    assert report["schema"] == "oil.neighbors.v1"
    report["schema"] = "oil.addr.v1"
    i = 2 * (boundary - start)
    assert [f["location"]["line"] for f in report["frames"][i:i+2]] == [5, 6]
    for frame in report["frames"]:
        if frame["mapped"]:
            window = windows.get(int(frame["lookup"], 16) - bias)
            assert frame.pop("instructions") == window, frame
            if frame["kind"] == "return":
                assert frame.pop("callReturn") == bool(window and window["current"]["call"] and
                                                       window["current"]["end"] == frame["address"])
    assert report == plain
    pc = hex(bias + boundary)
    assert query(*args, "--neighbors", side, pc, pc) == query(
        "--neighbors", *args_stack, data=f"{pc}\n{pc}".encode())

    if base is None:
        for invalid in (["--json", side, pc], ["--image", exe, side, pc], [*args, side, pc, "bad"],
                        [*args, "--neighbors", side, pc], [*args, "--break", path, "5", side]):
            query("--neighbors", *invalid, status=2)
        query("--neighbors", *args_stack, data=data + b"return 0", status=2)
        path.write_bytes(CALL_SOURCE.replace(b"15059", b"15058"))
        query("--neighbors", *args_stack, data=data, status=2, diagnostic=b"oaddr: snapshot mismatch\n")
        path.write_bytes(CALL_SOURCE)
        raw = bytearray(side.read_bytes())
        broken = side.with_suffix(".broken")
        # Corrupt only the last statement after valid earlier answers.
        last = len(raw) - 8 * (1 + (len(CALL_SOURCE) + 63) // 64)
        assert unpack_from("<I", raw, last)[0] == lines[-1][0]
        truncated = raw[:-1]
        pack_into("<I", raw, last, lines[-1][0] + 1)
        for bad in (truncated, raw):
            broken.write_bytes(bad)
            query("--image", exe, "--json", "--neighbors", broken, pc, status=2,
                  diagnostic=b"oaddr: invalid or truncated map\n")
        if x64:
            # A byte inside the jump is a valid ordinary map key.
            query("--image", exe, broken, pc)
        print(f"{target} verified PC and return neighbors at every byte across {len(functions)} functions")


ARRAY_GET = Path("tools/oaddr/fixtures/array_get.oil")
ARRAY_SET = Path("tools/oaddr/fixtures/array_set.oil")
SET_OUTPUT = b"I20\nI42\n18446744073709551615\n42\n7\n"


def array_set_fixtures(tmp):
    """Keep the same source positions, but also update actual call results."""
    computed = tmp / "array_set_copy.oil"
    source = ARRAY_SET.read_text()
    for name in ("near", "far", "a"):
        receiver = f"array_set({name},"
        assert source.count(receiver) == 1
        source = source.replace(receiver, f"array_set(copy({name}),")
    computed.write_text(source + "\nfn copy(a: [u64; 7]) -> [u64; 7] { a }\n")
    return ARRAY_SET, computed


def verify_windows(query, target, exe, side, cases, paths=()):
    """Check every byte between flanking instructions, including non-call returns."""
    args = ["--image", exe, "--json", "--neighbors"]
    digest = snapshot(exe, side, paths) if paths else None
    if paths:
        args += ["--expect", digest, *source_options(paths)]
    bias = 0
    if target == "macos-arm64":
        bias = 0x10009c000
        args += ["--load-address", hex(bias)]
    windows, locations = {}, {}
    for row, pc, code, returns in cases:
        file, line, column = row[3].rsplit(":", 2)
        if paths:
            i = [str(p) for p in paths].index(file)
            locations[row] = source_position(paths[i].read_bytes(), i, int(line), int(column), True)
        instructions = []
        for raw in code:
            limit = pc + len(raw)//2
            instructions.append(dict(address=hex(bias+pc), end=hex(bias+limit), bytes=raw, call=limit in returns))
            pc = limit
        for prev, ins, following in zip(instructions, instructions[1:], instructions[2:]):
            for pc in range(int(ins["address"], 16), int(ins["end"], 16)):
                assert pc not in windows
                windows[pc] = row, dict(previous=prev, current=ins, next=following), pc + 1 - bias in returns

    # Each PC and its paired saved return must select the same byte.
    assert 0 < len(windows) <= 4096
    stack = "".join(f"pc {pc}\nreturn {pc+1}\n" for pc in windows).encode()
    report = json.loads(query(*args, "--stack", "-", side, data=stack))
    pcs = json.loads(query(*args, side, *map(hex, windows)))["frames"]
    assert len(report["frames"]) == 2 * len(pcs) == 2 * len(windows)
    assert report["schema"] == "oil.neighbors.v1" and report["target"] == target
    assert report["imageChecked"] and report["snapshot"] == digest
    assert report["loadAddress"] == hex(bias if target == "macos-arm64" else 0x400000)
    for i, (pc, (row, window, saved_call)) in enumerate(windows.items()):
        start, end, name, loc = row
        line, column = map(int, loc.rsplit(":", 2)[1:])
        frame = pcs[i]
        assert frame["index"] == i and frame["kind"] == "pc" and frame["address"] == frame["lookup"] == hex(pc)
        assert frame["instructions"] == window, frame
        assert frame["function"] == name and frame["statement"]
        if paths:
            assert frame["location"] == locations[row]
        assert (frame["location"]["line"], frame["location"]["column"]) == (line, column)
        assert (frame["rangeStart"], frame["rangeEnd"]) == (hex(bias+start), hex(bias+end))
        current, saved = report["frames"][2*i:2*i+2]
        assert current == dict(frame, index=2*i)
        assert saved == dict(frame, index=2*i+1, kind="return", address=hex(pc+1),
                             callReturn=saved_call)


def verify_array_get(query, target, exe, side, rows):
    """The index call returns directly into the inline bounds check."""
    funcs, lines = rows
    image = exe.read_bytes()
    last, = [pc for pc, _, name, _ in funcs if name == "last"]
    for name, line, n in [("hit", 4, 8), ("miss", 8, 1)]:
        row, = [r for r in lines if r[2:] == (name, f"{ARRAY_GET}:{line}:5")]
        start, end = row[:2]
        direct = name == "hit"
        # Include the instruction before the call and the first epilogue
        # instruction so even the outermost windows have both neighbors.
        if target == "linux-x64":
            before, width = ("4152", 5) if direct else ("488b4510", 2)
            read = ["31c9", f"4883f8{n:02x}", "0f93c1", "7304", "488b04c4", f"4883c4{8*n:02x}"]
            after = "c9"
        else:
            before = "e70f1ff8" if direct else "a00b40f9"
            width = 4
            compare, drop = ("1f2000f1", "ff030291") if n == 8 else ("1f0400f1", "ff430091")
            read = [compare, "e1379f9a", "62000054", "00ec7cd3", "e06b60f8", drop]
            after = "bf030091"
        statement = image[image_offset(target, start):image_offset(target, end)]
        resume = start + statement.index(bytes.fromhex("".join(read)))
        call = resume - width
        opcode = statement[call-start:resume-start].hex()
        if direct:
            assert call_target(target, image, call) == last
        else:
            assert opcode == ("ffd0" if target == "linux-x64" else "00003fd6")

        pc = call - len(before)//2
        code = [before, opcode, *read, after]
        assert image.startswith(bytes.fromhex("".join(code)), image_offset(target, pc))
        verify_windows(query, target, exe, side, [(row, pc, code, {resume})])
    print(f"{target} verified array_get neighbors across direct and callback returns")


BINARY32 = [("add", "58", "28"), ("sub", "5c", "38"), ("mul", "59", "08"), ("div", "5e", "18")]
BINARY32_OUTPUT = b"1073741824\n0\n1065353216\n1065353216\n" + b"2143289344\n"*4


def binary32_sources(tmp):
    library = Path("lib/float32")
    wrappers = library / "native.oil"
    native = wrappers.is_file()
    if not native:
        # Checkouts before the native lowering use the same software calls.
        wrappers = tmp / "forward.oil"
        wrappers.write_text("".join(f"fn f32_native_{op}(a: u32, b: u32) -> u32 {{ f32_{op}(a, b) }}\n"
                                    for op, _, _ in BINARY32))
    return [library / "float32.oil", wrappers, Path("tools/oaddr/fixtures/binary32.oil")], native


def verify_binary32(query, target, exe, side, paths, rows, native):
    """Both exits share a statement. Only the software call has a saved return."""
    funcs, lines = rows
    entries = {name: pc for pc, _, name, _ in funcs}
    image = exe.read_bytes()
    x64 = target == "linux-x64"
    if x64:
        before, leave = "4881ec00020000", ["c9", "c3"]
        arguments, width, drop = ["488b4518", "50", "488b4510", "50"], 5, "4883c410"
    else:
        before, leave = "ff0310d1", ["bf030091", "fd7bc1a8", "c0035fd6"]
        arguments, width, drop = ["a01340f9", "e00f1ff8", "a00b40f9", "e00f1ff8"], 4, "ff830091"
    cases = []
    for op, sse, arm in BINARY32:
        name = f"f32_native_{op}"
        decl, row = [r for r in lines if r[2] == name]
        start, end = row[:2]
        assert decl[0] == entries[name] and start == decl[0] + (11 if x64 else 12)
        assert row[3].rsplit(":", 2)[0] == str(paths[1])
        # The ordered branch skips the jump to the fallback, landing at
        # the first epilogue. The second epilogue ends the function.
        fast = []
        if native:
            if x64:
                fast = ["f30f104518", f"f30f{sse}4510", "660f7ec0", "0f2ec0", "7b05", "e902000000", *leave]
            else:
                fast = ["a02340bd", "a11340bd", f"00{arm}211e", "0000261e", "0020201e",
                        "47000054", "04000014", *leave]
        call = start + sum(len(ins)//2 for ins in fast + arguments)
        assert call_target(target, image, call) == entries[f"f32_{op}"]
        off = image_offset(target, call)
        code = [before, *fast, *arguments, image[off:off+width].hex(), drop, *leave]
        pc = start - len(before)//2
        assert image[image_offset(target, pc):image_offset(target, end)] == bytes.fromhex("".join(code))
        cases.append((row, pc, code, {call + width}))
    verify_windows(query, target, exe, side, cases, paths)
    mode = "native and fallback" if native else "software"
    print(f"{target} verified binary32 {mode} instructions and saved returns")


def set_update(x64, base):
    """Seven-word update split at the store. Frame slots are one-based."""
    # A stack copy already exists on a miss. Skip the store, pop around
    # the tag and use the surviving flags to select the full error index.
    if x64:
        pops = ["415a", "4159", "4158", "5f", "5e", "5a", "58"]
        if base is None:
            return ["415b", "31c9", "4983fb07", "0f93c1", "7304"], ["4a8904dc", *pops, "490f43c3"]
    else:
        pops = ["e70741f8", "e60741f8", "e50741f8", "e40741f8", "e30741f8", "e20741f8", "e00741f8"]
        if base is None:
            return ["e80741f8", "1f1d00f1", "e1379f9a", "62000054", "08ed7cd3"], ["e06b28f8", *pops, "0021809a"]

    # A direct update saves the replacement instead. A miss jumps over
    # the entire copy, indexed store and pops. Check all seven addresses.
    slots = range(base, base + 7)
    if x64:
        if base > 16:
            pushes = ["ffb5" + pack("<i", -8*i).hex() for i in slots]
        else:
            pushes = ["ff75" + pack("<b", -8*i).hex() for i in slots]
        check = ["4989c3", "58", "31c9", "4883f807", "0f93c1", "7338" if base > 16 else "7323"]
        return check + pushes, ["4c891cc4", *pops]
    pushes = []
    for i in slots:
        if i > 16:  # sub x9, x29, #offset; ldr x9, [x9]
            pushes.extend([pack("<I", 0xd10003a9 | (16*i << 10)).hex(), "290140f9"])
        else:  # ldur x9, [x29, #-offset]
            pushes.append(pack("<I", 0xf84003a9 | ((-16*i & 511) << 12)).hex())
        pushes.append("e90f1ff8")
    check = ["08000091", "e00741f8", "1f1c00f1", "e1379f9a", "e2030054" if base > 16 else "02030054"]
    return check + pushes + ["00ec7cd3"], ["e86b20f8", *pops]


def set_widths_x64(update, direct, computed, far, helper):
    # Each projection reloads all seven words. Only element six
    # is already in rax, so the other projections add a mov.
    slot = 7 if far else 4
    load = [slot, 1] * 6 + [slot, 1, 1, 1, 1, 2, 2]
    call_copy = [2, 2, 1, 1, 1, 1, 1, 5, 4] if computed else []
    receiver = [] if direct else load + call_copy + [1, 1, 1, 1, 1, 2, 2]
    if helper:
        index, replacement, result = [2, 1], load, []
    else:
        index = load + ([3] if far else []) + [1, 5, 4, 1]
        replacement = load + ([] if far else [3]) + [1, 5, 4, 1, 4, 2, 4]
        result = [2, 2, 2, 1, 1, 1, 1, 1, 5, 4, slot] + [3, slot] * 7
    return [slot, *receiver, *index, *replacement, *(len(op)//2 for op in update),
            *result, 1 if helper else slot]


def verify_array_set(query, target, exe, side, path, rows):
    """Follow both updates through the callback, conditional store and tagged result call."""
    funcs, lines = rows
    image = exe.read_bytes()
    entries = {name: start for start, _, name, _ in funcs}
    x64 = target == "linux-x64"

    def statement(name, line):
        row, = [r for r in lines if r[2:] == (name, f"{path}:{line}:5")]
        return row

    # Match the complete helper update before the epilogue. Older compilers
    # also copy bare bindings. Call results must always use the stack form.
    computed = path != ARRAY_SET
    epilogue = 2 if x64 else 12
    leave = statement("mirror_last", 15)[1] - epilogue
    end_off = image_offset(target, leave)
    for slot in ([None] if computed else [None, 9]):
        prefix, tail = set_update(x64, slot)
        if image.endswith(bytes.fromhex("".join(prefix + tail)), 0, end_off):
            direct = slot is not None
            store = leave - sum(len(op)//2 for op in tail)
            break
    else:
        raise AssertionError((target, path, "unrecognized mirror_last update"))

    callers = []
    for line, base in [(20, 2), (22, 17), (15, 9)]:
        helper = line == 15
        row = statement("mirror_last" if helper else "edit", line)
        start, end = row[:2]
        if helper:
            end = leave
        # The callback, near array and tagged hit occupy 16 slots. The
        # helper's local follows an eight-word result parameter.
        far = base > 16
        prefix, tail = set_update(x64, base if direct else None)
        update = prefix + tail
        if x64:
            widths = set_widths_x64(update, direct, computed, far, helper)
            first = ["488b8548ffffff"] if far else ["488b45c0"]
            last = ["48898508ffffff"] if far else ["48894580"]
        else:
            widths = [4] * ((end-start)//4 + 2)
            first = ["a9c305d1", "200140f9"] if far else ["a00358f8"]
            last = ["a9c307d1", "200100f9"] if far else ["a00310f8"]

        pc = start - widths[0]
        code, returns, destinations = [], [], []
        for width in widths:
            off = image_offset(target, pc)
            raw = image[off:off+width]
            code.append(raw.hex())
            if code[-1] == ("ffd0" if x64 else "00003fd6"):
                assert code[-2] == ("488b4510" if x64 else "a00b40f9")
                destinations.append("scale")
                returns.append(pc + width)
            elif (raw[0] == 0xe8 if x64 else raw[3] >> 2 == 37):
                assert width == (5 if x64 else 4)
                destinations.append(call_target(target, image, pc))
                returns.append(pc + width)
            pc += width
        assert pc == end + widths[-1]
        expected = [entries["copy"]] if computed else []
        if helper:
            assert code[-1] == ("c9" if x64 else "bf030091")
            assert code[-2-len(update)] == ("4159" if x64 else "e60741f8")
            at = len(code) - 1 - len(update)
        else:
            expected.extend([entries["index"], entries["replacement"], "scale", entries["mirror_last"]])
            assert code[1:1+len(first)] == first and code[-1-len(last):-1] == last
            at = code.index("ffd0" if x64 else "00003fd6") + 2
            assert code[at-1] == ("4883c408" if x64 else "ff430091")  # discard callback argument
            callers.append((line, returns[-1]))
        assert destinations == expected
        assert code[at:at+len(update)] == update, (target, path, line, code[at:at+len(update)])
        verify_windows(query, target, exe, side, [(row, start-widths[0], code, returns)])

    # Reconstruct both stacks in the helper, at the store on a hit and at
    # the error branch of try on a miss. Use file offsets for Mach-O here.
    main_end, = [end for _, end, name, _ in funcs if name == "main"]
    resume = main_end - epilogue - 4  # discard the callback argument
    assert call_target(target, image, resume - (5 if x64 else 4)) == entries["edit"]
    start, end = statement("mirror_last", 14)[:2]
    test = bytes.fromhex("85c97405" if x64 else "410000b4")
    branch = start + image[image_offset(target, start):image_offset(target, end)].index(test) + len(test)
    jump = image_offset(target, branch)
    distance = leave - branch
    if x64:
        assert unpack_from("<Bi", image, jump) == (0xe9, distance - 5)
    else:
        assert unpack_from("<I", image, jump)[0] == 0x14000000 | (distance // 4)
    args = ["--image", exe, "--json", "--neighbors", "--stack", "-"]
    if target == "macos-arm64":
        args += ["--load-address", "0"]
    for (line, caller), (at, source) in zip(callers, [(store, 15), (branch, 14)]):
        stack = f"pc {at}\nreturn {caller}\nreturn {resume}\n".encode()
        frames = json.loads(query(*args, side, data=stack))["frames"]
        assert frames[0]["instructions"]["current"]["address"] == hex(at)
        assert [(f["function"], f["location"]["line"], f.get("callReturn")) for f in frames] == [
            ("mirror_last", source, None), ("edit", line, True), ("main", 29, True)]
    form = "computed copy" if computed else ("direct frame" if direct else "binding copy")
    print(f"{target} verified array_set {form} neighbors across near and far updates and result returns")


def mac_frames(tmp, host, runners, run, query, app, dep, calls, sets, layouts, layout_output):
    from verify_wide import verify_layouts
    sys.path.insert(0, "targets/macos")
    from verify_maps import decode, signed
    from verify_shared import execute
    bundle = tmp / "mac"
    run("targets/macos/rebuild.sh", "--maps", bundle)
    compiler = bundle / "oil-cross"
    exe, side = tmp / "mac-app", tmp / "mac-app.map"
    run(compiler, "build", "--map", side, app, "-o", exe)
    reader = tmp / f"oaddr-{host}"
    private, private_map = tmp / "mac-private", tmp / "mac-private.map"
    run(compiler, "build", "--map", private_map, PRIVATE_PATHS[0], "-o", private)
    verify_private(query, "macos-arm64", private, private_map, decode(reader, private, private_map, PRIVATE_PATHS))
    rows = decode(reader, exe, side, [app, dep])
    for base in (None, 0, MASK - rows[1][-1][1]):
        verify_frames(query, "macos-arm64", exe, side, [app, dep], rows, base=base)
    sample, sample_map = tmp / "mac-calls", tmp / "mac-calls.map"
    run(compiler, "build", "--map", sample_map, calls, "-o", sample)
    call_rows = decode(reader, sample, sample_map, [calls])
    for base in (None, 0, MASK - 3 - call_rows[0][-1][1]):
        verify_neighbors(query, "macos-arm64", sample, sample_map, calls, call_rows, base)
    query("--image", sample, "--neighbors", "--json", "--load-address", "1", sample_map, "0", status=2)
    get, get_map = tmp / "mac-array-get", tmp / "mac-array-get.map"
    run(compiler, "build", "--map", get_map, ARRAY_GET, "-o", get)
    verify_array_get(query, "macos-arm64", get, get_map, decode(reader, get, get_map, [ARRAY_GET]))
    darwin = tmp / "mac-reader"
    subprocess_env = dict(os.environ, OIL_SEED=str(compiler))
    run("tools/oaddr/build.sh", darwin, "macos-arm64", env=subprocess_env)
    signed(darwin)

    def query_mac(*args, data=b""):
        result = query(*args, data=data)
        if "linux-arm64" in runners:
            p = execute(tmp, runners["linux-arm64"], darwin.read_bytes(), args=args, data=data)
            assert (p.returncode, p.stdout, p.stderr) == (0, result, b"")
        return result

    for path in sets:
        put = tmp / f"mac-{path.stem}"
        put_map = put.with_suffix(".map")
        run(compiler, "build", "--must-use", "--strict-borrows", "--map", put_map, path, "-o", put)
        verify_array_set(query_mac, "macos-arm64", put, put_map, path, decode(reader, put, put_map, [path]))
        if "linux-arm64" in runners:
            p = execute(tmp, runners["linux-arm64"], put.read_bytes())
            assert (p.returncode, p.stdout, p.stderr) == (0, SET_OUTPUT, b"")
    options, option_map = tmp / "mac-options", tmp / "mac-options.map"
    flags = ["build", "--must-use", "--strict-borrows", "--map"]
    wide, wide_map = tmp / "mac-layouts", tmp / "mac-layouts.map"
    run(compiler, *flags, wide_map, layouts, "-o", wide)
    verify_layouts(query_mac, "macos-arm64", wide, wide_map, layouts, decode(reader, wide, wide_map, [layouts]))
    binary32, native = binary32_sources(bundle)
    fp, fp_map = tmp / "mac-binary32", tmp / "mac-binary32.map"
    run(compiler, *flags, fp_map, *binary32, "-o", fp)
    verify_binary32(query_mac, "macos-arm64", fp, fp_map, binary32, decode(reader, fp, fp_map, binary32), native)
    run(compiler, *flags, option_map, OPTION_PATHS[0], "-o", options)
    verify_options(query_mac, "macos-arm64", options, option_map, decode(reader, options, option_map, OPTION_PATHS))
    if "linux-arm64" in runners:
        for program, output in [(wide, layout_output), (fp, BINARY32_OUTPUT)]:
            p = execute(tmp, runners["linux-arm64"], program.read_bytes())
            assert (p.returncode, p.stdout, p.stderr) == (0, output, b"")
        # Exercise the freshly signed map compiler through the same adapter
        # as the reader. Both the image and the full source map must agree.
        guest, guest_map = tmp / "darwin-options", tmp / "darwin-options.map"
        args = [*flags, guest_map, OPTION_PATHS[0], "-o", guest]
        p = execute(tmp, runners["linux-arm64"], (bundle / "oil-macos").read_bytes(), args=args)
        assert (p.returncode, p.stdout, p.stderr) == (0, b"", b"")
        assert guest.read_bytes() == options.read_bytes() and guest_map.read_bytes() == option_map.read_bytes()
        p = execute(tmp, runners["linux-arm64"], guest.read_bytes())
        assert (p.returncode, p.stdout, p.stderr) == (0, OPTION_OUTPUT, b"")
        print("Verified signed Darwin compiler, generic option program and source-aware reader via Linux adapter")
        p = execute(tmp, runners["linux-arm64"], get.read_bytes())
        assert (p.returncode, p.stdout, p.stderr) == (0, b"42\n7\n", b"")
        args = ["--stack", "-", "--image", exe, "--json", "--load-address", "0", side]
        data = f"pc {rows[0][0][0]}\nreturn {rows[1][-1][1]}\n0\n".encode()
        for opts in (args, ["--neighbors", *args]):
            result = query(*opts, data=data, status=1)
            for mode in ("normal", "retry"):
                p = execute(tmp, runners["linux-arm64"], darwin.read_bytes(), args=opts, data=data, mode=mode)
                assert (p.returncode, p.stdout, p.stderr) == (1, result, b"")
    print("Verified Mach-O stack rebasing, signed reader, source snapshots and JSON")
    return exe, side, rows
