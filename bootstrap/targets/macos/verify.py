"""Independent byte-level checks for the macOS target proof."""
import hashlib
import shutil
import struct
from pathlib import Path
import subprocess
import sys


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


def verify_image(data, payload, status):
    """Check layout independently from the Oil writer before interpreting bytes."""
    def read(fmt, start):
        return struct.unpack_from("<" + fmt, data, start)

    base = 1 << 32
    text_size = (848 + len(payload) + 16383) // 16384 * 16384
    link_size = len(data) - text_size
    expect(read("8I", 0), (0xFEEDFACF, 0x0100000C, 0, 2, 11, 680, 0x200085, 0))
    offsets = []
    cursor = 32
    for command, size in [(25, 72), (25, 232), (25, 72), (0x80000022, 48), (2, 24),
                          (11, 80), (14, 32), (50, 24), (0x80000028, 24), (12, 56),
                          (29, 16)]:
        expect(read("II", cursor), (command, size))
        offsets.append(cursor + 8)
        cursor += size
    expect(cursor, 32 + 680)
    expect(data[cursor:768], bytes(768 - cursor))
    for i, segment in enumerate([
        (b"__PAGEZERO", 0, base, 0, 0, 0, 0, 0, 0),
        (b"__TEXT", base, text_size, 0, text_size, 5, 5, 2, 0),
        (b"__LINKEDIT", base + text_size, link_size, text_size, link_size, 1, 1, 0, 0),
    ]):
        name, *fields = read("16s4Q4I", offsets[i])
        expect((name.rstrip(b"\0"), *fields), segment)
    for i, (name, offset, size, align, attrs) in enumerate([
        (b"__text", 768, 80, 2, 0x80000400),
        (b"__const", 848, len(payload), 0, 0),
    ]):
        title, parent, *fields = read("16s16s2Q8I", offsets[1] + 64 + i * 80)
        expect((title.rstrip(b"\0"), parent.rstrip(b"\0")), (name, b"__TEXT"))
        expect(fields, [base + offset, size, offset, align, 0, 0, attrs, 0, 0, 0])
    expect(read("10I", offsets[3]), (0,) * 8 + (text_size, 48))
    expect(read("4I", offsets[4]), (text_size + 48, 2, text_size + 80, 32))
    expect(read("18I", offsets[5]), (0, 0, 0, 2, 2) + (0,) * 13)
    expect(read("I20s", offsets[6]), (12, b"/usr/lib/dyld".ljust(20, b"\0")))
    expect(read("4I", offsets[7]), (1, 11 << 16, 11 << 16, 0))
    expect(read("QQ", offsets[8]), (768, 0))
    expect(read("4I32s", offsets[9]),
           (24, 0, 65536, 65536, b"/usr/lib/libSystem.B.dylib".ljust(32, b"\0")))
    signature, length = read("II", offsets[10])
    expect(signature, text_size + 112)
    expect(read("IBBHQ", text_size + 48), (2, 15, 1, 0, base + 768))
    expect(read("IBBHQ", text_size + 64), (8, 15, 1, 16, base))
    expect(data[text_size + 80:signature],
           b" \0_main\0__mh_execute_header".ljust(32, b"\0"))
    # The only variable instruction fields are the two unsigned immediates.
    expect(read("20I", 768), (
        0x10000289, 0xD280000A | (len(payload) << 5), 0xB400016A, 0xD2800020,
        0xAA0903E1, 0xAA0A03E2, 0xD2800090, 0xD4001001, 0x540000E2, 0xB4000100,
        0x8B000129, 0xEB00014A, 0x54FFFEE1, 0x52800000 | (status << 5),
        0xD65F03C0, 0x7100101F, 0x54FFFE60, 0x52800040, 0xD65F03C0, 0xD503201F,
    ))
    expect(data[848:848 + len(payload)], payload)
    expect(data[848 + len(payload):text_size], bytes(text_size - 848 - len(payload)))
    verify_signature(data, text_size, signature, length)


def verify_compiler(tmp, arch, runner):
    command = [*runner, tmp / f"macos-{arch}"]
    cases = [
        Path("hello.oil").read_bytes(),
        b"fn main() -> unit {}",
        b"fn main()->unit needs { native } { process_exit(257) }",
        b'fn main()->unit needs { stdout } { print(""); write(0000); print(00123) }',
        b'fn main()->unit needs { stdout, native } { print(18446744073709551615); process_exit(255) }',
        b'// comment\nfn main()->unit needs { native, stdout } {\n'
        b'write("a\\tb\\rc\\n\\\\\\\""); // mid-body\nprint("//"); process_exit(17); }',
        'fn main()->unit needs { stdout } { print("Oil 💧") }'.encode(),
    ]
    for size in (15536, 15537, 65535):
        cases.append(b'fn main()->unit needs{stdout}{write("' + b"a" * size + b'")}')
    for i, source in enumerate(cases):
        src = tmp / "case.oil"
        src.write_bytes(source)
        native = tmp / f"native-{arch}-{i}"
        image = tmp / f"apple-{arch}-{i}"
        # The established Linux backend supplies expected stdout and status.
        subprocess.run([*runner, f"../../seeds/oil-linux-{arch}", "build", src,
                        "-o", native], check=True, timeout=15)
        oracle = subprocess.run([*runner, native], capture_output=True, timeout=15)
        expect(oracle.stderr, b"")
        subprocess.run([*command, src, "-o", image], check=True, timeout=15)
        data = image.read_bytes()
        verify_image(data, oracle.stdout, oracle.returncode)
        other = tmp / f"apple-{'x64' if arch == 'arm64' else 'arm64'}-{i}"
        if other.exists():
            expect(data, other.read_bytes())
    if shutil.which("llvm-objdump"):
        first = tmp / f"apple-{arch}-0"
        listing = subprocess.check_output(
            ["llvm-objdump", "--macho", "--exports-trie", "-d", first], text=True
        )
        for symbol in ("_main", "__mh_execute_header", "svc", "ret"):
            if symbol not in listing:
                raise AssertionError(f"missing {symbol} in llvm-objdump")


if __name__ == "__main__":
    directory, arch, *runner = sys.argv[1:]
    folder = Path(directory)
    verify_sha(folder, [*runner, folder / f"sha-{arch}"])
    verify_compiler(folder, arch, runner)
    print(f"Verified ARM64 Mach-O layout, page hashes and Oil outputs from linux-{arch}")
