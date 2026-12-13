"""Instruction windows in the cross-target record layout program."""
from runpy import run_path
from struct import pack, pack_into, unpack_from

from verify_stack import call_target, fingerprint, snapshot, verify_windows


def layout_fixture(tmp):
    _, source, _, expected = run_path("tests/route-cross/layout.py")["layouts"]()
    path = tmp / "layouts.oil"
    path.write_text(source)
    return path, expected


# Lanes in increasing order, starting at the last field. ARM64 reserves
# x9 for far frame addresses. x64 switches to XMM after r11.
ARM = [*range(9), *range(10, 17)]
GPR = [0, 1, 2, 6, 7, 8, 9, 10, 11]


def word(value):
    return pack("<I", value).hex()


def stack_ops(x64, lanes, push=False):
    code = []
    for i in lanes:
        if not x64:
            code.append(word((0xf81f0fe0 if push else 0xf84107e0) | ARM[i]))
        elif i < 9:
            r = GPR[i]
            code.append(("41" if r >= 8 else "") + f"{(0x50 if push else 0x58) + r%8:02x}")
        else:
            slot = f"{4 + 8*(i-9):02x}24"
            code.extend(["4883ec08", "660fd6" + slot] if push else ["f30f7e" + slot, "4883c408"])
    return code


def move(x64, src, dst):
    if not x64:
        return word(0x91000000 | ARM[src] << 5 | ARM[dst])
    if src < 9 and dst < 9:
        a, b = GPR[src], GPR[dst]
        return bytes([0x48 | (a >> 3) << 2 | b >> 3, 0x89, 0xc0 | (a & 7) << 3 | (b & 7)]).hex()
    if src >= 9 and dst >= 9:
        return f"f30f7e{0xc0 + 8*(dst-9) + src-9:02x}"
    gpr, xmm = GPR[min(src, dst)], max(src, dst) - 9
    return bytes([0x66, 0x48 | gpr >> 3, 0x0f, 0x7e if src >= 9 else 0x6e, 0xc0 | xmm << 3 | (gpr & 7)]).hex()


