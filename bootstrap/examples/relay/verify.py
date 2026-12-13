"""Exercise independent clients against a fresh Oil service and private store."""

import concurrent.futures
import contextlib
import http.client
import json
import os
from pathlib import Path
import platform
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
            exercise(([emulator] if target == other else []) + [exe, page],
                     work / target, page.read_bytes())
            print(f"Relay linux-{target} --checked passed access, edits, races, limits and restart")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
