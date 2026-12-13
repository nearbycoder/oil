"""Loopback clients and process fault injection for the freestanding server."""

import hashlib
import resource
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "core"))
from oracle import EDIT, HEADER, replay
sys.path.pop(0)

FIXTURE = (HERE.parent / "events/v1.bin").read_bytes()
TRACE = "74c258a618dbafbda442b25612db3e107529a44a20d117eeb7379a89539c0b5b"
LENGTH = struct.Struct(">I")
U32 = struct.Struct("<I")
U64 = struct.Struct("<Q")


def recording(body, seed=42):
    assert len(body) % EDIT.size == 0
    return HEADER.pack(b"OTRP", 1, EDIT.size, seed, len(body) // EDIT.size) + body


def stop(number, tick=0):
    return EDIT.pack(number, tick, 1, number % 16, 5, 7, 0)


def ack(number):
    return b"A" + U32.pack(number)


def error(code):
    return b"!" + U32.pack(code)


def frame(data):
    return LENGTH.pack(len(data)) + data


def read_exact(peer, size):
    data = bytearray()
    while len(data) < size:
        chunk = peer.recv(size - len(data))
        assert chunk, ("early EOF", len(data), size)
        data.extend(chunk)
    return bytes(data)


def receive(peer):
    size, = LENGTH.unpack(read_exact(peer, 4))
    assert 0 < size <= 524293, size
    return read_exact(peer, size)


def call(peer, data):
    peer.sendall(frame(data))
    return receive(peer)


def subscribe(peer):
    reply = call(peer, b"S")
    assert reply[:1] == b"S" and len(reply) == 9 and any(reply[1:]), reply
    return reply[1:]


def quiet(peer):
    assert not select.select([peer], [], [], 0.06)[0], "unexpected subscriber output or EOF"


def check_hashes(peer, data):
    trace = call(peer, b"H")
    expected = list(replay(data))
    assert trace[:5] == b"H" + U32.pack(len(expected))
    assert len(trace) == 5 + 8 * len(expected)
    digest = hashlib.sha256()
    for tick, value in enumerate(expected):
        actual, = U64.unpack_from(trace, 5 + tick * 8)
        assert actual == value, (tick, actual, value)
        digest.update(b"%d\n" % actual)
    if data == FIXTURE:
        assert len(expected) == 9977 and digest.hexdigest() == TRACE


def connect(port, slow=False):
    peer = socket.socket()
    peer.settimeout(6)
    if slow:
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    peer.connect(("127.0.0.1", port))
    return peer


@contextmanager
def running(command, folder, crash=False):
    proc = subprocess.Popen(command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert select.select([proc.stdout], [], [], 8)[0], "no port from server"
        line = proc.stdout.readline()
        assert line.rstrip().isdigit(), (line, proc.poll())
        yield int(line), proc
        if crash:
            assert proc.wait(6) == -signal.SIGXFSZ
        else:
            assert proc.poll() is None, proc.returncode
    finally:
        proc.kill()
        out, err = proc.communicate(timeout=6)
        assert not out and (crash or not err), (out, err)


def transactions(command, folder):
    path = folder / "transit.bin"
    tmp = folder / ".oil.tmp"
    first, second = stop(1), stop(2)
    route = EDIT.pack(3, 1, 2, 0, 1, 2, 0)
    dwell = EDIT.pack(4, 1, 3, 0, 12, 0, 0)
    two = recording(first + second)
    three = recording(first + second + route)
    four = recording(first + second + route + dwell)
    with running(command, folder) as (port, _), connect(port) as client, connect(port) as feed:
        token = subscribe(feed)
        assert receive(feed) == recording(b"") == path.read_bytes()
        check_hashes(client, recording(b""))
        assert call(client, b"E" + first) == ack(1)
        assert path.read_bytes() == receive(feed) == recording(first)
        # An overlapping batch acknowledges the last submitted ID.
        assert call(client, b"E" + first + second) == ack(2)
        assert path.read_bytes() == receive(feed) == two
        inode = path.stat().st_ino
        assert call(client, b"E" + first) == ack(1)
        assert call(client, b"E" + first + second) == ack(2)
        for data, code in [
            (b"", 22), (b"?", 22), (b"G!", 22), (b"E", 22), (b"E" + route[:-1], 22),
            (b"E" + stop(0), 9), (b"E" + dwell, 9), (b"E" + first + route, 9),
            (b"E" + route + route, 9), (b"E" + stop(1, 1), 19),
            (b"E" + first + second[:-1] + b"\1", 19),
            (b"E" + route[:-2] + b"\1\0", 11),
            (b"E" + EDIT.pack(3, 1, 2, 0, 1, 15, 0), 15),
            (b"E" + EDIT.pack(3, 1, 3, 0, 1, 0, 0), 17),
            (b"E" + route + stop(4, 0), 10),
            (b"E" + route + EDIT.pack(4, 1, 1, 0, 32, 0, 0), 13),
        ]:
            answer = call(client, data)
            assert answer == error(code), (data, answer, code)

        # A real replacement failure must roll back the validation masks
        # as well as the bytes, and leave the exclusive temp name alone.
        tmp.write_bytes(b"busy")
        assert call(client, b"E" + route) == error(256 + 17)
        assert tmp.read_bytes() == b"busy"
        assert call(client, b"E" + second) == ack(2)
        tmp.unlink()
        assert call(client, b"E" + EDIT.pack(3, 1, 3, 0, 1, 0, 0)) == error(17)
        assert path.stat().st_ino == inode
        assert path.read_bytes() == call(client, b"G") == two
        check_hashes(client, two)
        quiet(feed)
        # Keep a partial frame open across another client's commit.
        with connect(port) as stalled:
            stalled.sendall(frame(b"E" + stop(3))[:-1])
            assert call(client, b"E" + route) == ack(3)
            assert path.read_bytes() == receive(feed) == three
            stalled.shutdown(socket.SHUT_WR)
            assert stalled.recv(1) == b""
        # Give up the reply after submitting a *complete* request.
        with connect(port) as lost:
            lost.sendall(frame(b"E" + dwell))
        assert receive(feed) == path.read_bytes() == four
        assert call(client, b"C" + token) == b"C" + struct.pack("<II", 0, len(four))
        assert feed.recv(1) == b""

    # The client never saw A4. A retry is safe after SIGKILL.
    with running(command, folder) as (port, _), connect(port) as client, connect(port) as feed:
        subscribe(feed)
        assert receive(feed) == four
        assert call(client, b"E" + dwell) == ack(4)
        assert call(client, b"E" + route) == ack(3)
        assert call(client, b"E" + route[:-2] + b"\1\0") == error(19)
        assert call(client, b"G") == path.read_bytes() == four
        quiet(feed)
        check_hashes(client, four)


def interrupted(command, folder):
    path = folder / "transit.bin"
    tmp = folder / ".oil.tmp"
    old = recording(FIXTURE[16:112])
    with running(command, folder, crash=True) as (port, proc), connect(port) as client:
        # Stop in the kernel after writing 15 bytes of record 7 to
        # .oil.tmp. The process has no chance to clean up or send A.
        resource.prlimit(proc.pid, resource.RLIMIT_CORE, (0, 0))
        resource.prlimit(proc.pid, resource.RLIMIT_FSIZE, (127, 127))
        assert call(client, b"E" + old[16:]) == ack(6)
        assert path.read_bytes() == old
        client.sendall(frame(b"E" + FIXTURE[112:]))
        assert client.recv(1) == b""
    assert path.read_bytes() == old and tmp.read_bytes() == FIXTURE[:127]
    with running(command, folder) as (port, _), connect(port) as client:
        assert not tmp.exists()
        assert call(client, b"G") == old
        assert call(client, b"E" + old[-16:]) == ack(6)
        assert call(client, b"E" + FIXTURE[16:]) == ack(10000)
        assert path.read_bytes() == FIXTURE
        check_hashes(client, FIXTURE)

    tmp.write_bytes(old)  # Even a decodable stale candidate must lose.
    with running(command, folder) as (port, _), connect(port) as client:
        assert not tmp.exists()
        assert call(client, b"G") == FIXTURE
        assert call(client, b"E" + FIXTURE[16:]) == ack(10000)
        assert call(client, b"E" + FIXTURE[16:32]) == ack(1)
        assert path.read_bytes() == FIXTURE
        check_hashes(client, FIXTURE)


def recovery_cases(command, folder):
    path = folder / "transit.bin"
    tmp = folder / ".oil.tmp"
    good = recording(stop(1), seed=7)
    tmp.write_bytes(good)
    proc = subprocess.run(command, cwd=folder, capture_output=True, timeout=6)
    assert proc.returncode == 2 and not proc.stdout and b"cannot recover" in proc.stderr
    assert tmp.read_bytes() == good and not path.exists()
    tmp.unlink()
    for length in range(1, 16):
        path.write_bytes(good + stop(2)[:length])
        with running(command, folder) as (port, _), connect(port) as client:
            assert call(client, b"G") == path.read_bytes() == good
            assert call(client, b"E" + stop(2)) == ack(2)
            assert path.read_bytes() == recording(stop(1) + stop(2), seed=7)
    for invalid in (b"", good[:15], good[:-1], good + stop(2), good[:4] + b"\2" + good[5:],
                    good[:-1] + b"\1", recording(stop(2)) + b"tail"):
        path.write_bytes(invalid)
        tmp.write_bytes(good)
        proc = subprocess.run(command, cwd=folder, capture_output=True, timeout=6)
        assert proc.returncode == 2 and not proc.stdout and b"cannot recover" in proc.stderr
        assert path.read_bytes() == invalid and tmp.read_bytes() == good


def pressure(command, folder):
    path = folder / "transit.bin"
    path.write_bytes(FIXTURE)
    with running(command, folder) as (port, _), connect(port) as client, \
            connect(port, slow=True) as slow, connect(port) as fast:
        token = subscribe(slow)
        # Leave the initial snapshot and all pushes unread.
        subscribe(fast)
        assert receive(fast) == FIXTURE
        body = FIXTURE[16:]
        for number in range(10001, 10065):
            event = stop(number, 9999)
            body += event
            assert call(client, b"E" + event) == ack(number)
            assert receive(fast) == recording(body)

        reply = call(client, b"C" + token)
        assert reply[:1] == b"C", reply
        remaining, sent_size = struct.unpack("<II", reply[1:])
        # Require an actual unsent suffix of an *older* snapshot.
        assert remaining and sent_size < len(recording(body)), (remaining, sent_size)
        with connect(port) as resumed:
            assert subscribe(resumed) != token
            assert receive(resumed) == recording(body)
            assert call(client, b"C" + token) == error(116)
            event = stop(10065, 9999)
            assert call(client, b"E" + event) == ack(10065)
            assert receive(fast) == receive(resumed) == path.read_bytes() == recording(body + event)
        # The kernel can deliver already accepted bytes before EOF.
        while slow.recv(65536):
            pass


def boundaries(command, folder):
    body = b"".join(stop(i, 65535) for i in range(1, 32768))
    data = recording(body)
    with running(command, folder) as (port, _), connect(port) as client:
        assert call(client, b"E" + body) == ack(32767)
        assert call(client, b"E" + stop(32768, 65535)) == error(9)
        assert call(client, b"G") == data
        check_hashes(client, data)
        with connect(port) as invalid:
            invalid.sendall(LENGTH.pack(524294))
            assert invalid.recv(1) == b""
        assert call(client, b"E" + body[-16:]) == ack(32767)
    with running(command, folder) as (port, _), connect(port) as client:
        assert call(client, b"G") == data


if __name__ == "__main__":
    target, *program = sys.argv[1:]
    for test in (transactions, interrupted, recovery_cases, pressure, boundaries):
        with tempfile.TemporaryDirectory() as tmpdir:
            test(program, Path(tmpdir))
        print(target, test.__name__, "passed", flush=True)
    print(target, "10000 events, 9977 tick hashes before and after restart, SHA-256", TRACE)
