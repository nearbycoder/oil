"""Private Unix-domain paths and an ephemeral IPv4 loopback listener."""
import os
import platform
import resource
import selectors
import socket
import stat
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REACTOR = ROOT / "lib" / "reactor"
DEMO = [
    ROOT / "lib" / "tasks" / "tasks.oil",
    *(REACTOR / name for name in ("timers.oil", "scheduler.oil", "reader.oil", "writer.oil", "reactor.oil")),
    ROOT / "lib" / "ascii.oil", ROOT / "lib" / "parse.oil", ROOT / "examples" / "multiplex" / "main.oil",
]


def limit():
    resource.setrlimit(resource.RLIMIT_NOFILE, (24, 24))
    os.umask(0o022)


def full_table(path, display):
    with ExitStack() as stack:
        def connect():
            sock = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            sock.settimeout(5)
            sock.connect(str(path))
            return sock

        clients = []
        for index in range(16):
            peer = connect()
            assert peer.recv(1) == bytes([index])
            clients.append(peer)
        assert display.recv(1) == b"+"
        clients[-1].sendall(b"!")
        replacement = connect()
        display.sendall(b"{")
        assert clients[7].recv(1) == b""
        clients[7] = replacement
        for index, peer in enumerate(clients):
            assert peer.recv(1) == bytes([128 + index])
            assert peer.recv(1) == b""


def exchange(command, folder):
    path = folder / ("s" * (106 - len(os.fsencode(folder))))
    occupied = folder / "existing"
    occupied.write_bytes(b"must survive")
    display_path = folder / "display"
    display_server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    display_server.bind(str(display_path))
    display_server.listen()
    display_server.settimeout(5)
    proc = subprocess.Popen([*command, path, "t" * 108, occupied, display_path], preexec_fn=limit,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def line(expected):
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ)
            assert sel.select(8), f"timeout waiting for {expected}"
            value = proc.stdout.readline()
            assert value == expected, (value, proc.stderr.read() if not value else "")

    try:
        line(b"attached\n")
        with display_server.accept()[0] as display:
            display.settimeout(5)
            for index in range(48):
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                    peer.settimeout(5)
                    peer.connect(str(path))
                    assert display.recv(1) == b"\xff"
                    byte = bytes([index])
                    peer.sendall(byte)
                    if index == 0:
                        assert display.recv(1) == byte
                    assert peer.recv(1) == byte
                    peer.shutdown(socket.SHUT_WR)
                    while chunk := peer.recv(65536):
                        assert index == 0 and not any(chunk)
            full_table(path, display)
            assert display.recv(1) == b""
        line(b"ready\n")
        info = path.lstat()
        assert stat.S_ISSOCK(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600, info
        assert info.st_uid == os.getuid()
        assert occupied.read_bytes() == b"must survive"
        for byte in [b"\0", b"\xff"]:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(5)
                connection.connect(str(path))
                connection.sendall(byte)
                assert connection.recv(1) == byte
                assert connection.recv(1) == b""
        line(b"replace\n")
        path.unlink()
        path.write_bytes(b"new occupant")
        out, err = proc.communicate(b"A", timeout=5)
        assert (proc.returncode, out, err) == (0, b"done\n", b""), (out, err, proc.returncode)
        assert path.read_bytes() == b"new occupant"
        path.unlink()
    finally:
        display_server.close()
        display_path.unlink()
        if proc.poll() is None:
            proc.kill()
        proc.communicate()


def tcp_exhaustion(command):
    def six_descriptors():
        resource.setrlimit(resource.RLIMIT_NOFILE, (6, 6))

    with subprocess.Popen(command, preexec_fn=six_descriptors, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout, selectors.EVENT_READ)
                assert sel.select(5), "timeout waiting for loopback port"
                port = int(proc.stdout.readline())
            with ExitStack() as stack:
                peers = [stack.enter_context(socket.create_connection(("127.0.0.1", port), 5))
                         for _ in range(3)]
                assert peers[0].recv(1) == b""
                for peer, byte in zip(peers[1:], (b"A", b"B")):
                    peer.sendall(byte)
                    assert peer.recv(1) == byte
                    assert peer.recv(1) == b""
            out, err = proc.communicate(timeout=5)
            assert (proc.returncode, out, err) == (0, b"", b""), (proc.returncode, out, err)
        finally:
            if proc.poll() is None:
                proc.kill()


def verify():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    if host == "x64" and os.getenv("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    elif host == "arm64" and os.getenv("QEMU_X86_64"):
        runners["x64"] = [os.environ["QEMU_X86_64"]]
    images = {}
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        for arch, runner in runners.items():
            compiler = [*runner, ROOT / "seeds" / f"oil-linux-{arch}"]
            checks = [("native", 'local_listen("x")'), ("native", "local_accept(0)"),
                      ("native", "local_try_accept(0)"), ("native", "local_poll(0, 1, 0)"),
                      ("local", "local_poll(0, 1, 0)")]
            for effect in ("network", "local"):
                checks.extend((effect, expr) for expr in ("loopback_listen(0)", "loopback_port(0)"))
            for effect, expression in checks:
                bad = folder / "bad.oil"
                bad.write_text(f"fn main()->unit needs{{{effect}}}{{let h={expression};}}")
                r = subprocess.run([*compiler, "check", bad], capture_output=True, timeout=5)
                assert r.returncode == 2 and b"missing effect" in r.stderr, r
            for name, sources in (("listener", [HERE / "server.oil"]), ("multiplex", DEMO)):
                for target in ("x64", "arm64"):
                    output = folder / f"{name}-{arch}-{target}"
                    subprocess.run([*compiler, "build", *sources, "-o", output,
                                    "--target", f"linux-{target}"], check=True, timeout=15)
                    image = output.read_bytes()
                    assert images.setdefault((name, target), image) == image
                command = [*runner, folder / f"{name}-{arch}-{arch}"]
                if name == "listener":
                    exchange(command, folder)
                    tcp_exhaustion(command)
                else:
                    subprocess.run([sys.executable, "-B", HERE / "multiplex.py", *command],
                                   preexec_fn=limit, check=True, timeout=30)
            print(f"Verified multiplexing, backpressure, stale handles and listener ownership on linux-{arch}")


if __name__ == "__main__":
    verify()
