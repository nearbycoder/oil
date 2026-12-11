"""Mutate copies of both checked-in images. Never execute a test input."""

import struct
import unittest
from pathlib import Path

from check_elf import check_elf


SEEDS = Path(__file__).resolve().parents[2] / "seeds"
IMAGES = {
    target: (SEEDS / f"oil-{target}").read_bytes()
    for target in ("linux-x64", "linux-arm64")
}
# Offsets in the ELF64 file format, independent of the checker implementation.
RX = 64
RW = RX + 56
ENTRY = RW + 56


class TestElf(unittest.TestCase):
    def test_seeds(self):
        for target, image in IMAGES.items():
            with self.subTest(target=target):
                check_elf(image, target)

    def test_truncation(self):
        for target, image in IMAGES.items():
            for size in (0, RX - 1, RX, ENTRY - 1, len(image) - 1):
                with self.subTest(target=target, size=size):
                    with self.assertRaisesRegex(ValueError, "truncated|outside file"):
                        check_elf(image[:size], target)

    def test_header_and_segments(self):
        for target, image in IMAGES.items():
            other_machine = 183 if target == "linux-x64" else 62
            cases = [
                # Field offset, unsigned field type, replacement, expected error.
                (0, "B", 0, "ELF64"),
                (4, "B", 1, "ELF64"),
                (5, "B", 2, "little-endian"),
                (16, "H", 3, "executable header"),
                (18, "H", other_machine, "does not match"),
                (24, "Q", 0x400000, "entry point"),  # inside the ELF header
                (24, "Q", 0x400000 + len(image), "entry point"),
                (24, "Q", 0x10000000, "entry point"),  # non-executable workspace
                (32, "Q", (1 << 64) - 8, "program header table"),
                (32, "Q", RX - 8, "program header table"),
                (40, "Q", len(image), "section table"),
                (52, "H", 32, "executable header"),
                (54, "H", 48, "program headers"),
                (56, "H", 3, "program headers"),
                (RX, "I", 3, "PT_LOAD"),  # PT_INTERP
                (RW, "I", 2, "PT_LOAD"),  # PT_DYNAMIC
                (RX + 4, "I", 4, "segment flags"),
                (RX + 4, "I", 7, "segment flags"),
                (RW + 4, "I", 5, "segment flags"),
                (RW + 4, "I", 7, "segment flags"),
                (RX + 8, "Q", (1 << 64) - 1, "outside file"),
                (RW + 8, "Q", len(image) + 1, "outside file"),
                (RX + 32, "Q", len(image) + 1, "outside file"),
                (RX + 40, "Q", len(image) - 1, "memory size"),
                (RW + 40, "Q", 0, "memory size"),
                (RW + 40, "Q", (1 << 64) - 1, "address overflow"),
                (RX + 48, "Q", 0, "alignment"),
                (RX + 16, "Q", 0x400001, "alignment"),
                (RX + 40, "Q", 0x10000000 - 0x400000 + 1, "overlapping.*virtual"),
                (RW + 32, "Q", 1, "overlapping file"),
                (RX + 32, "Q", len(image) - 1, "cover exactly"),
                (RW + 40, "Q", 4096, "workspace"),
                (RW + 16, "Q", 0x20000000, "load addresses"),
                (RX + 24, "Q", 0, "physical addresses"),
            ]
            for offset, fmt, value, error in cases:
                with self.subTest(target=target, offset=offset, value=value):
                    copy = bytearray(image)
                    struct.pack_into("<" + fmt, copy, offset, value)
                    with self.assertRaisesRegex(ValueError, error):
                        check_elf(copy, target)

    def test_entry_needs_file_backed_code(self):
        for target, image in IMAGES.items():
            with self.subTest(target=target):
                # Valid table and RX bounds, but not even one whole instruction.
                size = ENTRY + (3 if target == "linux-arm64" else 0)
                copy = bytearray(image[:size])
                struct.pack_into("<QQ", copy, RX + 32, size, size)
                with self.assertRaisesRegex(ValueError, "entry point"):
                    check_elf(copy, target)


if __name__ == "__main__":
    unittest.main()
