"""Reconstruct one sample from this Oil ELF and its checked --functions listing."""
from pathlib import Path
from struct import unpack_from
import sys


def unique(sites, what):
    if len(sites) != 1:
        raise SystemExit(f"Expected one {what}, found {len(sites)}")
    return sites[0]


def sample(image, functions):
    # Oil maps the entire file at this virtual address. Limit each search
    # to one function, without using the statement map to pick a location.
    base = 0x400000
    machine, = unpack_from("<H", image, 18)
    if machine == 62:  # x64 sub rax, [rbp + 16]
        step, width, sub = 1, 5, bytes.fromhex("48 2b 45 10")
    elif machine == 183:  # ARM64 sub x0, x0, x1
        step, width, sub = 4, 4, bytes.fromhex("00 00 01 cb")
    else:
        raise SystemExit("Expected an Oil Linux x64 or ARM64 image")

    def sites(name, size):
        start, end = functions[name]
        return range(start, end - size + 1, step)

    def calls(pc, target):
        if machine == 62:  # E8 rel32 is relative to the next instruction.
            opcode, distance = unpack_from("<Bi", image, pc - base)
            return opcode == 0xe8 and pc + width + distance == target
        # BL encodes a signed 26-bit distance in words from the call itself.
        word, = unpack_from("<I", image, pc - base)
        return word == (0x94000000 | (((target - pc) // 4) & 0x3ffffff))

    matches = [p for p in sites("height", len(sub)) if image.startswith(sub, p - base)]
    rows = [f"pc {unique(matches, 'subtraction'):#x}"]
    for caller, callee in [("report", "height"), ("main", "report")]:
        target = functions[callee][0]
        call = unique([p for p in sites(caller, width) if calls(p, target)], f"call to {callee}")
        rows.append(f"return {call + width:#x}")
    return rows


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: frames.py IMAGE < functions.tsv")
    functions = {}
    for line in sys.stdin:
        start, end, name, _ = line.split("\t")
        functions[name] = int(start, 16), int(end, 16)
    if set(functions) != {"height", "report", "main"}:
        raise SystemExit("Expected --functions for the reachable gauge build")
    print(*sample(Path(sys.argv[1]).read_bytes(), functions), sep="\n")
