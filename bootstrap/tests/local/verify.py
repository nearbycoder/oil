"""Exercise the freestanding runtime against a temporary pathname socket only."""
import os
import platform
import socket
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def exchange(command, path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.bind(str(path))
        peer.listen()
        peer.settimeout(5)
        proc = subprocess.Popen(
            [*command, path, "x" * 108, path.with_name("absent")],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
        )
        try:
            with peer.accept()[0] as first:
                first.settimeout(3)
                assert first.recv(4096, socket.MSG_WAITALL) == bytes(range(256)) * 16
                first.sendall(b"\xff\0\x37")
                assert first.recv(3, socket.MSG_WAITALL) == b"\xff\0\x37"
            with peer.accept()[0] as second:
                second.settimeout(3)
                assert second.recv(1) == bytes([1234 & 255])
                assert second.recv(1) == b""
            out, err = proc.communicate(timeout=5)
            assert (out, err, proc.returncode) == (b"ok\n", b"", 0), (out, err, proc.returncode)
        finally:
            if proc.poll() is None:
                proc.kill()
            out, err = proc.communicate()
            if proc.returncode:
                raise RuntimeError((command, out, err, proc.returncode))


def verify():
    arch = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    targets = {arch: []}
    if arch == "linux-x64" and os.getenv("QEMU_AARCH64"):
        targets["linux-arm64"] = [os.environ["QEMU_AARCH64"]]
    elif arch == "linux-arm64" and os.getenv("QEMU_X86_64"):
        targets["linux-x64"] = [os.environ["QEMU_X86_64"]]
    # Keep the longest socket at exactly 107 pathname bytes.
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        previous = {}
        for host, runner in targets.items():
            compiler = [*runner, ROOT / "seeds" / ("oil-" + host)]
            for caps, expr in [
                ("native", 'local_connect("x")'),
                ("native", "monotonic_ms()"),
                ("native", "monotonic_ns()"),
                ("local", "local_read(1, 0, 1)"),
                ("native", "local_write(1, 0, 1)"),
                ("native", "local_close(1)"),
                ("native", "local_wait(1, 1)"),
            ]:
                bad = folder / "bad.oil"
                bad.write_text(f"fn main()->unit needs {{ {caps} }} {{ let x={expr}; }}")
                result = subprocess.run([*compiler, "check", bad], capture_output=True, timeout=5)
                assert result.returncode == 2 and b"missing effect" in result.stderr, result
            for target in ("linux-x64", "linux-arm64"):
                exe = folder / f"{host}-{target}"
                subprocess.run(
                    [*compiler, "build", HERE / "client.oil", "-o", exe, "--target", target],
                    check=True, timeout=10,
                )
                assert previous.setdefault(target, exe.read_bytes()) == exe.read_bytes()
                if target == host:
                    path = folder / ("s" * (106 - len(os.fsencode(tmp))))
                    exchange([*runner, exe], path)
                    path.unlink()
                    print(f"Verified local stream, bounds, handle lifecycle and clock on {target}")


if __name__ == "__main__":
    verify()
