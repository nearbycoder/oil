"""Exercise the generated client, then independently test persistence and concurrency."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import platform
from select import select
import socket
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "tools"
HOST = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]


@contextmanager
def serve(command, data, mode, address, limit):
    with subprocess.Popen([*command, mode, address, str(limit)], cwd=data, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as server:
        try:
            assert select([server.stdout], [], [], 10)[0], "no startup reply"
            greeting = server.stdout.readline()
            assert greeting, server.stderr.read()
            yield greeting
            out, err = server.communicate(timeout=10)
            assert (server.returncode, out, err) == (0, b"", b""), (server.returncode, out, err)
        finally:
            if server.poll() is None:
                server.kill()


def call(port, path, payload=None, method="POST"):
    client = HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        body = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        client.request(method, path, body, {"Content-Type": "application/json"})
        response = client.getresponse()
        raw = response.read()
        assert response.getheader("Content-Type") == "application/json"
        assert response.getheader("Cache-Control") == "no-store"
        if method == "HEAD":
            assert not raw and int(response.getheader("Content-Length")) > 0
        if response.status == 405:
            assert "POST" in response.getheader("Allow")
        return response.status, json.loads(raw) if raw else None
    finally:
        client.close()


def exercise(command, data):
    data.mkdir()
    key = dict(id=2**64 - 1)
    note = dict(key, title='Write "Oil"\n✓', done=False)
    with serve(command, data, "tcp", "0", 13) as hello:
        port = int(hello)
        with socket.create_connection(("127.0.0.1", port), timeout=4) as slow:
            slow.sendall(b"GET /health HTTP/1.1\r\nHo")
            assert call(port, "/health", method="GET") == (200, dict(ok=True))
        assert call(port, "/health", method="HEAD") == (200, None)
        assert call(port, "/notes", method="GET")[0] == 405
        assert call(port, "/missing", key)[0] == 404
        for field, value in (("id", 0), ("title", ""), ("title", "é" * 257), ("done", 1)):
            status, reason = call(port, "/notes", dict(note, **{field: value}))
            assert (status, reason.get("field")) == (400, field), (status, reason)
        assert call(port, "/notes", note) == (200, dict(note, revision=1))
        assert call(port, "/notes", note)[0] == 409
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda title: call(port, "/notes", dict(note, title=title, revision=1)),
                                    ("first", "second")))
        assert sorted(s for s, _ in answers) == [200, 409], answers
        current, = [v for s, v in answers if s == 200]
        assert current["revision"] == 2 and current["title"] in ("first", "second")
    with serve(command, data, "tcp", "0", 7) as hello:
        port = int(hello)
        assert call(port, "/lookup", key) == (200, current)
        assert call(port, "/remove", dict(key, revision=1))[0] == 409
        assert call(port, "/remove", dict(key, revision=2)) == (200, current)
        assert call(port, "/lookup", key)[0] == 404
        assert call(port, "/notes", dict(note, revision=None)) == (200, dict(note, revision=3))
        assert call(port, "/notes", current)[0] == 409
        assert call(port, "/lookup", key) == (200, dict(note, revision=3))
    # The remaining 126 slots are available to notes. A failed insert must
    # roll back the pending sequence number too, even across a restart.
    with serve(command, data, "tcp", "0", 128) as hello:
        port = int(hello)
        for i in range(1, 127):
            status, created = call(port, "/notes", dict(note, id=i))
            assert status == 200 and created["revision"] == i + 3
        assert call(port, "/notes", dict(note, id=127))[0] == 503
        assert call(port, "/lookup", dict(id=127))[0] == 404
    with serve(command, data, "tcp", "0", 2) as hello:
        port = int(hello)
        assert call(port, "/remove", dict(id=1, revision=4))[0] == 200
        assert call(port, "/notes", dict(note, id=127)) == (200, dict(note, id=127, revision=130))
    image = data / "notes.oilkv"
    valid = image.read_bytes()
    image.write_bytes(valid[:-1])
    broken = subprocess.run([*command, "tcp", "0", "1"], cwd=data, capture_output=True, timeout=10)
    assert broken.returncode and not broken.stdout and b"notebook failed" in broken.stderr, broken
    assert image.read_bytes() == valid[:-1]
    return valid


def main():
    with TemporaryDirectory() as work:
        root = Path(work)
        out = root / "build"
        subprocess.run([HERE / "build.sh", out], check=True, stdout=subprocess.DEVNULL, timeout=90)
        spec = json.loads((out / "api/openapi.json").read_bytes())
        assert set(spec["paths"]) == {"/health", "/lookup", "/remove", "/notes"}
        data = root / "unix"
        data.mkdir()
        path = data / "sock"
        with serve([out / "notebook"], data, "unix", path, 5) as reply:
            assert reply == b"ready\n"
            client = subprocess.run([out / "client", path], capture_output=True, timeout=10, check=True)
            assert (client.stdout, client.stderr) == (b"Try Oil\n", b"")
        exercise([out / "notebook"], root / HOST)
        print(HOST, "--checked notebook, generated client, concurrent writes and restart passed")
        other, runner = (("linux-arm64", "QEMU_AARCH64") if HOST == "linux-x64" else
                         ("linux-x64", "QEMU_X86_64"))
        cross = out / "other"
        subprocess.run([TOOLS / "oproject/oproject", "build", out / "project", "--checked",
                        "-o", cross, "--target", other], check=True, stdout=subprocess.DEVNULL, timeout=60)
        if os.getenv(runner):
            exercise([os.environ[runner], cross], root / other)
            print(other, "--checked notebook, concurrent writes and restart passed under QEMU")
        else:
            print(other, "built only, set", runner, "for execution")


if __name__ == "__main__":
    main()
