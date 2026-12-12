"""Run trusted generated code under Linux x64. This does not load Mach-O."""
import struct
import subprocess

from inspect_image import ENTRY, SYSCALLS, WORKSPACE, verify_image


def call(site, target):
    return b"\xe8" + struct.pack("<i", target - site - 5)


def adapter(at, state, number, mode):
    """Return Darwin-style carry and positive errno from a Linux syscall."""
    transfer = number in (3, 4)
    if mode == "error":
        return bytes.fromhex("b805000000f9c3")  # EIO, carry set
    if mode == "zero" and transfer:
        return bytes.fromhex("31c0c3")
    code = bytearray()
    if number == 5:
        # Require mode 0600 and one of the two exact Darwin flag sets.
        # Translate to Linux x64 O_NOCTTY | O_CLOEXEC [| WRONLY | CREAT | EXCL].
        # UD2 catches mismatched arguments, including a broken EINTR retry.
        code += bytes.fromhex("81fa8001000074020f0b"
                              "81fe000002017507be00010800eb0f"
                              "81fe010a020174020f0bbec1010800")
    if (mode == "retry" and number != 6) or (mode == "partial" and transfer):
        # BTS records one flag per syscall beyond the generated workspace.
        code += bytes.fromhex("0fba2d") + struct.pack("<i", state - (at + len(code) + 8)) + b"\0"
        if mode == "retry":
            code += bytes.fromhex("720cbaefbeaddeb804000000f9c3")  # EINTR on first call
        else:
            code += bytes.fromhex("7307b805000000f9c3")  # EIO after first transfer
        if transfer:
            code += bytes.fromhex("4883fa077605ba07000000")  # at most seven bytes
    code += b"\xb8" + struct.pack("<I", {3: 0, 4: 1, 5: 2, 6: 3}[number]) + b"\x0f\x05"
    if number == 6 and mode in ("close-error", "partial"):
        # Report EINTR after actually closing. A retry would get EBADF.
        code += bytes.fromhex("4885c07807b804000000f9c3")
    # Clobber the secondary result register even on success. TEST clears
    # carry, and NEG/STC converts Linux's negative errno on failure.
    code += bytes.fromhex("baefbeadde4885c0790448f7d8f9c3")
    return code


def execute(tmp, runner, data, *, args=(), stdin=b"", mode="normal", preexec_fn=None):
    _, text = verify_image(data)
    # Preserve distances to the read-only pool and the zero-filled segment.
    # Load above 4 GiB so accidental 32-bit pointer truncation is observable.
    image = bytearray(ENTRY) + data[ENTRY:text]
    base, start = 0x123450000, 192
    struct.pack_into("<16sHHIQQQIHHHHHH", image, 0, b"\x7fELF\x02\x01\x01", 2, 62,
                     1, base + start, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    struct.pack_into("<IIQQQQQQ", image, 64, 1, 5, 0, base, base, text, text, 4096)
    struct.pack_into("<IIQQQQQQ", image, 120, 1, 6, 0, base + text, base + text,
                     0, WORKSPACE + 4096, 4096)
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
    stub = 512
    for i, (site, number) in enumerate(SYSCALLS.items()):
        body = adapter(stub, text + WORKSPACE + 4 * i, number, mode)
        if stub + len(body) > ENTRY:
            raise ValueError("test adapter too large")
        image[site:site + 7] = call(site, stub) + b"\x90\x90"
        image[stub:stub + len(body)] = body
        stub += len(body)
    path = tmp / "linux-test"
    path.write_bytes(image)
    path.chmod(0o700)
    result = subprocess.run([*runner, path.resolve(), *args], cwd=tmp, input=stdin,
                            capture_output=True, timeout=15, umask=0o022, preexec_fn=preexec_fn)
    return result.returncode, result.stdout, result.stderr
