"""Exercise both Linux images with independent loopback protocol clients."""
import base64
from contextlib import ExitStack, contextmanager
import hashlib
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT.parents[1]
sys.path.insert(0, str(ROOT.parent / "tests"))
from verify import HTTP, REQUEST, build

SOURCES = [HTTP / (s + ".oil") for s in (*REQUEST[:7], "response", "emit")]
SOURCES += [LIB / "codec" / (s + ".oil") for s in ("common", "wire", "base64")]
SOURCES += [LIB / "utf8" / (s + ".oil") for s in ("codec", "validate", "packed", "packed_scan")]
SOURCES += [LIB / "websocket/frame.oil", ROOT / "upgrade.oil", ROOT / "events.oil", ROOT / "server.oil"]

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
NONCE = b"dGhlIHNhbXBsZSBub25jZQ=="
EVENTS = b"GET /events HTTP/1.1\r\nHost: localhost\r\n"
HEALTH = b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n"


@contextmanager
def server(command, connections, timeout=3000, interval=40):
    with subprocess.Popen([*command, "0", str(connections), str(timeout), str(interval)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            assert select.select([proc.stdout], [], [], 5)[0], "server never announced port"
            port = int(proc.stdout.readline())
            assert 0 < port < 65536
            yield ("127.0.0.1", port)
            assert proc.wait(timeout=7) == 0, proc.stderr.read()
            assert not proc.stdout.read() and not proc.stderr.read()
        finally:
            if proc.poll() is None:
                proc.kill()


@contextmanager
def client(addr):
    with socket.create_connection(addr, timeout=5) as sock, sock.makefile("rb") as wire:
        yield sock, wire


def read_header(wire, status=200):
    line = wire.readline()
    assert line.startswith(f"HTTP/1.1 {status} ".encode()), line
    headers = {}
    while True:
        line = wire.readline()
        if line == b"\r\n":
            return headers
        key, value = line.rstrip(b"\r\n").split(b": ", 1)
        assert key.lower() not in headers
        headers[key.lower()] = value


def request(key=NONCE):
    return (b"GET /ws HTTP/1.1\r\nHost: localhost\r\nUpgrade: WebSocket\r\n"
            b"Connection: keep-alive, UpGrAdE\r\nSec-WebSocket-Key: " + key +
            b"\r\nSec-WebSocket-Version: 13\r\n\r\n")


def frame(op, data=b"", final=True):
    mask = os.urandom(4)
    n = len(data)
    length = bytes([128 + n]) if n < 126 else b"\xfe" + n.to_bytes(2, "big")
    return (bytes([op + 128 * final]) + length + mask +
            bytes(c ^ mask[i % 4] for i, c in enumerate(data)))


def receive(wire, op, data):
    n = len(data)
    length = bytes([n]) if n < 126 else b"\x7e" + n.to_bytes(2, "big")
    assert wire.read(1) == bytes([op + 128])
    assert wire.read(len(length)) == length
    assert wire.read(n) == data


def upgrade(sock, wire, suffix=b""):
    key = base64.b64encode(os.urandom(16))
    head = request(key)
    sock.sendall(head[:-1])
    sock.sendall(head[-1:] + suffix)
    fields = read_header(wire, 101)
    assert fields[b"upgrade"] == b"websocket" and fields[b"connection"] == b"Upgrade"
    assert fields[b"sec-websocket-accept"] == base64.b64encode(hashlib.sha1(key + GUID).digest())


def event(wire, expected):
    assert wire.readline() == f"id: {expected}\n".encode()
    assert wire.readline() == b"event: tick\n"
    assert wire.readline() == b"data: hello\n"
    assert wire.readline() == b"data: from Oil\n"
    assert wire.readline() == b"\n"


def health(addr):
    with client(addr) as (sock, wire):
        sock.sendall(HEALTH)
        assert read_header(wire)[b"content-length"] == b"3"
        assert wire.read() == b"ok\n"


def simultaneous(command):
    with server(command, 4) as addr, client(addr) as (slow, _):
        slow.sendall(b"GET /")
        with client(addr) as (events, feed), client(addr) as (ws, wire):
            events.sendall(EVENTS + b"Last-Event-ID: 40\r\n\r\n")
            headers = read_header(feed)
            assert headers[b"content-type"].startswith(b"text/event-stream")
            assert headers[b"cache-control"] == b"no-cache" and b"content-length" not in headers
            upgrade(ws, wire, frame(1, b"first") + frame(2, b"\0\xff"))
            receive(wire, 1, b"first")
            receive(wire, 2, b"\0\xff")
            event(feed, 41)
            text = "a🌍b".encode()
            ws.sendall(frame(1, text[:2], False) + frame(9, b"ping") + frame(10))
            receive(wire, 10, b"ping")
            health(addr)
            ws.sendall(frame(0, text[2:]))
            receive(wire, 1, text)
            event(feed, 42)
            blob = bytes(range(256)) * 16
            packet = frame(2, blob)
            for start in range(0, len(packet), 31):
                ws.sendall(packet[start:start + 31])
            receive(wire, 2, blob)
            reason = b"\x03\xe8bye"
            ws.sendall(frame(8, reason))
            receive(wire, 8, reason)
            assert not wire.read()


def bad_requests(command):
    req = request()
    invalid = [
        req.replace(b"GET", b"POST"), req.replace(b"1.1", b"1.0"),
        req.replace(b"Host: localhost\r\n", b""),
        req.replace(b"UpGrAdE", b"close"), req.replace(b"keep-alive", b"close"),
        req.replace(b"Upgrade: WebSocket\r\n", b""),
        req.replace(b": 13", b": 12"), req.replace(b": 13", b": 13\r\nSec-WebSocket-Version: 13"),
        req.replace(b": 13", b": 13\r\nContent-Length: 1"),
        req.replace(b": 13", b": 13\r\nTransfer-Encoding: chunked"),
        request(NONCE + b"\r\nSec-WebSocket-Key: " + NONCE),
        request(b"x"), request(NONCE[:-3] + b"R=="), request(b"!" + NONCE[1:]),
        EVENTS + b"Last-Event-ID: abc\r\n\r\n", EVENTS + b"Last-Event-ID: 1\r\nLast-Event-ID: 2\r\n\r\n",
        EVENTS + b"X-Long: " + b"x" * 4090 + b"\r\n\r\n",
    ]
    with server(command, len(invalid) + 1) as addr:
        for request_bytes in invalid:
            with client(addr) as (sock, wire):
                sock.sendall(request_bytes)
                assert read_header(wire, 400)[b"content-length"] == b"0"
        health(addr)


def bad_frames(command):
    cases = [
        (b"\x81\x00", 1002), (frame(0), 1002), (frame(9, b"", False), 1002),
        (frame(1, b"\xc0"), 1007), (frame(1, b"\xc2", False) + frame(0, b"a"), 1007),
        (frame(2, b"hi", False) + frame(1, b"text"), 1002),
        (frame(8, b"\x03\xed"), 1002), (b"\x82\xfe\x10\x01", 1009),
        (frame(2, b"a" * 4096, False) + frame(0, b"z"), 1009),
    ]
    with server(command, len(cases)) as addr:
        for packet, code in cases:
            with client(addr) as (ws, wire):
                upgrade(ws, wire)
                ws.sendall(packet)
                receive(wire, 8, code.to_bytes(2, "big"))
                assert not wire.read()


def deadlines(command):
    with server(command, 4, timeout=700) as addr, client(addr) as (slow, stalled):
        slow.sendall(HEALTH[:-1])
        with client(addr) as (ws, wire), client(addr) as (events, feed):
            upgrade(ws, wire)
            ws.sendall(frame(1, b"unfinished")[:-1])
            events.sendall(EVENTS + b"\r\n")
            read_header(feed)
            event(feed, 1)
            health(addr)
            assert not stalled.read()
            receive(wire, 8, (1001).to_bytes(2, "big"))
            assert not wire.read()
            event(feed, 2)


def capacity(command):
    with server(command, 9) as addr, ExitStack() as peers:
        feeds = []
        for _ in range(7):
            sock, wire = peers.enter_context(client(addr))
            sock.sendall(EVENTS + b"\r\n")
            read_header(wire)
            feeds.append(wire)
        with client(addr) as (ws, wire):
            upgrade(ws, wire)
            queued, reply = peers.enter_context(client(addr))
            queued.sendall(HEALTH)
            ws.sendall(frame(1, b"active"))
            receive(wire, 1, b"active")
            for feed in feeds:
                event(feed, 1)
            assert not select.select([queued], [], [], 0)[0]
            ws.sendall(frame(8))
            receive(wire, 8, b"")
        read_header(reply)
        assert reply.read() == b"ok\n"


def disconnects(command):
    # Cycle through more than the pool and runtime capacities, including
    # clients leaving in the middle of a frame and before the first tick.
    with server(command, 21) as addr:
        for _ in range(10):
            with client(addr) as (ws, wire):
                upgrade(ws, wire)
                ws.sendall(b"\x81")
            with client(addr) as (events, feed):
                events.sendall(EVENTS + b"\r\n")
                read_header(feed)
        health(addr)


def main():
    if not __debug__:
        raise RuntimeError("enable Python assertions")
    with tempfile.TemporaryDirectory() as tmp:
        unit = [*SOURCES, HTTP / "tests/assertions.oil", ROOT / "tests/unit.oil"]
        for cmd in build(Path(tmp), "unit", unit).values():
            subprocess.run(cmd, check=True, timeout=10)
        programs = build(Path(tmp), "loopback", [*SOURCES, ROOT / "examples/loopback.oil"])
        for cpu, cmd in programs.items():
            simultaneous(cmd)
            bad_requests(cmd)
            bad_frames(cmd)
            deadlines(cmd)
            capacity(cmd)
            disconnects(cmd)
            print(f"Live WebSocket and SSE clients passed on linux-{cpu}", flush=True)


if __name__ == "__main__":
    main()
