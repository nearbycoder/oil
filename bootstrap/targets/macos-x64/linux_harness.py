"""Run trusted generated code under Linux x64. This does not load Mach-O."""
import struct
import subprocess

from inspect_image import DATA_SIZE, ENTRY, FILE_OPEN, SYSCALLS, verify_image


def call(site, target):
    return b"\xe8" + struct.pack("<i", target - site - 5)


def stat_adapter():
    """Translate fstatat64 to Linux newfstatat with a private struct stat."""
    # Check AT_FDCWD and the no-follow bit, then translate -2 to -100
    # and 0x20 to 0x100. UD2 catches other arguments.
    code = bytes.fromhex("4883fffe750b4585d274084183fa2074020f0b48c7c79cffffff41c1e203")
    code += bytes.fromhex("524881ec900000004889e2b8060100000f05488b942490000000")
    # Convert Linux x64 offsets to Darwin user64_stat64. Give the device
    # a known 8:24 value independent of the host filesystem's encoding.
    fields = bytearray.fromhex("c702badcfeab")
    for src, dst, width in ((24, 4, 2), (16, 6, 2), (8, 8, 8), (28, 16, 4), (32, 20, 4),
                            (72, 32, 8), (80, 40, 8), (88, 48, 8), (96, 56, 8),
                            (104, 64, 8), (112, 72, 8), (48, 96, 8), (64, 104, 8), (56, 112, 4)):
        prefix = {2: b"\x66", 4: b"", 8: b"\x48"}[width]
        fields += prefix + bytes((0x8B, 0x4C, 0x24, src))  # mov cx/ecx/rcx, [rsp + src]
        fields += prefix + bytes((0x89, 0x4A, dst))        # mov [rdx + dst], cx/ecx/rcx
    code += bytes.fromhex("4885c00f88") + struct.pack("<i", len(fields))  # skip on error
    return code + fields + bytes.fromhex("4881c498000000")


def adapter(at, state, site, mode):
    """Return Darwin-style carry and positive errno from a Linux syscall."""
    number = SYSCALLS[site]
    transfer = number in (3, 4)
    if mode == "error" or (mode == "dup-error" and number == 90):
        return bytes.fromhex("b805000000f9c3")  # EIO, carry set
    if mode == "zero" and transfer:
        return bytes.fromhex("31c0c3")
    code = bytearray()
    if site == FILE_OPEN:
        # Require mode 0600 and one of the two exact Darwin flag sets.
        # Translate to Linux x64 O_NOCTTY | O_CLOEXEC [| WRONLY | CREAT | EXCL].
        # UD2 catches mismatched arguments, including a broken EINTR retry.
        code += bytes.fromhex("81fa8001000074020f0b"
                              "81fe000002017507be00010800eb0f"
                              "81fe010a020174020f0bbec1010800")
    elif number == 5:
        # Redirection accepts only read with mode 0 or exclusive create
        # with mode 0755 or 0666. Check these again on interrupted opens.
        code += bytes.fromhex("81fe00000201750b85d27526be00010800eb21"
                              "81fe010a0201751781faed010000740881fab60100007507"
                              "bec1010800eb020f0b")
    if (mode == "retry" and number != 6) or (mode == "partial" and transfer):
        # BTS records one flag per syscall beyond the generated workspace.
        code += bytes.fromhex("0fba2d") + struct.pack("<i", state - (at + len(code) + 8)) + b"\0"
        if mode == "retry":
            code += bytes.fromhex("720cbaefbeaddeb804000000f9c3")  # EINTR on first call
        else:
            code += bytes.fromhex("7307b805000000f9c3")  # EIO after first transfer
        if transfer:
            code += bytes.fromhex("4883fa077605ba07000000")  # at most seven bytes
    if number == 470:
        code += stat_adapter()
    else:
        linux = {3: 0, 4: 1, 5: 2, 6: 3, 90: 33}[number]
        code += b"\xb8" + struct.pack("<I", linux) + b"\x0f\x05"
    if number == 6 and mode in ("close-error", "partial"):
        # Report EINTR after actually closing. A retry would get EBADF.
        code += bytes.fromhex("4885c07807b804000000f9c3")
    # Clobber the secondary result register even on success. TEST clears
    # carry, and NEG/STC converts Linux's negative errno on failure.
    code += bytes.fromhex("baefbeadde4885c0790448f7d8f9c3")
    return code


def executable(path, data, mode="normal"):
    _, text = verify_image(data)
    # Preserve distances to the read-only pool and the zero-filled segment.
    # Load above 4 GiB so accidental 32-bit pointer truncation is observable.
    image = bytearray(ENTRY) + data[ENTRY:text]
    base, start = 0x123450000, 192
    struct.pack_into("<16sHHIQQQIHHHHHH", image, 0, b"\x7fELF\x02\x01\x01", 2, 62,
                     1, base + start, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    struct.pack_into("<IIQQQQQQ", image, 64, 1, 5, 0, base, base, text, text, 4096)
    struct.pack_into("<IIQQQQQQ", image, 120, 1, 6, 0, base + text, base + text,
                     0, DATA_SIZE + 4096, 4096)
    # main(argc, argv, envp). Seed rbx, rbp and r12..15, then return
    # status 254 if any marker or the stack pointer was not preserved.
    entry = bytes.fromhex("488b3c24488d742408488d54fe084889e5bb03000000"
                          "41bc0c00000041bd0d00000041be0e00000041bf0f000000")
    entry += call(start + len(entry), ENTRY)
    entry += bytes.fromhex("bffe0000004839e575204883fb03751a4983fc0c75144983fd0d750e"
                           "4983fe0e75084983ff0f750289c7b83c0000000f05")
    image[start:start + len(entry)] = entry
    # Replace only the verified seven-byte syscall sequences. A scan
    # for syscall bytes could also match arbitrary immediate values.
    stub = start + len(entry)
    for i, site in enumerate(SYSCALLS):
        body = adapter(stub, text + DATA_SIZE + 4 * i, site, mode)
        if stub + len(body) > ENTRY:
            raise ValueError("test adapter too large")
        image[site:site + 7] = call(site, stub) + b"\x90\x90"
        image[stub:stub + len(body)] = body
        stub += len(body)
    path.write_bytes(image)
    path.chmod(0o700)
    return path.resolve()


def execute(tmp, runner, data, *, args=(), stdin=b"", mode="normal", preexec_fn=None, cwd=None):
    path = executable(tmp / "linux-test", data, mode)
    result = subprocess.run([*runner, path, *args], cwd=cwd or tmp, input=stdin,
                            capture_output=True, timeout=15, umask=0o022, preexec_fn=preexec_fn)
    return result.returncode, result.stdout, result.stderr
