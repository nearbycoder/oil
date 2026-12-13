"""Check outbound Unix streams with real kernel queues and bounded fd budgets."""
import json
import os
import platform
import resource
import select
import socket
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = Path(os.getenv("OIL_SEED_DIR", HERE.parents[1] / "seeds"))
FLAGS = ["--must-use", "--strict-borrows"]


def check(compiler, folder):
    command = [*compiler, "check", "--json", "--all", *FLAGS]
    subprocess.run([*command, HERE / "client.oil"], check=True, timeout=10)
    for effect, call, message in [
        ("native", 'let h = local_try_connect("x");', "missing effect"),
        ("local", "let h = local_try_connect(0);", "invalid arguments"),
        ("local", 'local_try_connect("x");', "discarded result"),
    ]:
        bad = folder / "bad.oil"
        bad.write_text(f"fn main() -> unit needs {{ {effect} }} {{ {call} }}")
        proc = subprocess.run([*command, bad], capture_output=True, timeout=10)
        assert proc.returncode == 2, proc
        assert message in json.loads(proc.stdout)["diagnostics"][0]["message"], proc


def run(command, limit):
    def restrict():
        resource.setrlimit(resource.RLIMIT_NOFILE, (limit, limit))

    proc = subprocess.run(command, preexec_fn=restrict, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=10)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"ok\n", b""), proc


def exercise(command, folder):
    path = folder / ("s" * (106 - len(os.fsencode(folder))))
    full = folder / "full"
    own = folder / "listener"
    regular = folder / "file"
    regular.write_bytes(b"untouched")
    with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as queued, \
            socket.socket(socket.AF_UNIX) as filler:
        server.bind(str(path))
        server.listen(32)
        server.settimeout(2)
        # Linux allows one queued stream with a zero backlog. Hold that
        # connection open without accepting until the program exits.
        queued.bind(str(full))
        queued.listen(0)
        filler.settimeout(2)
        filler.connect(str(full))
        run([*command, path, full, own, "x" * 108, regular], 24)
        assert not own.exists() and regular.read_bytes() == b"untouched"
        for marker in [255, *range(16)]:
            with server.accept()[0] as peer:
                peer.settimeout(2)
                assert peer.recv(2) == bytes([marker])
                assert peer.recv(1) == b""
        # EBUSY must happen before connect, leaving no extra queued client.
        assert not select.select([server], [], [], 0)[0]
        run([*command, path], 4)
        for _ in range(2):
            with server.accept()[0] as peer:
                peer.settimeout(2)
                assert peer.recv(1) == b""


def verify():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    for arch, key in [("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")]:
        if arch != host and os.getenv(key):
            runners[arch] = [os.environ[key]]
    images = {}
    for arch, runner in runners.items():
        compiler = [*runner, SEEDS / f"oil-linux-{arch}"]
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            folder = Path(temp)
            check(compiler, folder)
            for target in ("x64", "arm64"):
                image = folder / target
                subprocess.run([*compiler, "build", *FLAGS, HERE / "client.oil", "-o", image,
                                "--target", f"linux-{target}"], check=True, timeout=10)
                data = image.read_bytes()
                assert images.setdefault(target, data) == data
            exercise([*runner, folder / arch], folder)
            print(f"Verified local_try_connect, backlog and shared slots on linux-{arch}")


if __name__ == "__main__":
    verify()
