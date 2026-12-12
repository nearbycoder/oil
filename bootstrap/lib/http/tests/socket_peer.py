"""Peers for private pathname sockets in an owner-only temporary directory."""
import selectors
import socket
import stat
import subprocess
from contextlib import contextmanager


@contextmanager
def connected(cmd, folder, output=b""):
    path = folder / "http.sock"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    proc = subprocess.Popen([*cmd, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ)
            assert sel.select(5), "no server startup signal"
            assert proc.stdout.readline() == b"ready\n"
        info = path.lstat()
        assert stat.S_ISSOCK(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(6)
            client.connect(str(path))
            yield client
        out, err = proc.communicate(timeout=6)
        assert (proc.returncode, out, err) == (0, output, b""), (proc.returncode, out, err)
        assert not path.exists()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate()


def read_all(client):
    chunks = []
    while data := client.recv(8192):
        chunks.append(data)
    return b"".join(chunks)


def wire(cmd, folder):
    head = b"POST /echo HTTP/1.1\r\nHost: private.test\r\n"
    data = bytes(range(256)) * 256
    for n in (0, 1, 4091, 4092, 4093, 65536):
        request = head + b"Content-Length: %d\r\n\r\n" % n + data[:n]
        with connected(cmd, folder, b"%d\n" % n) as client:
            client.sendall(request)
            assert read_all(client) == data[:n]
    with connected(cmd, folder, b"65536\n") as client:
        client.sendall(head + b"Transfer-Encoding: chunked\r\n\r\n")
        for start in range(0, len(data), 701):
            part = data[start:start+701]
            client.sendall(b"%x\r\n" % len(part) + part + b"\r\n")
        client.sendall(b"0\r\n\r\n")
        assert read_all(client) == data
    for raw, result in [(b"", b"eof\n"), (head, b"15\n"),
                        (head + b"Content-Length: 65537\r\n\r\n", b"9\n"),
                        (head + b"Content-Length: 4\r\n\r\n12", b"15\n")]:
        with connected(cmd, folder, result) as client:
            client.sendall(raw)
            client.shutdown(socket.SHUT_WR)
            assert read_all(client) == b""


def sample(cmd, folder):
    echo = b"POST /echo HTTP/1.1\r\nHost: test\r\nContent-Length: 4\r\n\r\n\0\xff\r\n"
    health = b"GET /health HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n"
    with connected(cmd, folder) as client:
        client.sendall(echo + health)
        assert read_all(client) == (
            b"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Length: 4\r\n\r\n\0\xff\r\n"
            b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: text/plain\r\nContent-Length: 3\r\n\r\nok\n"
        )
    with connected(cmd, folder) as client:
        client.sendall(b"GET /chunks HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n")
        assert read_all(client) == (
            b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: text/plain\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n3\r\nhel\r\n3\r\nlo\n\r\n0\r\n\r\n"
        )
