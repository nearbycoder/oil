"""Exercise independent clients against a fresh Oil service and private store."""

import base64
import concurrent.futures
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import runpy
import select
import socket
import struct
import subprocess
import sys
import tempfile
import zlib


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
USERS = ("avery", "sam", "ellis")


@contextlib.contextmanager
def serving(command, data):
    with subprocess.Popen(command, cwd=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            assert select.select([child.stdout], [], [], 10)[0], "no port announced"
            line = child.stdout.readline()
            assert line, child.stderr.read()
            yield int(line)
            assert child.poll() is None, "server stopped"
        finally:
            child.kill()
            child.wait(timeout=5)


def api(port, key, method="GET", path="/api/board", value=None, *, status=200, **headers):
    if key:
        headers["Authorization"] = "Bearer " + key
    if value is not None:
        headers.setdefault("Content-Type", "application/json")
        if not isinstance(value, bytes):
            value = json.dumps(value, ensure_ascii=False).encode()
    with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as client:
        client.request(method, path, value, headers)
        reply = client.getresponse()
        raw = reply.read()
        if status is None:
            return reply.status
        assert reply.status == status, (method, path, reply.status, status, raw[:160])
        assert reply.getheader("Cache-Control") == "no-store"
        if status == 401:
            assert reply.getheader("WWW-Authenticate") == "Bearer"
        if status == 405:
            assert reply.getheader("Allow") == "POST, PUT, DELETE"
        if method == "HEAD":
            assert not raw
            return int(reply.getheader("Content-Length"))
        if path == "/" and status == 200:
            return raw
        doc = json.loads(raw)
        if status != 200:
            assert list(doc) == ["error"]
        return doc


def failed_start(command, data):
    bad = subprocess.run(command, cwd=data, capture_output=True, timeout=5)
    assert bad.returncode == 2 and not bad.stdout and b"relay failed" in bad.stderr, bad


def exercise(command, data, page):
    subprocess.run([HERE / "init.sh", data], check=True)
    keys = [data / (name + ".key") for name in USERS]
    a, b, other = [key.read_text().strip() for key in keys]
    assert len({a, b, other}) == 3
    assert all(not key.stat().st_mode & 0o077 for key in keys)
    for wrong in [a + "\n", "x" * 32 + "\n", b + "\nextra"]:
        keys[1].write_text(wrong)
        failed_start(command, data)
    keys[1].write_text(b + "\n")
    db = data / "relay.oilkv"
    with serving(command, data) as port:
        failed_start(command, data)
        with socket.create_connection(("127.0.0.1", port)) as stalled:
            stalled.sendall(b"GET / HTTP/1.1\r\nHost: ")
            assert api(port, None, path="/") == page
            assert api(port, None, "HEAD", "/") == len(page)
            board = api(port, a)
        assert board["team"] == "Studio" and board["me"] == 1 and board["revision"] == 1
        assert len(board["cards"]) == 6 and len(board["comments"]) == 1
        assert api(port, b) == dict(board, me=2)
        isolated = api(port, other)
        assert isolated == dict(team="Fieldwork", me=3, revision=1, cards=[], comments=[],
                                members=[dict(id=3, name="Ellis Park")])
        api(port, None, status=401)
        api(port, "0" * 32, status=401)
        api(port, a, status=400, Host="example.org")
        api(port, a, path="/api/cards", status=405)
        api(port, a, path="/missing", status=404)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as channel:
            channel.sendall((f"GET /api/board HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                             f"Authorization: Bearer {a}\r\nAuthorization: Bearer {b}\r\n\r\n").encode())
            assert channel.recv(128).startswith(b"HTTP/1.1 401 ")
        before = db.read_bytes()
        valid = dict(revision=1, title="Plan π 🛠", lane=1, assignee=2)
        for bad in [b'{', b'[]', b'{"title":"a","title":"b","revision":1,"lane":0}',
                    dict(valid, lane=3), dict(valid, lane=-1), dict(valid, lane=False),
                    dict(valid, title="π"*41), dict(valid, title=" "), dict(valid, title="bad\0"),
                    dict(valid, assignee=3), dict(valid, author=2), dict(valid, revision=None)]:
            api(port, a, "POST", "/api/cards", bad, status=400)
        api(port, a, "POST", "/api/cards", valid, status=400, **{"Content-Type": "text/plain"})
        api(port, a, "POST", "/api/move", dict(id=99, lane=0, revision=1), status=404)
        assert db.read_bytes() == before
        # Two editors start from the same version. Exactly one can publish.
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            statuses = list(pool.map(lambda key: api(port, key, "POST", "/api/cards",
                                                     valid, status=None), [a, b]))
        assert sorted(statuses) == [200, 409]
        created = api(port, b)
        assert created["revision"] == 2 and created["cards"][-1] == dict(
            id=7, title=valid["title"], lane=1, assignee=2)
        changed = dict(valid, id=7, revision=2, title='Review "release" \\ docs', assignee=1)
        edited = api(port, a, "PUT", "/api/cards", changed)
        assert edited["cards"][-1]["title"] == changed["title"]
        noted = api(port, b, "POST", "/api/comments", dict(revision=3, card=7, text="Looks good"))
        assert noted["comments"][-1] == dict(id=2, card=7, author=2, text="Looks good")
        moved = api(port, a, "POST", "/api/move", dict(revision=4, id=7, lane=2))
        assert moved["revision"] == 5 and moved["cards"][-1]["lane"] == 2
        assert api(port, other) == isolated
        api(port, other, "POST", "/api/comments", dict(revision=1, card=7, text="x"), status=404)
    # Force a restart with a failed replacement in flight. The last published
    # board must be authoritative even if the temporary is newer.
    (data / ".oil.tmp").write_bytes(b"partial")
    with serving(command, data) as port:
        assert api(port, a) == moved and not (data / ".oil.tmp").exists()
        before = db.read_bytes()
        (data / ".oil.tmp").mkdir()
        api(port, b, "DELETE", "/api/cards", dict(revision=5, id=7), status=503)
        assert api(port, a) == moved and db.read_bytes() == before
        (data / ".oil.tmp").rmdir()
        removed = api(port, a, "DELETE", "/api/cards", dict(revision=5, id=7))
        assert removed == dict(board, revision=6)
        assert b"Looks good" not in db.read_bytes()
        new = api(port, a, "POST", "/api/cards", dict(valid, revision=6))
        assert new["cards"][-1]["id"] == 8
        # Exercise large responses on the other team. Quotes double the
        # on-wire size and UTF-8 limits apply to decoded bytes.
        state = isolated
        for i in range(32):
            state = api(port, other, "POST", "/api/cards", dict(
                revision=state["revision"], title="π"*40, lane=i % 3, assignee=3))
        api(port, other, "POST", "/api/cards", dict(valid, revision=33, assignee=0), status=413)
        for i in range(64):
            state = api(port, other, "POST", "/api/comments", dict(
                revision=state["revision"], card=1 + i % 2, text='"'*240))
        api(port, other, "POST", "/api/comments", dict(revision=97, card=1, text="x"), status=413)
        assert len(state["comments"]) == 64 and api(port, a) == new
    with serving(command, data) as port:
        assert api(port, other) == state
        after = api(port, other, "DELETE", "/api/cards", dict(revision=97, id=1))
        assert after["comments"] == state["comments"][1::2] and after["cards"] == state["cards"][1:]
        assert api(port, a) == new
    # The store checksum is valid but the board's own count is impossible.
    image = bytearray(db.read_bytes())
    assert image[:4] == b"OILK"
    struct.pack_into("<Q", image, 16 + 16 + 4 * 8, 33)
    struct.pack_into("<I", image, len(image)-4, zlib.crc32(image[:-4]))
    db.write_bytes(image)
    failed_start(command, data)
    assert db.read_bytes() == image


@contextlib.contextmanager
def subscribe(port, key=None, *, origin=None, target="/api/live", status=101):
    host = f"127.0.0.1:{port}"
    nonce = base64.b64encode(os.urandom(16))
    upgrade = (f"GET {target} HTTP/1.1\r\nHost: {host}\r\n"
               "Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
               f"Sec-WebSocket-Key: {nonce.decode()}\r\n")
    if origin is not None:
        upgrade += f"Origin: {origin}\r\n"
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(upgrade.encode() + b"\r")
        suffix = frame(1, b"Bearer " + key.encode()) if key else b""
        sock.sendall(b"\n" + suffix)
        response = b""
        while not response.endswith(b"\r\n\r\n"):
            response += read_exact(sock, 1)
            assert len(response) < 4096
        assert response.startswith(f"HTTP/1.1 {status} ".encode())
        if status == 101:
            accept = hashlib.sha1(nonce + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()
            assert b"Sec-WebSocket-Accept: " + base64.b64encode(accept) + b"\r\n" in response
        yield sock


def read_exact(sock, n):
    data = bytearray()
    while len(data) < n:
        piece = sock.recv(n - len(data))
        assert piece, "Unexpected EOF in WebSocket frame"
        data.extend(piece)
    return bytes(data)


def frame(op, data, final=True):
    mask = os.urandom(4)
    assert len(data) < 126
    return bytes([op | (128 if final else 0), 128 | len(data)]) + mask + bytes(
        b ^ mask[i % 4] for i, b in enumerate(data))


def message(sock, op=1):
    kind, n = read_exact(sock, 2)
    assert kind == 128 | op and n < 128, (kind, n)
    if n >= 126:
        n = int.from_bytes(read_exact(sock, 2 if n == 126 else 8), "big")
    assert n <= 65536
    payload = read_exact(sock, n)
    return json.loads(payload) if op == 1 else payload


def quiet(*sockets):
    assert not select.select(sockets, [], [], 0.08)[0], "Unexpected WebSocket update"


def subscriptions(command, data):
    subprocess.run([HERE / "init.sh", data], check=True)
    a, b, c = [(data / (name + ".key")).read_text().strip() for name in USERS]
    with serving(command, data) as port:
        for rejected in ({"origin": "http://example.org"}, {"origin": "null"},
                         {"target": "/api/live?query=1"}, {"target": "/api/board"}):
            with subscribe(port, status=400, **rejected):
                pass
        with subscribe(port, "0" * 32) as invalid:
            assert message(invalid, 8) == (1008).to_bytes(2, "big")
        with subscribe(port, a, origin=f"http://127.0.0.1:{port}") as first, \
             subscribe(port) as second, subscribe(port, c) as other:
            before = api(port, a)
            assert message(first) == before
            assert message(other) == api(port, c)
            quiet(second)
            second.sendall(frame(1, b"Bearer ", False) + frame(9, b"test") + frame(0, b.encode()))
            assert message(second, 10) == b"test"
            assert message(second) == dict(before, me=2)
            with contextlib.ExitStack() as stack:
                more = [stack.enter_context(subscribe(port, c)) for _ in range(3)]
                for peer in more:
                    assert message(peer)["me"] == 3
                with subscribe(port, status=503):
                    pass
                # A full set of live clients still leaves room for HTTP.
                note = {"revision": 1, "card": 3, "text": "Updated ✨"}
                changed = api(port, a, "POST", "/api/comments", note)
                assert message(first) == changed
                assert message(second) == dict(changed, me=2)
                api(port, b, "POST", "/api/comments", note, status=409)
                (data / ".oil.tmp").mkdir()
                api(port, b, "POST", "/api/comments", dict(note, revision=2), status=503)
                (data / ".oil.tmp").rmdir()
                quiet(first, second, other, *more)
                for peer in more:
                    peer.sendall(frame(8, b""))
                    assert message(peer, 8) == b""
            second.sendall(frame(1, b"Bearer " + c.encode()))
            assert message(second, 8) == (1008).to_bytes(2, "big")
            # Read every update across several pages, including UTF-8 and
            # quotes. A later subscriber needs just the current snapshot.
            for i in range(12):
                changed = api(port, a, "POST", "/api/comments",
                              dict(note, revision=changed["revision"], text='"' * 240))
                assert message(first) == changed
            assert len(json.dumps(changed)) > 4096
            with subscribe(port, b) as resumed:
                assert message(resumed) == dict(changed, me=2)
            quiet(other)
    with serving(command, data) as port, subscribe(port, a) as resumed:
        assert message(resumed) == changed
        if os.environ.get("RELAY_TEST_HEARTBEAT"):
            # Use real idle deadlines. A silent client must not hold its
            # slot forever, and a responsive client must keep getting edits.
            with subscribe(port, b) as silent:
                assert message(silent) == dict(changed, me=2)
                for peer in (resumed, silent):
                    peer.settimeout(15)
                    assert message(peer, 9) == b""
                resumed.sendall(frame(10, b""))
                assert message(silent, 8) == (1001).to_bytes(2, "big")
                assert message(resumed, 9) == b""
                resumed.sendall(frame(10, b""))
                saved = api(port, b, "POST", "/api/comments", dict(note, revision=changed["revision"]))
                assert message(resumed) == dict(saved, me=1)


def durability(command, work, target):
    # Reuse the Linux store test's two sync errors in private test binaries.
    # The first leaves the original file in place. The second follows rename.
    suite = runpy.run_path(str(ROOT / "bootstrap/tests/durable/verify.py"))
    relay = work / "relay"
    relay.write_bytes(command[-2].read_bytes())
    blob = suite["syscall_templates"](work, False)[target]
    assert relay.read_bytes().count(blob) == 1
    early, late = suite["faults"](target, relay, blob)
    data = work / "data"
    subprocess.run([HERE / "init.sh", data], check=True)
    a, b = [(data / (name + ".key")).read_text().strip() for name in USERS[:2]]
    with serving(command, data) as port:
        original = api(port, a)
    db = data / "relay.oilkv"
    before = db.read_bytes()
    edit = dict(revision=1, card=3, text="Stored once")
    for image in (early, late):
        with serving([*command[:-2], image, command[-1]], data) as port, subscribe(port, b) as peer:
            assert message(peer) == dict(original, me=2)
            if image == early:
                api(port, a, "POST", "/api/comments", edit, status=503)
                assert api(port, a) == original and db.read_bytes() == before
                quiet(peer)
            else:
                reply = api(port, a, "POST", "/api/comments", edit)
                assert reply["syncPending"] is True and reply["revision"] == 2
                assert reply["comments"][-1]["text"] == edit["text"]
                assert message(peer) == dict(reply, me=2)
                assert api(port, a) == reply and db.read_bytes() != before
                api(port, a, "POST", "/api/comments", edit, status=409)
                quiet(peer)
    with serving(command, data) as port:
        # The process-local warning is gone. Recovery uses the visible file.
        del reply["syncPending"]
        assert api(port, a) == reply
        assert len(reply["comments"]) == len(original["comments"]) + 1
        saved = api(port, a, "POST", "/api/comments", dict(edit, revision=2, text="Confirmed"))
        assert saved["revision"] == 3 and "syncPending" not in saved
    print(f"Relay linux-{target} --checked rolled back file sync failure and pushed a visible directory sync warning")


def main(build):
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    other = "arm64" if host == "x64" else "x64"
    emulator = os.getenv("QEMU_" + ("AARCH64" if host == "x64" else "X86_64"))
    page = build / "index.html"
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        for target in (host, other):
            exe = build / "relay" if target == host else work / ("server-" + other)
            if target != host:
                subprocess.run([ROOT / "bootstrap/tools/oproject/oproject", "build", build / "project",
                                "--checked", "--target", "linux-" + target, "-o", exe], check=True)
                if not emulator:
                    print(f"Skipped execution of linux-{other} without QEMU")
                    continue
            command = ([emulator] if target == other else []) + [exe, page]
            faults = work / ("sync-" + target)
            faults.mkdir()
            durability(command, faults, target)
            exercise(command, work / target, page.read_bytes())
            subscriptions(command, work / ("live-" + target))
            print(f"Relay linux-{target} --checked passed WebSocket pushes, isolation and reconnects")
            print(f"Relay linux-{target} --checked passed access, edits, races, limits and restart")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
