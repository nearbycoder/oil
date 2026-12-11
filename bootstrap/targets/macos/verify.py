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


def verify_tampering(data):
    # Mutate the header, instructions, payload, segment padding, link-edit
    # bytes, identity, and final digest separately. Check signature coverage
    # independently of the structural assertions in verify_image.
    text_size = 16384
    signature = text_size + 112
    for index in (0, 767, 768, 848, 4095, 4096, 8192, 12288, signature - 1,
                  signature, signature + 112, len(data) - 1):
        damaged = bytearray(data)
        damaged[index] ^= 1
        try:
            verify_signature(damaged, text_size, signature, len(data) - signature)
        except ValueError:
            continue
        raise AssertionError(f"undetected mutation at {index}")


def verify_image(data, payload=None, status=None):
    """Check layout independently from the Oil writer before interpreting bytes."""
    def read(fmt, start):
        return struct.unpack_from("<" + fmt, data, start)

    base = 1 << 32
    # The compiled backend has a variable-length text section and a pool
    # of NUL-terminated literals. The small writer has a fixed 80-byte entry.
    small = payload is not None
    size = 80 if small else read("Q", 32 + 72 + 72 + 40)[0]
    if size < 80 or size % 4:
        raise ValueError("invalid entry length")
    constant_start = 768 + size
    if not small:
        length = read("Q", 32 + 72 + 72 + 80 + 40)[0]
        payload = data[constant_start:constant_start + length]
        expect(len(payload), length)
    text_size = (constant_start + len(payload) + 16383) // 16384 * 16384
    link_size = len(data) - text_size
    expect(read("8I", 0), (0xFEEDFACF, 0x0100000C, 0, 2, 11, 680, 0x200085, 0))
    offsets = []
    cursor = 32
    for command, cmdsize in [(25, 72), (25, 232), (25, 72), (0x80000022, 48), (2, 24),
                          (11, 80), (14, 32), (50, 24), (0x80000028, 24), (12, 56),
                          (29, 16)]:
        expect(read("II", cursor), (command, cmdsize))
        offsets.append(cursor + 8)
        cursor += cmdsize
    expect(cursor, 32 + 680)
    expect(data[cursor:768], bytes(768 - cursor))
    for i, segment in enumerate([
        (b"__PAGEZERO", 0, base, 0, 0, 0, 0, 0, 0),
        (b"__TEXT", base, text_size, 0, text_size, 5, 5, 2, 0),
        (b"__LINKEDIT", base + text_size, link_size, text_size, link_size, 1, 1, 0, 0),
    ]):
        name, *fields = read("16s4Q4I", offsets[i])
        expect((name.rstrip(b"\0"), *fields), segment)
    for i, (name, offset, expected_size, align, attrs) in enumerate([
        (b"__text", 768, size, 2, 0x80000400),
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
    expect(read("QQ", offsets[8]), (768, 0))
    expect(read("4I32s", offsets[9]),
           (24, 0, 65536, 65536, b"/usr/lib/libSystem.B.dylib".ljust(32, b"\0")))
    signature, length = read("II", offsets[10])
    expect(signature, text_size + 112)
    trie = data[text_size:text_size + 48]
    expect(trie[:7], bytes([0, 1, ord("_"), 0, 5, 0, 2]))
    expect(trie[7:12], b"main\0")
    expect(trie[13:32], b"_mh_execute_header\0")
    expect(trie[trie[12]:trie[12] + 5], bytes([3, 0, 0x80, 6, 0]))
    expect(trie[trie[32]:trie[32] + 4], bytes([2, 0, 0, 0]))
    expect(read("IBBHQ", text_size + 48), (2, 15, 1, 0, base + 768))
    expect(read("IBBHQ", text_size + 64), (8, 15, 1, 16, base))
    expect(data[text_size + 80:signature],
           b" \0_main\0__mh_execute_header".ljust(32, b"\0"))
    if small:
        # The only variable instruction fields are the two unsigned immediates.
        expect(read("20I", 768), (
            0x10000289, 0xD280000A | (len(payload) << 5), 0xB400016A, 0xD2800020,
            0xAA0903E1, 0xAA0A03E2, 0xD2800090, 0xD4001001, 0x540000E2, 0xB4000100,
            0x8B000129, 0xEB00014A, 0x54FFFEE1, 0x52800000 | (status << 5),
            0xD65F03C0, 0x7100101F, 0x54FFFE60, 0x52800040, 0xD65F03C0, 0xD503201F,
        ))
    expect(data[constant_start:constant_start + len(payload)], payload)
    expect(data[constant_start + len(payload):text_size], bytes(text_size - constant_start - len(payload)))
    verify_signature(data, text_size, signature, length)
    return constant_start, payload


def verify_failures(tmp, command):
    src = tmp / "rejected.oil"
    dest = tmp / "forbidden"
    for source, diagnostic in [
        (b"", b"expected fn main()"),
        (b"fn main2()->unit {}", b"expected fn main()"),
        (b"fn main()->u64 { 0 }", b"expected -> unit"),
        (b"fn main()->unit needs {fs} {}", b"expected stdout or native"),
        (b"fn main()->unit needs {stdout,stdout} {}", b"duplicate effect"),
        (b"fn main()->unit needs {native,stdout,} {}", b"invalid effect list"),
        (b"fn main()->unit {print(1)}", b"missing stdout effect"),
        (b"fn main()->unit {process_exit(0)}", b"missing native effect"),
        (b"fn main()->unit needs{native}{process_exit(1);process_exit(0)}",
         b"statement after process_exit"),
        (b"fn main()->unit needs{stdout}{print(1) print(2)}", b"expected ; or }"),
        (b"fn main()->unit needs{stdout}{println(1)}", b"expected print, write"),
        (b"fn main()->unit needs{stdout}{write(-2)}", b"expected an unsigned"),
        (b"fn main()->unit needs{stdout}{print(18446744073709551616)}", b"integer overflow"),
        (b'fn main()->unit needs{stdout}{print("', b"unexpected end of input"),
        (b'fn main()->unit needs{stdout}{print("\\x00")}', b"unsupported escape"),
        (b'fn main()->unit needs{stdout}{print("\0")}', b"control character"),
        (b"fn main()->unit{} fn f()->unit{}", b"trailing source"),
        (b"fn main()->unit{} //\0", b"NUL in comment"),
        (b'fn main()->unit needs{stdout}{print("' + b"x" * 65535 + b'")}', b"stdout exceeds"),
        (b"fn main()->unit{} //" + b"x" * 131072, b"source read errno 27"),
    ]:
        src.write_bytes(source)
        r = subprocess.run([*command, src, "-o", dest], capture_output=True, timeout=15)
        expect((r.returncode, r.stdout, dest.exists()), (2, b"", False))
        if not r.stderr.startswith(diagnostic):
            raise AssertionError((r.stderr, diagnostic))
    dest.write_bytes(b"untouched")
    r = subprocess.run([*command, "hello.oil", "-o", dest], capture_output=True, timeout=15)
    expect((r.returncode, dest.read_bytes()), (2, b"untouched"))
    dest.unlink()


def exercise_entry(tmp, runner, image, expected, status, mode):
    """Run ARM64 instructions with a Linux write stub in place of the Darwin trap.

    The test wrapper has no loader or system libraries. Its entry calls the
    generated main and exits via Linux exit(2). Only the svc instruction in
    the copied function changes. A non-linking branch preserves the caller.
    """
    entry, function, stub = 128, 768, 160
    trap = function + 28
    resume = trap + 4
    base = 0x400000
    data = bytearray(848 + len(expected))
    data[function:] = image[function:len(data)]
    struct.pack_into("<16sHHIQQQIHHHHHH", data, 0, b"\x7fELF\x02\x01\x01", 2, 183,
                     1, base + entry, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    struct.pack_into("<IIQQQQQQ", data, 64, 1, 5, 0, base, base, len(data), len(data), 65536)

    def branch(start, end, link=False):
        return (0x94000000 if link else 0x14000000) | (((end - start) // 4) & 0x3FFFFFF)

    # Clear the interrupted flag, call main, then Linux exit(w0).
    struct.pack_into("<4I", data, entry, 0xD280000C, branch(entry + 4, function, True),
                     0xD2800BA8, 0xD4000001)
    struct.pack_into("<I", data, trap, branch(trap, stub))
    if mode == "zero":
        words = [0xD2800000, 0xAB1F03FF]  # x0 = 0, clear carry
    elif mode == "error":
        words = [0xD28000A0, 0xEB00001F]  # x0 = EIO, set carry
    else:
        words = []
        if mode == "retry":
            # Interrupt the first write with EINTR, then cap writes to seven bytes.
            words += [0xB50000AC, 0xD280002C, 0xD2800080, 0xEB00001F,
                      branch(stub + 16, resume), 0xD28000EB, 0xEB0B005F, 0x9A8B9042]
        # Linux write(x0,x1,x2), clear carry, clobber argument registers.
        words += [0xD2800808, 0xD4000001, 0xAB1F03FF, 0xD2800001, 0xD2800002]
    words.append(branch(stub + len(words) * 4, resume))
    struct.pack_into(f"<{len(words)}I", data, stub, *words)
    program = tmp / "test-arm-entry"
    program.write_bytes(data)
    program.chmod(0o700)
    actual = subprocess.run([*runner, program], capture_output=True, timeout=10)
    if mode in ("zero", "error") and expected:
        expected, status = b"", 2
    expect((actual.returncode, actual.stdout, actual.stderr), (status, expected, b""))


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
        if i == 0:
            verify_tampering(data)
        if arch == "arm64":
            exercise_entry(tmp, runner, data, oracle.stdout, oracle.returncode, "normal")
            if i in (0, 2, 5):
                for mode in ("retry", "zero", "error"):
                    exercise_entry(tmp, runner, data, oracle.stdout, oracle.returncode, mode)
        other = tmp / f"apple-{'x64' if arch == 'arm64' else 'arm64'}-{i}"
        if other.exists():
            expect(data, other.read_bytes())
    verify_failures(tmp, command)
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
