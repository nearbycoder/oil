"""Exercise synchronized component publication and both store profiles on Linux."""
import argparse
from hashlib import sha256
from pathlib import Path
import json
import os
import platform
import re
import runpy
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
COMPONENTS = HERE.parent / "components"
STORE = BOOT / "lib/store"
NAME = "file_replace_sync_at"
CPU = {"x86_64": "x64", "aarch64": "arm64"}
QEMU = {"arm64": "QEMU_AARCH64", "x64": "QEMU_X86_64"}


def syscall_templates(folder, assemble):
    source = (BOOT / "oil.oil").read_text()
    match = re.findall(r'builtin\("file_replace_sync_at", 111, 5, 17, "([a-f0-9]+)", "([a-f0-9]+)"\)', source)
    assert len(match) == 1
    blobs = dict(zip(CPU.values(), map(bytes.fromhex, match[0])))
    if assemble:
        for triple, arch in CPU.items():
            obj, binary = folder / (arch + ".o"), folder / (arch + ".bin")
            subprocess.run(["clang", "-target", triple + "-linux-gnu", "-c",
                            HERE / f"linux-{arch}.s", "-o", obj], check=True)
            subprocess.run(["llvm-objcopy", "-O", "binary", "--only-section=.text",
                            obj, binary], check=True)
            assert binary.read_bytes() == blobs[arch], arch
    return blobs


def run(cmd, folder, code=0):
    p = subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    assert p.returncode == code and not p.stderr, (cmd, p.returncode, p.stdout[:200], p.stderr[:200])
    return p.stdout


def check_effects(compiler, folder):
    path = folder / "bad.oil"
    for caps, call, why in [
        ("native", "let n = file_replace_sync_at(0,0,1);", "missing effect"),
        ("fs", "let n = file_replace_sync_at(0,0,1);", "missing effect"),
        ("native, fs", "file_replace_sync_at(0,0,1);", "discarded result"),
        ("native, fs", 'let n = file_replace_sync_at("test",0,1);', "invalid arguments"),
    ]:
        path.write_text(f"fn main()->unit needs{{{caps}}}{{{call}}}")
        report = json.loads(run([*compiler, "check", "--json", "--checked", path], folder, 2))
        assert why in report["diagnostics"][0]["message"], report


def build(folder, hosts, blobs):
    # Use the existing component boundary oracle unmodified.
    components = (COMPONENTS / "probe.oil").read_text()
    assert components.count("file_replace_at(") == 2
    probe = folder / "probe.oil"
    probe.write_text(components.replace("file_replace_at(", "replace("))
    scripts = {
        "probe": [HERE / "replace.oil", probe],
        "unlocked": [HERE / "unlocked.oil"],
        "commit": [STORE / "store.oil", STORE / "durable.oil", HERE / "commit.oil"],
    }
    sums = dict(line.split()[::-1] for line in (BOOT / "SHA256SUMS").read_text().splitlines())
    files = {}
    for host, prefix in hosts.items():
        path = f"seeds/oil-linux-{host}"
        assert sha256((BOOT / path).read_bytes()).hexdigest() == sums[path]
        compiler = [*prefix, BOOT / path]
        check_effects(compiler, folder)
        for task, sources in scripts.items():
            report = json.loads(run([*compiler, "check", "--json", "--all", "--checked", *sources], folder))
            assert report["ok"], report
            for target in CPU.values():
                image = folder / f"{host}-{target}-{task}"
                run([*compiler, "build", "--checked", *sources, "-o", image, "--target",
                     f"linux-{target}"], folder)
                data = image.read_bytes()
                assert data.count(blobs[target]) == 1
                assert files.setdefault((task, target), image).read_bytes() == data
    return files


def faults(arch, exe, blob):
    # Simulate EIO from the file and directory flush independently. The
    # code around each failure and every other syscall run unchanged.
    if arch == "x64":
        flush = bytes.fromhex("b84a0000000f05")
        eio = bytes.fromhex("48c7c0fbffffff")
    else:
        flush = bytes.fromhex("480a80d2010000d4")
        eio = bytes.fromhex("800080921f2003d5")
    assert len(flush) == len(eio) and blob.count(flush) == 2
    parts = blob.split(flush)
    for index in (0, 1):
        fault = parts[0] + (eio if index == 0 else flush) + parts[1]
        fault += (eio if index == 1 else flush) + parts[2]
        output = exe.with_suffix(f".fail{index}")
        output.write_bytes(exe.read_bytes().replace(blob, fault))
        output.chmod(0o700)
        yield output


def trace(arch, runner, exe, folder):
    # QEMU exposes guest syscalls, including those from the guest runtime.
    if not runner:
        return
    p = subprocess.run([*runner, "-strace", exe, "v2"], cwd=folder, capture_output=True, timeout=30)
    assert p.returncode == 0 and p.stdout == b"synced 0\n1\n", p
    lines = [s.split(" ", 1)[1] for s in p.stderr.decode().splitlines() if re.match(r"^\d+ ", s)]
    start, = [n for n, s in enumerate(lines) if re.match(r'openat\(\d+,".oil.tmp",', s)]
    directory, tmp = re.match(r'openat\((\d+),.* = (\d+)$', lines[start]).groups()
    assert directory != tmp
    ops = lines[start + 1:]
    while ops and ops[0].startswith(f"write({tmp},"):
        ops.pop(0)
    assert ops[:4] == [f"fsync({tmp}) = 0", f"close({tmp}) = 0",
                       f'renameat({directory},".oil.tmp",{directory},"state") = 0',
                       f"fsync({directory}) = 0"], (arch, ops)
    (folder / "state").unlink()


def verify(folder, hosts, blobs, files):
    components = runpy.run_path(str(COMPONENTS / "verify.py"))
    for arch, prefix in hosts.items():
        root = folder / arch
        root.mkdir(mode=0o700)
        components["check"]([*prefix, files["probe", arch]], root, cycle_timeout=120)
        path = root / "a"
        path.write_bytes(b"preserved")
        assert run([*prefix, files["unlocked", arch]], root) == b"9\n9\n"
        assert path.read_bytes() == b"preserved"
        path.unlink()
        exe = files["commit", arch]
        before, after = faults(arch, exe, blobs[arch])
        emulator = os.environ.get(QEMU[arch])
        trace(arch, [emulator] if emulator else [], exe, root)
        for version in ("v1", "v2"):
            state = root / "state"
            assert run([*prefix, exe, version], root) == b"synced 0\n1\n"
            old = state.read_bytes()
            assert run([*prefix, before, version], root) == b"rolled back 5\n1\n"
            assert list(root.iterdir()) == [state] and state.read_bytes() == old
            assert run([*prefix, after, version], root) == b"visible 5\n2\n"
            assert list(root.iterdir()) == [state] and state.read_bytes() != old
            assert run([*prefix, exe, version], root) == b"synced 0\n3\n"
            state.unlink()
        print(f"linux-{arch} --checked synchronized files and store v1/v2 passed"
              + (" including guest syscall order" if emulator else ""))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assembly", action="store_true", help="require Clang and llvm-objcopy")
    parser.add_argument("--both", action="store_true", help="require both Linux compiler hosts")
    args = parser.parse_args()
    runners = {CPU[platform.machine()]: []}
    for target, name in QEMU.items():
        if name in os.environ and os.environ[name]:
            runners.setdefault(target, [os.environ[name]])
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 or QEMU_X86_64 for the other host")
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        templates = syscall_templates(tmp, args.assembly or (shutil.which("clang") and shutil.which("llvm-objcopy")))
        verify(tmp, runners, templates, build(tmp, runners, templates))
