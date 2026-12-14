"""Test omac's extra Darwin operations under the Linux ARM64 adapter."""
import os
from pathlib import Path
import platform
import shutil
import struct
import sys
import tempfile

MAC = Path(__file__).resolve().parents[2] / "targets/macos"
sys.path.insert(0, str(MAC))
from verify_shared import execute, route_io


def child(runner, path, args):
    # This receives the actual private Mach-O produced by run or test.
    # Check its signature and run its Darwin instructions in a second
    # adapter. The original driver waits for this process and removes it.
    image = Path(path)
    if image.stat().st_mode & 0o777 != 0o700 or image.parent.stat().st_mode & 0o077:
        raise AssertionError("launcher permissions")
    raw = image.read_bytes()
    # __DATA.vmsize includes the optional 64 MiB pixel workspace.
    pixels = struct.unpack_from("<Q", raw, 32 + 72 + 232 + 32)[0] == 0x6C04000
    with tempfile.TemporaryDirectory() as temp:
        proc = execute(Path(temp), runner, raw, args, data=None, pixels=pixels, env=os.environ)
    sys.stdout.buffer.write(proc.stdout)
    sys.stderr.buffer.write(proc.stderr)
    sys.exit(proc.returncode)


def router(tmp, runner):
    helper = tmp / "run-child"
    helper.write_text(
        f"#!{sys.executable} -IB\n"
        f"import sys\nsys.path.insert(0, {str(Path(__file__).resolve().parent)!r})\n"
        f"from adapter import child\nchild({runner!r}, sys.argv[1], sys.argv[2:])\n",
        encoding="utf-8")
    helper.chmod(0o700)
    # Model posix_spawn with clone(SIGCHLD) and execve of the host helper.
    # Preserve &pid, the image path, argv and envp across clone. Reject
    # non-NULL spawn attributes. Parent writes the 32-bit PID on success.
    # Child reuses one consumed argv slot to prepend the helper to the
    # image path and forwarded arguments. Include 1024 bytes for its path.
    path = os.fsencode(helper)
    if len(path) >= 1024:
        raise ValueError("adapter path too long")
    spawn = [
        0xB5000322, 0xAA0003E9, 0xAA0103EA, 0xAA0303EB, 0xAA0403EC,
        0xD2800220, 0xD2800001, 0xD2800003, 0xD2800004, 0xD2801B88, 0xD4000001,
        0xB40000A0, 0xB7F821C0, 0xB9000120, 0xD2800000, 0x1400010B,
        0xD1002161, 0x10000120, 0xA9002820, 0xAA0C03E2, 0xD2801BA8, 0xD4000001,
        0xD2801FA0, 0xD2800BA8, 0xD4000001, 0xD4200000,
        *struct.unpack("<256I", path.ljust(1024, b"\0")),
    ]
    at = [0xAA0003E1, 0x92800C60]  # x1 = path, x0 = AT_FDCWD
    extra = {
        7: [0xD2802088, 0xD4000001],  # wait4
        10: [0xD2800002, *at, 0xD2800468, 0xD4000001],  # unlinkat
        15: [0xAA0103E2, *at, 0xD28006A8, 0xD4000001],  # fchmodat
        20: [0xD2801588, 0xD4000001],  # getpid
        59: [0x928004A0],  # no Apple SDK on Linux, return -ENOSYS for execve
        136: [0xAA0103E2, *at, 0xD2800448, 0xD4000001],  # mkdirat
        137: [0xD2804002, *at, 0xD2800468, 0xD4000001],  # unlinkat(AT_REMOVEDIR)
        244: spawn,
    }
    def route(image, end, mode):
        rules = extra.copy()
        if mode in (15, 244):
            rules[mode] = [0x92800180]  # EACCES at chmod or spawn
        route_io(image, end, mode, extra=rules)

    return route


if __name__ == "__main__":
    if len(sys.argv) < 3 or platform.system() != "Linux":
        sys.exit("usage on Linux: adapter.py OMAC_MACH_O COMMAND [ARGS...]")
    runner = []
    if platform.machine() != "aarch64":
        qemu = os.environ.get("QEMU_AARCH64") or shutil.which("qemu-aarch64")
        if not qemu:
            sys.exit("Set QEMU_AARCH64 to an absolute qemu-aarch64 path")
        runner = [qemu]
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        proc = execute(tmp, runner, Path(sys.argv[1]).read_bytes(), sys.argv[2:],
                       data=None, env=os.environ, router=router(tmp, runner), timeout=90)
    sys.stdout.buffer.write(proc.stdout)
    sys.stderr.buffer.write(proc.stderr)
    sys.exit(proc.returncode)
