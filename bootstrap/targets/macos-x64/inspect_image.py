"""Independent structural checks for Oil's thin x86_64 Mach-O executables."""
from hashlib import sha256
from pathlib import Path
import struct
import sys

BASE = 1 << 32
ENTRY = 1024
WORKSPACE = 32 << 20
BSS = WORKSPACE + 8 + (8 << 20) + 24 + (4 << 20)
DATA_SIZE = (BSS + 4095) & ~4095
# Offsets of MOV EAX, imm32 followed by SYSCALL within the fixed runtime.
FILE_OPEN = 0x503
SYSCALLS = {0x472: 4, 0x4A3: 3, FILE_OPEN: 5, 0x5F3: 6,
            0x66E: 5, 0x68F: 90, 0x6A2: 6, 0x6EA: 470}


def expect(actual, wanted):
    if actual != wanted:
        raise ValueError(f"expected {str(wanted)[:100]}, got {str(actual)[:100]}")


def verify_signature(data, text_size, uuid_at, offset, size):
    """Check the SuperBlob, CodeDirectory, UUID and every 4 KiB code slot."""
    pages = (offset + 4095) // 4096
    expect(size, 128 + 32 * pages)
    expect(len(data), offset + size)
    expect(struct.unpack_from(">6I", data, offset), (0xFADE0CC0, size, 1, 0, 24, 0))
    expect(struct.unpack_from(">9I4B4I4Q16s", data, offset + 24),
           (0xFADE0C02, size - 24, 0x20400, 0x20002, 104, 88, 0, pages, offset,
            32, 2, 0, 12, 0, 0, 0, 0, 0, 0, text_size, 1, b"oil.macos.x64".ljust(16, b"\0")))
    fingerprint = sha256()
    for i, start in enumerate(range(0, offset, 4096)):
        page = data[start:min(start + 4096, offset)]
        slot = offset + 128 + i * 32
        expect(data[slot:slot + 32], sha256(page).digest())
        if i == 0:
            page = page[:uuid_at] + bytes(16) + page[uuid_at + 16:]
        fingerprint.update(sha256(page).digest())
    uuid = bytearray(fingerprint.digest()[:16])
    uuid[6] = (uuid[6] & 15) | 128
    uuid[8] = (uuid[8] & 63) | 128
    expect(data[uuid_at:uuid_at + 16], uuid)


