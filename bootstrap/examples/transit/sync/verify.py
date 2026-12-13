"""Verify the compiled server over loopback and the editor in private Chromium frames."""
import hashlib
import html
import http.client
import json
import os
from pathlib import Path
import re
import resource
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
from contextlib import contextmanager

HERE = Path(__file__).resolve().parent
FIELD = "X-Crossing-Version"
ADDRESS = "127.0.0.1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def header(revision):
    return struct.pack("<II", revision, revision ^ 0xffffffff)


def replay(count):
    return (struct.pack("<4sHHII", b"OTRP", 2, 16, 42, count) +
            b"".join(struct.pack("<IIBBHHH", n, n, 1, n % 16, 5, 7, 0)
                     for n in range(1, count + 1)))


@contextmanager
def server(build, data, page, port=0, crash=False):
    proc = subprocess.Popen([build / "serve", page, str(port)], cwd=data, stdout=subprocess.PIPE)
    try:
        assert select.select([proc.stdout], [], [], 10)[0], "No port from server"
        line = proc.stdout.readline().strip()
        assert line.isdigit(), (line, proc.poll())
        yield int(line), proc
        if crash:
            assert proc.wait(5) == -signal.SIGXFSZ
        else:
            assert proc.poll() is None, proc.returncode
    finally:
        proc.kill()
        proc.wait(timeout=5)
        proc.stdout.close()


def request(port, method="GET", revision=None, body=None, path="/session", **headers):
    conn = http.client.HTTPConnection(ADDRESS, port, timeout=8)
    if revision is not None:
        headers[FIELD] = str(revision)
    try:
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        assert response.getheader("Cache-Control") == "no-store"
        return response.status, int(response.getheader(FIELD)), response.read()
    finally:
        conn.close()


def protocol(build, data):
    data.mkdir()
    store, temp = data / "crossing.bin", data / ".oil.tmp"
    page = build / "app/index.html"
    first, second = replay(1), replay(2)
    largest = replay(65535)
    with server(build, data, page) as (port, _):
        assert request(port, path="/?sync") == (200, 0, page.read_bytes())
        assert request(port, Host="wrong.test")[0] == 400
        assert request(port) == (204, 0, b"")
        assert request(port, "PUT", body=first)[0] == 400
        assert request(port, "PUT", "1x", first)[0] == 400
        assert request(port, "PUT", 0, first) == (204, 1, b"")
        assert request(port, revision=1) == (204, 1, b"")
        assert request(port, "PUT", 0, second) == (409, 1, first)
        assert store.read_bytes() == header(1) + first
        for bad in (b"", first[:-1], second[:4] + b"\1" + second[5:], second[:-1] + b"\1"):
            assert request(port, "PUT", 1, bad) == (400, 1, b"")
        assert request(port, "PUT", 1, b"", **{"Content-Length": 1048577})[0] == 413
        assert request(port) == (200, 1, first)
        temp.write_bytes(b"occupied")
        assert request(port, "PUT", 1, second) == (500, 1, b"")
        assert temp.read_bytes() == b"occupied"
        temp.unlink()
        # An incomplete request neither commits on close nor holds up peers.
        with socket.create_connection((ADDRESS, port), timeout=5) as peer:
            peer.sendall((f"PUT /session HTTP/1.1\r\nHost: {ADDRESS}:{port}\r\n"
                          f"{FIELD}: 1\r\nContent-Length: {len(second)}\r\n\r\n").encode() + second[:-1])
            assert request(port) == (200, 1, first)
        assert request(port, "PUT", 1, second) == (204, 2, b"")

    with server(build, data, page, port, crash=True) as (_, proc):
        assert request(port) == (200, 2, second)
        resource.prlimit(proc.pid, resource.RLIMIT_FSIZE, (27, 27))
        try:
            request(port, "PUT", 2, first)
        except http.client.RemoteDisconnected:
            pass
    assert temp.read_bytes() == (header(3) + first)[:27]
    assert store.read_bytes() == header(2) + second
    with server(build, data, page, port):
        assert not temp.exists()
        assert request(port) == (200, 2, second)
        assert request(port, "PUT", 2, largest) == (204, 3, b"")
    with server(build, data, page, port):
        assert request(port) == (200, 3, largest)
        assert request(port, "PUT", 3, first) == (204, 4, b"")
    for damaged in (header(4)[:-1] + b"\x00" + first, header(4) + first[:-1]):
        store.write_bytes(damaged)
        result = subprocess.run([build / "serve", page, "0"], cwd=data, capture_output=True, timeout=5)
        assert result.returncode == 2 and store.read_bytes() == damaged
    return dict(maxBytes=len(largest), interruptedBytes=27, restart=True, corruptRefused=True)


def browser(build, data):
    data.mkdir()
    chrome = os.environ.get("CHROME") or next((shutil.which(name) for name in
        ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "chrome-headless-shell")
        if shutil.which(name)), None)
    assert chrome, "Set CHROME to a local Chromium executable"
    page = data / "test.html"
    original = (build / "app/index.html").read_text()
    assert original.count("</script>") == 1
    page.write_text(original.replace("</script>", (HERE / "browser-test.js").read_text() + "</script>"))
    with server(build, data, page) as (port, _):
        args = [chrome, "--headless", "--disable-gpu", "--disable-background-networking",
                "--no-first-run", "--disable-sync", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                "--window-size=1200,960", "--virtual-time-budget=60000", f"--user-data-dir={data / 'profile'}",
                "--dump-dom", f"http://{ADDRESS}:{port}/?scale=1"]
        proc = subprocess.run(args, capture_output=True, text=True, timeout=90)
        match = re.search(r'<pre id="proof">(.+?)</pre>', proc.stdout)
        assert proc.returncode == 0 and match, proc.stderr[-2000:]
        proof = json.loads(html.unescape(match.group(1)))
        assert proof.get("ok"), proof
        winner = bytes(proof["bytes"])
        assert request(port) == (200, proof["revision"], winner)
    with server(build, data, page, port):
        assert request(port) == (200, proof["revision"], winner)
    return dict(version=subprocess.check_output([chrome, "--version"], text=True).strip(),
                revisions=proof["revision"], winnerSha256=digest(winner), participants=2)


def main():
    if not __debug__:
        raise ValueError("Run without -O to enable assertions")
    build = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        report = dict(schema="oil.transit.sync.verify.v1",
                      build=json.loads((build / "sync.json").read_bytes()),
                      protocol=protocol(build, root / "native"),
                      browser=browser(build, root / "browser"),
                      tests={name: digest((HERE / name).read_bytes()) for name in
                             ("verify.sh", "verify.py", "browser-test.js")})
        print(json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    main()
