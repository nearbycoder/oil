"""Exercise the Oil example using only owner-private Unix-domain sockets."""
import select
import socket
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


LIMIT = 262144
DEADLINE_MS = 600
FRAME_SECONDS = DEADLINE_MS / 1000
WAIT = 5


def frame(payload):
    return len(payload).to_bytes(4, "big") + payload


def marker(proc, line):
    # Unbuffered stdout keeps later markers visible to select.
    expected = line + b"\n"
    end = time.monotonic() + WAIT
    seen = b""
    while len(seen) < len(expected):
        if not select.select([proc.stdout], [], [], max(0, end - time.monotonic()))[0]:
            raise AssertionError(f"timed out waiting for {expected!r}, got {seen!r}")
        chunk = proc.stdout.read(len(expected) - len(seen))
        if not chunk:
            raise AssertionError(f"server exited before {expected!r}, got {seen!r}")
        seen += chunk
    assert seen == expected, (seen, expected)


@contextmanager
def server(command, requests, *, replaced=False, deadline_ms=DEADLINE_MS):
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        path = Path(folder) / "echo.sock"
        args = [*command, path, str(requests), str(deadline_ms)]
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, bufsize=0) as proc:
            try:
                marker(proc, b"ready")
                mode = path.lstat().st_mode
                assert stat.S_ISSOCK(mode) and stat.S_IMODE(mode) == 0o600
                yield path, proc
                out, err = proc.communicate(timeout=WAIT)
                actual = proc.returncode, out, err
                if replaced:
                    assert actual == (2, b"", b"reactor error 116\n"), actual
                    assert path.read_bytes() == b"keep"
                else:
                    assert actual == (0, b"", b""), actual
                    assert not path.exists(), "listener did not remove its socket"
            finally:
                if proc.poll() is None:
                    proc.kill()


@contextmanager
def peer(path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(WAIT)
        sock.connect(str(path))
        yield sock


def drain(sock, expected, partial=False):
    """Require an exact wire reply (or a strict prefix) followed by EOF."""
    pos = 0
    while chunk := sock.recv(65536):
        assert chunk == expected[pos:pos + len(chunk)], f"unexpected reply at byte {pos}"
        pos += len(chunk)
    if partial:
        assert 0 < pos < len(expected), (pos, len(expected))
    else:
        assert pos == len(expected), (pos, len(expected))


def lifecycle(command):
    with server(command, 4) as (path, proc):
        # This example uses the one-peer API. The second peer can
        # queue a request but must wait for the stalled reader's deadline.
        start = time.monotonic()
        with peer(path) as stalled, peer(path) as queued:
            stalled.sendall(b"\x00\x00")
            batch = frame(b"") + frame(b"\x00\xff\r\n") + frame(b"third")
            queued.sendall(batch)
            queued.shutdown(socket.SHUT_WR)
            marker(proc, b"tick")
            assert not select.select([stalled, queued], [], [], 0)[0], "timer was starved"
            marker(proc, b"timeout")
            assert time.monotonic() - start >= FRAME_SECONDS / 2, "early frame timeout"
            drain(stalled, b"")
            drain(queued, batch)

        # Progress must not renew the frame deadline. Keep sending a
        # byte at a time until the deadline or two deadline intervals.
        with peer(path) as sock:
            sock.sendall(LIMIT.to_bytes(4, "big"))
            for _ in range(20):
                try:
                    if select.select([sock], [], [], FRAME_SECONDS / 10)[0]:
                        drain(sock, b"")
                        break
                    sock.sendall(b"x")
                except (BrokenPipeError, ConnectionResetError):
                    break
            else:
                raise AssertionError("partial reads renewed the frame deadline")
        with peer(path) as sock:
            retry = frame(b"fresh")
            sock.sendall(retry)
            drain(sock, retry)


def malformed(command):
    # A fresh process makes an unexpected timeout marker a test failure.
    # Neither a short header/body nor an oversized length can leak bytes
    # into the next stream.
    with server(command, 1) as (path, proc):
        for partial in (b"\x00", frame(b"short")[:-1]):
            with peer(path) as sock:
                sock.sendall(partial)
                sock.shutdown(socket.SHUT_WR)
                drain(sock, b"")
        with peer(path) as sock:
            sock.sendall((LIMIT + 1).to_bytes(4, "big"))
            drain(sock, b"")
        with peer(path) as sock:
            sock.sendall(frame(b"abandoned")[:-2])

        with peer(path) as sock:
            wire = frame(bytes(range(256)) * (LIMIT // 256))
            sock.sendall(wire[:1])
            marker(proc, b"tick")
            sock.sendall(wire[1:17])
            sock.sendall(wire[17:])
            drain(sock, wire)


def resume(command):
    # Many small writes consume kernel queue space quickly. Delay reads
    # through the timer turn, then check every resumed frame in order.
    count = 4096
    batch = b"".join(frame(i.to_bytes(2, "big")) for i in range(count))
    with server(command, count + 1) as (path, proc), peer(path) as sock:
        sock.sendall(batch)
        marker(proc, b"tick")
        # Keep the example alive through the tick even on kernels whose
        # send buffer can accommodate the whole batch.
        tail = frame(b"done")
        sock.sendall(tail)
        drain(sock, batch + tail)


def replaced_listener(command):
    # A close failure must leave a replacement file alone. The original
    # stream still completes and closes before the error reaches main.
    with server(command, 1, replaced=True) as (path, proc), peer(path) as sock:
        marker(proc, b"tick")
        path.unlink()
        path.write_bytes(b"keep")
        wire = frame(b"last")
        sock.sendall(wire)
        drain(sock, wire)


def write_deadline(command):
    # One maximum-sized frame must exceed the local default send buffer
    # to force a partial reply deterministically on this kernel.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        if probe.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF) > LIMIT:
            print("Skipping single-frame write timeout on a large-buffer kernel")
            return
    with server(command, 1) as (path, proc):
        wire = frame(b"x" * LIMIT)
        # Disconnect after the first reply byte while the rest is stuck.
        # The next connection must start at its own frame header.
        with peer(path) as sock:
            sock.sendall(wire)
            byte = sock.recv(1)
            assert byte == wire[:1]
            marker(proc, b"tick")
        with peer(path) as sock, peer(path) as queued:
            sock.sendall(wire)
            retry = frame(b"recovered")
            queued.sendall(retry)
            marker(proc, b"timeout")
            drain(sock, wire, partial=True)
            drain(queued, retry)


def exercise(command):
    lifecycle(command)
    malformed(command)
    resume(command)
    replaced_listener(command)
    write_deadline(command)


if __name__ == "__main__":
    exercise(sys.argv[1:])
