"""Independent byte-level checks for the macOS target proof."""
import hashlib
import struct
import subprocess


def verify_sha(tmp, command):
    data = tmp / "digest-input"
    for size in (0, 1, 3, 55, 56, 57, 63, 64, 65, 112, 119, 120, 128,
                 4095, 4096, 4097, 16384, 65535):
        value = b"abc" if size == 3 else bytes((x * 7 + 149) % 256 for x in range(size))
        data.write_bytes(value)
        actual = subprocess.check_output([*command, data], timeout=15)
        if actual != hashlib.sha256(value).digest():
            raise AssertionError(f"SHA-256 mismatch at length {size}")


def expect(got, wanted):
    if got != wanted:
        raise ValueError(f"expected {str(wanted)[:120]}, got {str(got)[:120]}")


def verify_signature(data, text_size, offset, length):
    """Check SuperBlob, CodeDirectory and every signed page including link-edit."""
    expect(len(data), offset + length)
    expect(struct.unpack_from(">6I", data, offset),
           (0xFADE0CC0, length, 1, 0, 24, 0))
    directory = offset + 24
    pages = (offset + 4095) // 4096
    expect(struct.unpack_from(">9I4B4I4Q", data, directory),
           (0xFADE0C02, length - 24, 0x20400, 0x20002, 104, 88, 0, pages, offset,
            32, 2, 0, 12, 0, 0, 0, 0, 0, 0, text_size, 1))
    expect(data[directory + 88:directory + 104], b"oil.macos.arm64\0")
    expect(length, 24 + 104 + pages * 32)
    for i in range(pages):
        page = data[i * 4096:min((i + 1) * 4096, offset)]
        slot = directory + 104 + i * 32
        expect(data[slot:slot + 32], hashlib.sha256(page).digest())


def verify_tampering(data):
    # Mutate the header, instructions, payload, segment padding, link-edit
    # bytes, identity, and final digest separately. Check signature coverage
    # independently of the structural assertions in verify_image.
    text_size = 16384
    signature = text_size + 112
    for index in (0, 856, 1023, 1024, 1104, 4095, 4096, 8192, 12288, signature - 1,
                  signature, signature + 112, len(data) - 1):
        damaged = bytearray(data)
        damaged[index] ^= 1
        try:
            verify_signature(damaged, text_size, signature, len(data) - signature)
        except ValueError:
            continue
        raise AssertionError(f"undetected mutation at {index}")


def verify_image(data, *, pixels=False):
    """Check layout independently from the Oil writer before interpreting bytes."""
    def read(fmt, start):
        return struct.unpack_from("<" + fmt, data, start)

    base = 1 << 32
    size = read("Q", 32 + 72 + 72 + 40)[0]
    if size < 80 or size % 4:
        raise ValueError("invalid entry length")
    constant_start = 1024 + size
    length = read("Q", 32 + 72 + 72 + 80 + 40)[0]
    payload = data[constant_start:constant_start + length]
    expect(len(payload), length)
    text_size = (constant_start + len(payload) + 16383) // 16384 * 16384
    link_size = len(data) - text_size
    expect(read("8I", 0), (0xFEEDFACF, 0x0100000C, 0, 2, 13, 856, 0x200085, 0))
    offsets = []
    cursor = 32
    for command, cmdsize in [(25, 72), (25, 232), (25, 152), (25, 72), (0x80000022, 48), (2, 24),
                          (11, 80), (14, 32), (50, 24), (0x80000028, 24), (12, 56),
                          (27, 24), (29, 16)]:
        expect(read("II", cursor), (command, cmdsize))
        offsets.append(cursor + 8)
        cursor += cmdsize
    expect(cursor, 32 + 856)
    expect(data[cursor:1024], bytes(1024 - cursor))
    data_segment = offsets.pop(2)
    data_size = 0x6804000 if pixels else 0x2804000
    bss_size = 0x6800008 if pixels else 0x2800008
    expect(read("16s4Q4I", data_segment),
           (b"__DATA".ljust(16, b"\0"), base + text_size, data_size, text_size, 0, 3, 3, 1, 0))
    expect(read("16s16s2Q8I", data_segment + 64),
           (b"__bss".ljust(16, b"\0"), b"__DATA".ljust(16, b"\0"),
            base + text_size, bss_size, 0, 3, 0, 0, 1, 0, 0, 0))
    for i, segment in enumerate([
        (b"__PAGEZERO", 0, base, 0, 0, 0, 0, 0, 0),
        (b"__TEXT", base, text_size, 0, text_size, 5, 5, 2, 0),
        (b"__LINKEDIT", base + text_size + data_size, link_size, text_size, link_size, 1, 1, 0, 0),
    ]):
        name, *fields = read("16s4Q4I", offsets[i])
        expect((name.rstrip(b"\0"), *fields), segment)
    for i, (name, offset, expected_size, align, attrs) in enumerate([
        (b"__text", 1024, size, 2, 0x80000400),
        (b"__const", constant_start, len(payload), 0, 0),
    ]):
        title, parent, *fields = read("16s16s2Q8I", offsets[1] + 64 + i * 80)
        expect((title.rstrip(b"\0"), parent.rstrip(b"\0")), (name, b"__TEXT"))
        expect(fields, [base + offset, expected_size, offset, align, 0, 0, attrs, 0, 0, 0])
    expect(read("10I", offsets[3]), (0,) * 8 + (text_size, 48))
    expect(read("4I", offsets[4]), (text_size + 48, 2, text_size + 80, 32))
    expect(read("18I", offsets[5]), (0, 0, 0, 2, 2) + (0,) * 13)
    expect(read("I20s", offsets[6]), (12, b"/usr/lib/dyld".ljust(20, b"\0")))
    expect(read("4I", offsets[7]), (1, 11 << 16, 11 << 16, 0))
    expect(read("QQ", offsets[8]), (1024, 0))
    expect(read("4I32s", offsets[9]),
           (24, 0, 65536, 65536, b"/usr/lib/libSystem.B.dylib".ljust(32, b"\0")))
    uuid_offset = offsets[10]
    signature, length = read("II", offsets[11])
    original = bytearray(data[:signature])
    original[uuid_offset:uuid_offset + 16] = bytes(16)
    digest = hashlib.sha256()
    for start in range(0, signature, 4096):
        digest.update(hashlib.sha256(original[start:start + 4096]).digest())
    uuid = bytearray(digest.digest()[:16])
    uuid[6] = (uuid[6] & 15) | 128
    uuid[8] = (uuid[8] & 63) | 128
    expect(data[uuid_offset:uuid_offset + 16], uuid)
    expect(signature, text_size + 112)
    trie = data[text_size:text_size + 48]
    expect(trie[:7], bytes([0, 1, ord("_"), 0, 5, 0, 2]))
    expect(trie[7:12], b"main\0")
    expect(trie[13:32], b"_mh_execute_header\0")
    expect(trie[trie[12]:trie[12] + 5], bytes([3, 0, 0x80, 8, 0]))
    expect(trie[trie[32]:trie[32] + 4], bytes([2, 0, 0, 0]))
    expect(read("IBBHQ", text_size + 48), (2, 15, 1, 0, base + 1024))
    expect(read("IBBHQ", text_size + 64), (8, 15, 1, 16, base))
    expect(data[text_size + 80:signature],
           b" \0_main\0__mh_execute_header".ljust(32, b"\0"))
    expect(data[constant_start + len(payload):text_size], bytes(text_size - constant_start - len(payload)))
    verify_signature(data, text_size, signature, length)
    return constant_start, payload