def verify_layouts(query, target, exe, side, path, rows):
    """Check every record width 9..16 and tagged result width 9..16."""
    funcs, lines = rows
    entries = {name: pc for pc, _, name, _ in funcs}
    ends = {name: end for _, end, name, _ in funcs}
    image = exe.read_bytes()
    x64 = target == "linux-x64"
    base = 0 if target == "macos-arm64" else 0x400000
    source = path.read_text().splitlines()
    leave = "c9" if x64 else "bf030091"
    first = "488b4510" if x64 else "a00b40f9"  # load argument lane zero
    call_size = 5 if x64 else 4

    def statement(loc):
        line, column = map(int, loc.rsplit(":", 2)[1:])
        return source[line-1][column-1:]

    def window(name, text, prefix, suffix=(), callee=None, early_return=False):
        # Anchor each sequence independently in its mapped statement.
        row, = [r for r in lines if r[2] == name and r[0] != entries[name]
                and statement(r[3]).startswith(text)]
        start, end = row[:2]
        raw = bytes.fromhex("".join(prefix))
        body = image[start-base:end-base]
        assert body.count(raw) == 1, (target, name, text, raw.hex())
        pc = start + body.index(raw)
        code = prefix.copy()
        returns = set()
        if callee:
            call = pc + len(raw)
            assert call_target(target, image, call) == entries[callee]
            code.append(image[call-base:call-base+call_size].hex())
            returns.add(call + call_size)
        if early_return:
            distance = ends[name] - (2 if x64 else 12) - (pc + len(raw))
            code.append("e9" + word(distance-5) if x64 else word(0x14000000 | distance//4))
        code.extend(suffix)
        assert image.startswith(bytes.fromhex("".join(code)), pc-base, end-base), (target, name, text)
        cases.append((row, pc, code, returns))

    def drop(n):
        if not x64:
            return word(0x910003ff | n << 14)
        return f"4883c4{8*n:02x}" if n < 16 else "4881c480000000"

    for n in range(9, 17):
        cases = []
        # The words array sits above two to four option pairs and a flag.
        offset = 5 if n < 10 else 7 if n < 14 else 9
        load = [first] + stack_ops(x64, range(1, n))
        project = [move(x64, i, i-offset) for i in range(offset, n)]
        window(f"read{n}", f"dump{n}(", load + project + stack_ops(x64, reversed(range(n-offset)), True))
        # Restore the updated words, flag and stops in reverse label order.
        overrides = [*range(offset, n), *range(offset)]
        window(f"change{n}", f"Car{n}(", load + stack_ops(x64, overrides) + [leave])

        # report passes a tagged value to revise. The same physical width
        # also carries an untagged record at the 16-word limit.
        w = n - 1
        args = load + stack_ops(x64, reversed(range(n)), True)
        test = "85c9" if x64 else "410000b5"
        window(f"report{w}", "match revise", args, [drop(n), test], f"revise{w}")
        if n == 16:
            window("report16", "read16", args, [drop(n), *stack_ops(x64, [15], True)], "change16")

        # On success try removes lane 1. ok inserts it again after the
        # update call. The error branch returns all original lanes intact.
        unpack = [move(x64, i, i-1) for i in range(2, n)]
        repack = [move(x64, i-1, i) for i in reversed(range(2, n))]
        guard = ["85c9", "7405"] if x64 else ["410000b4"]
        # The first spill after unpacking is just outside the near
        # displacement range when all 16 argument slots are occupied.
        if x64:
            spill = "48898578ffffff" if n == 16 else "488945" + pack("<b", -8*(n+1)).hex()
        else:
            spill = "a94304d1" if n == 16 else word(0xf80003a0 | ((-16*(n+1) & 511) << 12))
        window(f"revise{w}", "let a = try", load + guard, [*unpack, spill], early_return=True)
        tag = "31c9" if x64 else "010080d2"
        before = stack_ops(x64, range(1, w)) + stack_ops(x64, reversed(range(w)), True)
        window(f"revise{w}", "ok(change", before, [drop(w), *repack, tag, leave], f"change{w}")
        verify_windows(query, target, exe, side, cases, [path])

    if x64:
        reject_movq(query, exe, side, path, rows)
    print(f"{target} verified 9..16-word array record projections, updates and tagged returns")


def reject_movq(query, exe, side, path, rows):
    """Keep image identity, trusted snapshot and instruction checks independent."""
    funcs, lines = rows
    image, raw = exe.read_bytes(), side.read_bytes()
    entry = hex(funcs[0][0])
    start, end, _, _ = next(r for r in lines if r[2] == "revise15" and r[3].endswith(":5"))
    base = 0x400000
    at = image.index(bytes.fromhex("f30f7e3424"), start-base, end-base)
    args = ["--json", "--neighbors", "--image"]
    bad_exe, bad_map = exe.with_suffix(".bad"), side.with_suffix(".broken")
    # A point in the middle of MOVQ is valid for ordinary source lookups.
    damaged = bytearray(raw)
    bits = len(raw) - 8 * ((path.stat().st_size + 63)//64)
    marks = bits - 8 * unpack_from("<Q", raw, 56)[0]
    point = next(i for i in range(marks, bits, 8) if unpack_from("<I", raw, i)[0] == start)
    pack_into("<I", damaged, point, base + at + 1)
    bad_map.write_bytes(damaged)
    query("--image", exe, bad_map, entry)
    query(*args, exe, bad_map, entry, status=2, diagnostic=b"oaddr: invalid or truncated map\n")

    # Even a query in an earlier function must fail without partial output.
    for pos, byte in [(0, 0x66), (2, 0x6e), (4, 0x25)]:
        data = bytearray(image)
        data[at + pos] = byte
        bad_exe.write_bytes(data)
        query(*args, bad_exe, side, entry, status=2, diagnostic=b"oaddr: image does not match map\n")
        damaged = bytearray(raw)
        pack_into("<Q", damaged, 24, fingerprint(data))
        bad_map.write_bytes(damaged)
        query(*args, bad_exe, "--source", path, "--expect", snapshot(exe, side, [path]), bad_map, entry,
              status=2, diagnostic=b"oaddr: snapshot mismatch\n")
        query(*args, bad_exe, bad_map, entry, status=2, diagnostic=b"oaddr: unsupported instruction layout\n")
