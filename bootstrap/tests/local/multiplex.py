"""Exercise the multiplex demo using the single-peer reactor's wire fixtures."""
import socket
import sys
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "reactor"))
from test_local import LIMIT, drain, frame, marker, peer, server


def exchange(path, wire):
    with peer(path) as sock:
        sock.sendall(wire)
        sock.shutdown(socket.SHUT_WR)
        drain(sock, wire)


def progress(command):
    # A maximum-sized reply plus thousands of separately written frames
    # puts pressure on the send queue even with a large socket buffer.
    count = 4096
    large = frame(bytes(range(256)) * (LIMIT // 256))
    pipeline = b"".join(frame(i.to_bytes(2, "big")) for i in range(count))
    fragment = frame(b"split header")
    with server(command, count + 4, deadline_ms=8000) as (path, _):
        with peer(path) as slow, peer(path) as blocked:
            slow.sendall(fragment[:2])
            blocked.sendall(large + pipeline)
            assert blocked.recv(1) == large[:1]

            # Require two other peers to finish before allowing the
            # server to drain the pending reply, with no timeout marker.
            exchange(path, frame(b"") + frame(b"\xff\0fast"))
            slow.sendall(fragment[2:])
            slow.shutdown(socket.SHUT_WR)
            drain(slow, fragment)
            drain(blocked, large[1:] + pipeline)


def reuse(command):
    with server(command, 49) as (path, proc):
        with peer(path) as stalled:
            stalled.sendall(frame(b"unfinished")[:-1])
            exchange(path, frame(b"first"))
            marker(proc, b"timeout")
            drain(stalled, b"")
        # Repeated malformed requests must only terminate their own
        # streams, with no residual parser state on a recycled slot.
        for index in range(48):
            with peer(path) as bad:
                bad.sendall((LIMIT + 1).to_bytes(4, "big") if index % 2 else b"\0\0")
                bad.shutdown(socket.SHUT_WR)
                drain(bad, b"")
            exchange(path, frame(bytes([index])))


def capacity(command):
    with server(command, 9, deadline_ms=8000) as (path, _), ExitStack() as stack:
        clients = [stack.enter_context(peer(path)) for _ in range(8)]
        for index, sock in enumerate(clients):
            wire = frame(bytes([index]))
            sock.sendall(wire)
            with sock.makefile("rb") as replies:
                assert replies.read(len(wire)) == wire
        with peer(path) as queued:
            wire = frame(b"after malformed request")
            queued.sendall(wire)
            # Fail a middle slot while all eight are occupied. The queued
            # client must take its place before the others disconnect.
            bad = clients.pop(3)
            bad.sendall((LIMIT + 1).to_bytes(4, "big"))
            drain(bad, b"")
            drain(queued, wire)
        # Reaching the reply count cancels all seven remaining peers.
        for sock in clients:
            drain(sock, b"")


if __name__ == "__main__":
    progress(sys.argv[1:])
    reuse(sys.argv[1:])
    capacity(sys.argv[1:])
