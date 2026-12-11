"""Check the freestanding Oil ELF64 layout without running or disassembling it."""

import argparse
from collections import namedtuple
from pathlib import Path
from struct import Struct


MACHINES = {"linux-x64": 62, "linux-arm64": 183}
ELF = Struct("<16sHHIQQQIHHHHHH")
PHDR = Struct("<IIQQQQQQ")
Segment = namedtuple("Segment", "kind flags offset vaddr paddr filesz memsz align")
PT_LOAD = 1
PF_X, PF_W, PF_R = 1, 2, 4


def check_elf(image, target, *, pixels=False):
    """Raise ValueError for a malformed image or a mismatch with Oil's ABI."""
    if len(image) < ELF.size:
        raise ValueError("truncated ELF header")
    (
        ident, kind, machine, version, entry, phoff, shoff, flags,
        ehsize, phentsize, phnum, shentsize, shnum, shstrndx,
    ) = ELF.unpack_from(image)
    if ident != b"\x7fELF\x02\x01\x01" + bytes(9):
        raise ValueError("expected little-endian ELF64, System V ABI")
    if kind != 2 or version != 1 or flags != 0 or ehsize != ELF.size:
        raise ValueError("invalid ELF executable header")
    if machine != MACHINES[target]:
        raise ValueError(f"machine {machine} does not match {target}")
    if shoff or shentsize or shnum or shstrndx:
        raise ValueError("unexpected section table")
    if phentsize != PHDR.size or phnum != 2:
        raise ValueError("expected two ELF64 program headers")
    table_end = phoff + phnum * phentsize
    if phoff != ehsize or table_end > len(image):
        raise ValueError("misplaced or truncated program header table")

    code, workspace = map(Segment._make, PHDR.iter_unpack(image[phoff:table_end]))
    for seg, permissions in ((code, PF_R | PF_X), (workspace, PF_R | PF_W)):
        if seg.kind != PT_LOAD:
            raise ValueError("only PT_LOAD segments are allowed")
        if seg.flags != permissions:
            raise ValueError(
                f"invalid segment flags {seg.flags:#x}, expected {permissions:#x}"
            )
        if seg.offset + seg.filesz > len(image):
            raise ValueError("segment outside file")
        if seg.filesz > seg.memsz or not seg.memsz:
            raise ValueError("invalid segment memory size")
        if seg.vaddr + seg.memsz >= 1 << 64:
            raise ValueError("virtual address overflow")
        if seg.align != 65536 or seg.vaddr % seg.align != seg.offset % seg.align:
            raise ValueError("invalid load alignment")

    # Compare half-open ranges. The zero-filled workspace has offset zero,
    # but does not actually share any file bytes with the executable mapping.
    if code.vaddr + code.memsz > workspace.vaddr:
        raise ValueError("overlapping or unordered virtual mappings")
    if max(code.offset, workspace.offset) < min(
        code.offset + code.filesz, workspace.offset + workspace.filesz
    ):
        raise ValueError("overlapping file ranges")
    if code.offset or code.filesz != len(image) or code.memsz != code.filesz:
        raise ValueError("executable mapping must cover exactly the file")
    memory = (40 + (64 if pixels else 0)) * 1024 * 1024 + 8
    if workspace.offset or workspace.filesz or workspace.memsz != memory:
        raise ValueError("expected a zero-filled workspace, snapshot cursor and arena")
    if (code.vaddr, workspace.vaddr) != (0x400000, 0x10000000):
        raise ValueError("unexpected load addresses")
    if code.paddr != code.vaddr or workspace.paddr != workspace.vaddr:
        raise ValueError("inconsistent physical addresses")
    # The entry stub starts immediately after the table, in file-backed RX bytes.
    instruction_size = 4 if target == "linux-arm64" else 1
    if entry != code.vaddr + table_end or entry + instruction_size > code.vaddr + code.filesz:
        raise ValueError("invalid executable entry point")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=MACHINES)
    parser.add_argument("--pixels", action="store_true")
    parser.add_argument("images", type=Path, nargs="+")
    args = parser.parse_args()
    for path in args.images:
        try:
            check_elf(path.read_bytes(), args.target, pixels=args.pixels)
        except (OSError, ValueError) as error:
            parser.exit(1, f"{path}: {error}\n")