def verify_layout(data):
    """Validate the Mach-O and entry without relying on the signature."""
    if len(data) < 4096 + 304:
        raise ValueError("short Mach-O")

    def read(fmt, at):
        return struct.unpack_from("<" + fmt, data, at)

    expect(read("8I", 0), (0xFEEDFACF, 0x01000007, 3, 2, 13, 856, 0x200085, 0))
    cursor = 32

    def command(kind, size):
        nonlocal cursor
        expect(read("II", cursor), (kind, size))
        cursor += size
        return cursor - size + 8

    def segment(name, vm, size, off, length, prot, sections):
        p = command(0x19, 72 + 80 * sections)
        expect(read("16s4Q4I", p),
               (name.ljust(16, b"\0"), vm, size, off, length, prot, prot, sections, 0))
        return p + 64

    def section(at, name, parent, addr, size, off, align, flags):
        expect(read("16s16s2Q8I", at),
               (name.ljust(16, b"\0"), parent.ljust(16, b"\0"), addr, size, off,
                align, 0, 0, flags, 0, 0, 0))

    segment(b"__PAGEZERO", 0, BASE, 0, 0, 0, 0)
    code, = read("Q", cursor + 72 + 40)
    constants, = read("Q", cursor + 72 + 80 + 40)
    pool = ENTRY + code
    end = pool + constants
    if code < 256 or code % 4 or pool > 1 << 20 or not 1 <= constants <= 1 << 20:
        raise ValueError("invalid code or constant size")
    text = (end + 4095) & ~4095
    link = len(data) - text
    if link < 304:
        raise ValueError("truncated link-edit segment")
    p = segment(b"__TEXT", BASE, text, 0, text, 5, 2)
    section(p, b"__text", b"__TEXT", BASE + ENTRY, code, ENTRY, 2, 0x80000400)
    section(p + 80, b"__const", b"__TEXT", BASE + pool, constants, pool, 0, 0)
    p = segment(b"__DATA", BASE + text, DATA_SIZE, text, 0, 3, 1)
    section(p, b"__bss", b"__DATA", BASE + text, BSS, 0, 3, 1)
    segment(b"__LINKEDIT", BASE + text + DATA_SIZE, link, text, link, 1, 0)

    expect(read("10I", command(0x80000022, 48)), (0,) * 8 + (text, 48))
    expect(read("4I", command(2, 24)), (text + 48, 2, text + 80, 32))
    expect(read("18I", command(11, 80)), (0, 0, 0, 2, 2) + (0,) * 13)
    expect(read("I20s", command(14, 32)), (12, b"/usr/lib/dyld".ljust(20, b"\0")))
    expect(read("4I", command(50, 24)), (1, 11 << 16, 11 << 16, 0))
    expect(read("QQ", command(0x80000028, 24)), (ENTRY, 0))
    expect(read("4I32s", command(12, 56)),
           (24, 0, 65536, 65536, b"/usr/lib/libSystem.B.dylib".ljust(32, b"\0")))
    uuid_at = command(27, 24)
    signature, size = read("II", command(29, 16))
    expect(cursor, 32 + 856)
    expect(data[cursor:ENTRY], bytes(ENTRY - cursor))
    expect(signature, text + 112)
    # Two exact export paths, ULEB128 addresses 1024 and 0, and both
    # public nlist_64 definitions. No external bindings or relocations.
    expect(data[text:text + 48],
           b"\0\1_\0\5\0\2main\0\x21_mh_execute_header\0\x26"
           b"\3\0\x80\x08\0\2\0\0\0" + bytes(6))
    expect(read("IBBHQ", text + 48), (2, 15, 1, 0, BASE + ENTRY))
    expect(read("IBBHQ", text + 64), (8, 15, 1, 16, BASE))
    expect(data[text + 80:signature], b" \0_main\0__mh_execute_header".ljust(32, b"\0"))
    expect(data[end:text], bytes(text - end))
    expect(data[pool], 0)
    expect(data[end - 1], 0)

    # Check actual instruction operands independently of signature validity.
    def relative(at, opcode):
        expect(data[at:at + len(opcode)], opcode)
        field = at + len(opcode)
        return field + 4 + read("i", field)[0]

    expect(data[ENTRY:ENTRY + 25], bytes.fromhex("5541544155415641574989e74189fe85ff740341ffce4989f5"))
    expect(relative(ENTRY + 25, b"\x4c\x8d\x25"), text)
    main = relative(ENTRY + 32, b"\xe8")
    if not ENTRY + 256 <= main <= pool - 13:
        raise ValueError("entry call outside user code")
    expect(data[main:main + 11], bytes.fromhex("554889e54881ec00020000"))
    expect(data[ENTRY + 37:ENTRY + 55], bytes.fromhex("31c00fb6c04c89fc415f415e415d415c5dc3"))
    expect(relative(0x45F, b"\x48\x8d\x05"), pool)
    for site, number in SYSCALLS.items():
        expect(data[site:site + 7], b"\xb8" + struct.pack("<I", 0x2000000 | number) + b"\x0f\x05")
    return pool, text, uuid_at, signature, size


def verify_image(data):
    """Return the first constant and __DATA offsets after validating the image."""
    pool, text, uuid_at, signature, size = verify_layout(data)
    verify_signature(data, text, uuid_at, signature, size)
    return pool, text


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python3 inspect_image.py EXECUTABLE...")
    for filename in sys.argv[1:]:
        verify_image(Path(filename).read_bytes())
        print(f"Verified Oil x86_64 Mach-O layout and ad hoc signature for {filename}")
