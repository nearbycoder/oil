"""Check item loads at the loop back edge and the transition into the body."""
from pathlib import Path
from struct import pack

from verify_stack import call_target, image_offset, verify_windows

ITERATION = Path("tools/oaddr/fixtures/iteration.oil")


def word(n):
    return pack("<I", n).hex()


def verify_iteration(query, target, exe, side, rows):
    funcs, lines = rows
    image = exe.read_bytes()
    source = ITERATION.read_bytes().splitlines()
    x64 = target == "linux-x64"
    width = 5 if x64 else 4

    def frame(slot, store=False, reg=0, indexed=False):
        # One-based slots. Only x64 folds the scaled index into the load.
        if x64:
            op = "4889" if store else "488b"
            modrm = (0x40 if slot <= 16 else 0x80) | reg << 3 | (4 if indexed else 5)
            disp = pack("<b" if slot <= 16 else "<i", -8*slot).hex()
            return [op + format(modrm, "02x") + ("c5" if indexed else "") + disp]
        if slot <= 16:
            op = 0xf80003a0 if store else 0xf84003a0
            return [word(op | (-16*slot & 511) << 12 | reg)]
        op = 0xf9000120 if store else 0xf9400120
        return [word(0xd10003a9 | slot << 14), word(op | reg)]

    cases, getters = [], set()
    for first, index in [(7, 1), (15, 12), (27, 57)]:
        for i, kind in enumerate(("array", "option", "bytes", "slice")):
            line = first + i
            loc = f"{ITERATION}:{line}:"
            row, body, *rest = [r for r in lines if r[3].startswith(loc)]
            assert row[3] == loc + "5"
            assert body[3] == loc + str(source[line-1].index(b"{ ") + 3)
            end, after = row[1], (rest[-1] if rest else body)[1]
            item = index + 2 + {"array": 2, "option": 4, "bytes": 1, "slice": 1}[kind]
            returns = set()
            code = frame(index)
            if kind == "bytes":
                code += frame(index+2, reg=1) + ["0fb60401" if x64 else "20686038"]
            elif kind == "slice":
                # The only call in the item load is slice_get. Its return
                # lands on stack cleanup before the packed tag is removed.
                push = ["50" if x64 else "e00f1ff8"]
                tail = ["4883c410", "4889c1", "83e101", "48d1e8"] if x64 else [
                    "ff830091", "01004092", "00fc41d3"]
                resume = end - len("".join(tail + frame(item, store=True)))//2
                getters.add(call_target(target, image, resume-width))
                returns.add(resume)
                off = image_offset(target, resume)
                code = frame(index+2) + push + code + push + [image[off-width:off].hex()] + tail
            elif x64:
                if kind == "option":
                    code += ["4801c0"] + frame(item-1, reg=1, indexed=True)
                code += frame(item-2 if kind == "option" else item-1, indexed=True)
            else:
                code += [word(0xd10003a9 | (item-1) << 14)]
                code += ["2915008b", "210140f9", "200940f9"] if kind == "option" else ["2911008b", "200140f9"]
            code += frame(item, store=True)
            if kind == "option":
                code += ["4889c8" if x64 else "20000091"] + frame(item+1, store=True)

            # Both branches bracket the visit. The empty case jumps past
            # the whole body and the back edge repeats the item load.
            pc = end - len("".join(code))//2
            if x64:
                skip = "e9" + pack("<i", after-pc).hex()
                back = b"\x0f\x82" + pack("<i", pc-after)
            else:
                skip = word(0x14000000 | (after-pc+4)//4)
                back = pack("<I", 0x14000000 | ((pc-after+4)//4 & 0x3ffffff))
            assert image.endswith(back, 0, image_offset(target, after))
            # Include one instruction on either side for verify_windows.
            code = [skip, *code, frame(index if kind == "option" else item)[0]]
            assert image.startswith(bytes.fromhex("".join(code)), image_offset(target, pc-width))
            cases.append((row, pc-width, code, returns))
    getter, = getters
    assert 0x400000 + 176 <= getter < funcs[0][0]
    verify_windows(query, target, exe, side, cases, [ITERATION])
    print(f"{target} verified collection loop neighbors at frame depths 0, 11 and 56")
