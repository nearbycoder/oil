"""Inject deterministic filesystem failures into a real cross-compiled Oil image."""
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MACOS = HERE.parents[1]
sys.path.insert(0, str(MACOS))
from verify_shared import FUNCTION, branch, execute


def inject(image, end, script):
    # Leave all Darwin argument setup and error handling in place. Replace
    # each svc with a branch through a veneer that records the actual syscall
    # number in x15 and returns via x16. The harness initializes x17 to zero.
    start = 448
    words = [
        0xB5000051, 0x10000531,  # on first trap, point x17 at the reply array
        0xF10015FF, 0x54000041, 0x39400000,  # open: trace the first pathname byte
        0xA9BE03EF, 0xA9010BE1,  # save x15,x0,x1,x2 below the caller's buffer
        0xD2800040, 0x910003E1, 0xD2800402, 0xD2800808, 0xD4000001,  # write(2,sp,32)
        0xA9410BE1, 0x910083FF,  # restore x1,x2,sp
        0xB8804620, 0xF140081F, 0x540002E0,  # ldrsw x0,[x17],4. Reject sentinel.
        0xF100001F, 0x5400020B, 0x540001A0,  # negative errno or zero
        0xF1000DFF, 0x54000060, 0xF10011FF, 0x54000121,  # transfer only for 3,4
        0xEB02001F, 0x540001C8, 0xAA0003E2,  # reject > requested, set count
        0xD1000DE0, 0x9100F1E8, 0xD4000001,  # Linux read(0,...) or write(1,...)
        0xF100001F, 0x5400006B, 0xAB1F03FF, 0xD61F0200,  # error or clear carry, ret
        0xD2800001, 0xD2800002, 0xCB0003E0, 0xF100001F, 0xD61F0200,  # clobber args, set carry
        0xD2801FA0, 0xD2800BA8, 0xD4000001,  # unexpected syscall: exit(253)
    ]
    words.extend(reply & 0xFFFFFFFF for _, reply in script)
    words.append(8192)
    for site in range(FUNCTION, end, 4):
        if struct.unpack_from("<I", image, site)[0] != 0xD4001001:
            continue
        stub = start + 4 * len(words)
        struct.pack_into("<I", image, site, branch(site, stub))
        # mov x15,x16. adr x16,site+4. b start.
        words += [0xAA1003EF, 0x10000010 | (((site - stub) // 4) << 5), branch(stub + 8, start)]
    if start + len(words) * 4 > FUNCTION:
        raise ValueError("fault script exceeds test stub space")
    struct.pack_into(f"<{len(words)}I", image, start, *words)


def trace(log):
    for number, a, b, c in struct.iter_unpack("<4Q", log):
        if number in (3, 4) and b:  # omit the non-null stack pointer
            yield number, a, c
        elif number == 6:
            yield number, a
        elif number == 90:
            yield number, a, b
        else:
            yield number, a, b, c


def cases():
    # Each entry specifies (expected syscall and arguments, scripted reply).
    # Negative replies model Darwin errors. A private fd of 19 distinguishes
    # ownership from the stdin/stdout descriptors.
    exe = (5, ord("x"), 0x1020A01, 0o755)
    dup = (90, 19, 1)
    close = (6, 19)
    opened = [(exe, -4), (exe, 19)]
    yield "redirect", 0, opened + [(dup, -4), (dup, 1), (close, 0)]
    yield "redirect", 0, [(exe, 1)]  # already stdout, do not close
    yield "redirect", 2, [(exe, -17)]
    yield "redirect", 2, opened + [(dup, -9), (close, 0)]
    yield "redirect", 2, opened + [(dup, 1), (close, -4)]

    for op, number, flags in [("read", 3, 0x1020000), ("write", 4, 0x1020A01)]:
        path = (5, ord("x"), flags, 0o600)
        first = (number, 19, 4096)
        rest = (number, 19, 4094)
        partial = [(path, -4), (path, 19), (first, 3), (rest, -4)]
        complete = partial + [(rest, 4094)]
        if op == "read":
            yield "short", 0, partial + [(rest, 0), (close, 0)]  # early EOF
            # Capacity is exhausted. Probe one byte for EOF or EFBIG.
            probe = (3, 19, 1)
            yield op, 27, complete + [(probe, 1), (close, 0)]
            complete += [(probe, -4), (probe, 0)]
        else:
            yield op, 5, partial + [(rest, 0), (close, 0)]  # no progress
        yield op, 0, complete + [(close, 0)]
        yield op, 4, complete + [(close, -4)]  # never retry close
        yield op, 13, [(path, -13)]  # no descriptor to close
        yield op, 5, partial + [(rest, -5), (close, -9)]  # retain first failure


def main(tmp):
    if len(sys.argv) == 1:
        subprocess.run([MACOS / "rebuild.sh", tmp / "bundle"], check=True)
        compiler = tmp / "bundle/oil-cross"
    else:
        compiler = Path(sys.argv[1]).resolve()
    subprocess.run([compiler, "build", HERE / "probe.oil", "-o", tmp / "probe"], check=True)
    image = (tmp / "probe").read_bytes()
    runner = []
    if platform.machine() != "aarch64":
        qemu = os.getenv("QEMU_AARCH64") or shutil.which("qemu-aarch64")
        if not qemu:
            sys.exit("Set QEMU_AARCH64 to the path of qemu-aarch64")
        runner = [qemu]
    data = bytes(range(256)) * 16 + b"\x00!"
    for i, (op, status, script) in enumerate(cases(), 1):
        run = execute(tmp, runner, image, args=[op], data=data, mode=script, router=inject)
        calls = list(trace(run.stderr))
        wanted = [call for call, _ in script]
        length = sum(reply for call, reply in script if call[0] == 4 and reply > 0)
        if run.returncode != status or calls != wanted or run.stdout != data[:length]:
            raise AssertionError(f"case {i} {op}: expected {status}, {wanted}, {length} bytes. "
                                 f"Got {run.returncode}, {calls}, {len(run.stdout)} bytes.")
    print(f"Verified {i} scripted Darwin file I/O cases on Linux ARM64")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        main(Path(directory))
