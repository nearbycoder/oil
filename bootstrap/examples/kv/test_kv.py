"""Drive the Oil key/value server over private Unix sockets on either Linux target."""
import socket
import sys
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "reactor"))
from test_local import drain, frame, marker, peer, server


GET, PUT, DELETE = 1, 2, 3
CANCEL = frame(b"\x04")
OK, INVALID, MISSING, FULL = (frame(bytes([status])) for status in range(4))


def request(op, key, value=b""):
    return frame(bytes([op, len(key)]) + key + value)


def found(value):
    return frame(b"\0" + value)


def exchange(sock, wire, expected):
    sock.sendall(wire)
    with sock.makefile("rb") as replies:
        assert replies.read(len(expected)) == expected


def pipeline(command, cases):
    with server(command, len(cases), deadline_ms=8000) as (path, _), peer(path) as sock:
        sock.sendall(b"".join(wire for wire, _ in cases))
        sock.shutdown(socket.SHUT_WR)
        drain(sock, b"".join(expected for _, expected in cases))


def validation(command):
    key = b"\0\xff"
    value = bytes(range(256))
    invalid = [
        frame(b""), frame(b"\x02"), request(0, key), request(255, key), request(PUT, b""),
        request(PUT, b"k" * 65), frame(b"\x02\x03ab"), request(GET, key, b"x"),
        request(DELETE, key, b"x"), frame(b"\x04x"), request(PUT, key, b"x" * 65537),
    ]
    pipeline(command, [
        (request(PUT, key, value), OK),
        *((wire, INVALID) for wire in invalid),
        (request(GET, b"\0\0"), MISSING),
        (request(GET, key), found(value)),
        (request(PUT, key), OK),
        (request(GET, key), found(b"")),
        (request(DELETE, key), OK),
        (request(GET, key), MISSING),
        (request(DELETE, key), MISSING),
    ])


def table(command):
    keys = [b"\0" * n for n in range(1, 65)]
    largest = bytes(range(256)) * 256
    pipeline(command, [
        *((request(PUT, key, key), OK) for key in keys),
        (request(PUT, b"extra"), FULL),
        # A maximum-size final row ends exactly where the reactor begins.
        (request(PUT, keys[-1], largest), OK),
        (request(GET, keys[-1]), found(largest)),
        (request(GET, keys[0]), found(keys[0])),
        (request(DELETE, keys[1]), OK),
        # A vacant slot before a matching key must not create a duplicate.
        (request(PUT, keys[-1], b"again"), OK),
        (request(PUT, b"extra", b"new"), OK),
        (request(GET, keys[-1]), found(b"again")),
        (request(GET, keys[1]), MISSING),
        (request(GET, b"extra"), found(b"new")),
        (request(PUT, b"overflow"), FULL),
    ])


def clients(command):
    with server(command, 19, deadline_ms=8000) as (path, _), ExitStack() as stack:
        clients = []
        for i in range(16):
            sock = stack.enter_context(peer(path))
            exchange(sock, request(PUT, bytes([i]), b"old"), OK)
            clients.append(sock)
        key = b"\x07"
        split = request(PUT, key, b"new")
        clients[0].sendall(split[:2])
        with peer(path) as queued:
            queued.sendall(request(GET, key))
            cancelled = clients.pop(7)
            cancelled.sendall(CANCEL)
            drain(cancelled, b"")
            # The queued client takes the cancelled slot. The split PUT
            # cannot affect its first read until the rest of the frame arrives.
            with queued.makefile("rb") as replies:
                assert replies.read(len(found(b"old"))) == found(b"old")
            exchange(clients[0], split[2:], OK)
            queued.sendall(request(GET, key))
            drain(queued, found(b"new"))
        for sock in clients:
            drain(sock, b"")


def disconnects(command):
    partial = request(PUT, b"k", b"unfinished")[:-1]
    with server(command, 3) as (path, proc):
        with peer(path) as fast:
            exchange(fast, request(PUT, b"k", b"safe"), OK)
            for broken in (b"\0\0", partial):
                with peer(path) as bad:
                    bad.sendall(broken)
                    bad.shutdown(socket.SHUT_WR)
                    drain(bad, b"")
            with peer(path) as bad:
                bad.sendall((65602 + 1).to_bytes(4, "big"))
                drain(bad, b"")
            with peer(path) as stalled:
                stalled.sendall(partial)
                fast.sendall(request(GET, b"k"))
                fast.shutdown(socket.SHUT_WR)
                drain(fast, found(b"safe"))
                marker(proc, b"timeout")
                drain(stalled, b"")
        with peer(path) as fresh:
            fresh.sendall(request(GET, b"k"))
            drain(fresh, found(b"safe"))


def backpressure(command):
    key = bytes(range(64))
    old = bytes(range(256)) * 256
    new = old[::-1]
    before, after = found(old), found(new)
    # Queue more full replies than the socket can hold, even with a large
    # kernel send buffer. Only one additional reply can be in progress.
    with socket.socket(socket.AF_UNIX) as probe:
        count = probe.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF) // len(before) + 4
    with server(command, count + 3, deadline_ms=8000) as (path, _):
        with peer(path) as slow, peer(path) as fast:
            exchange(fast, request(PUT, key, old), OK)
            slow.sendall(request(GET, key) * count)
            assert slow.recv(1) == before[:1]
            fast.sendall(request(PUT, key, new) + request(GET, key))
            fast.shutdown(socket.SHUT_WR)
            drain(fast, OK + after)
            # Each response must be one whole snapshot. The exact point
            # where the pipeline switches versions depends on scheduling.
            with slow.makefile("rb") as replies:
                assert replies.read(len(before) - 1) == before[1:]
                changed = False
                for i in range(1, count):
                    reply = replies.read(len(before))
                    if reply == after:
                        changed = True
                    else:
                        assert not changed and reply == before, f"invalid snapshot {i}"
                assert changed and replies.read(1) == b""

    # This time never drain the writer until its deadline. An unread
    # DELETE behind the blocked GETs must disappear with the connection.
    with server(command, count + 2) as (path, proc), peer(path) as slow:
        exchange(slow, request(PUT, key, old), OK)
        slow.sendall(request(GET, key) * count + request(DELETE, key))
        marker(proc, b"timeout")
        prefix = bytearray()
        try:
            while chunk := slow.recv(65536):
                prefix.extend(chunk)
        except ConnectionResetError:
            # Linux can report a reset after the queued bytes when closing
            # a socket with unread pipelined input.
            pass
        assert 0 < len(prefix) < count * len(before)
        assert prefix == (before * count)[:len(prefix)]
        # Only complete frames counted against the server's reply budget.
        remaining = count - len(prefix) // len(before)
        with peer(path) as fresh:
            fresh.sendall(request(GET, key) + request(GET, b"other") * remaining)
            drain(fresh, before + MISSING * remaining)


def replacement(command):
    with server(command, 2, replaced=True) as (path, _), peer(path) as sock:
        exchange(sock, request(PUT, b"k", b"v"), OK)
        path.unlink()
        path.write_bytes(b"keep")
        sock.sendall(request(GET, b"k"))
        drain(sock, found(b"v"))


if __name__ == "__main__":
    validation(sys.argv[1:])
    table(sys.argv[1:])
    clients(sys.argv[1:])
    disconnects(sys.argv[1:])
    backpressure(sys.argv[1:])
    replacement(sys.argv[1:])
