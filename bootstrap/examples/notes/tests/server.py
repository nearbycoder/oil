"""Run real Notes executables on ephemeral IPv4 loopback ports."""
import hashlib
import http.client
import os
import platform
import selectors
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
BOOT = HERE.parents[1]
HTTP = BOOT / "lib" / "http"
MODULES = ("core", "request", "headers", "trailers", "framing",
           "chunks", "parser", "response", "emit", "local")
SOURCES = [HTTP / f"{lib}.oil" for lib in MODULES]
SOURCES.extend(HERE / name for name in ("storage.oil", "server.oil", "main.oil"))
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for cpu, key in (("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")):
    if cpu != HOST and os.environ.get(key):
        RUNNERS[cpu] = [os.environ[key]]
LOOPBACK = "127.0.0.1"


def binaries(folder):
    for entry in (BOOT / "SHA256SUMS").read_text().splitlines():
        checksum, name = entry.split()
        data = (BOOT / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == checksum, name
        dest = folder / Path(name).name
        dest.write_bytes(data)
        dest.chmod(0o700)
    commands = {}
    images = {}
    for host, runner in RUNNERS.items():
        seed = [*runner, folder / f"oil-linux-{host}"]
        for target in ("x64", "arm64"):
            exe = folder / f"notes-{host}-{target}"
            subprocess.run([*seed, "build", *SOURCES, "-o", exe, "--target", f"linux-{target}"],
                           timeout=30, check=True)
            image = exe.read_bytes()
            assert images.setdefault(target, image) == image, (host, target)
            if host == target:
                commands[host] = [*runner, exe]
    return commands


@contextmanager
def running(cmd, cwd, requested=0):
    proc = subprocess.Popen([*cmd, str(requested)], cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ)
            assert sel.select(10), "No startup port"
            line = proc.stdout.readline()
        if not line:
            raise AssertionError(("Startup failed", proc.communicate(timeout=3)))
        port = int(line)
        assert 1 <= port <= 65535 and (requested == 0 or port == requested), line
        yield port
        assert proc.poll() is None, ("Exited while serving", proc.returncode)
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        if out or err:
            raise AssertionError(("Unexpected Notes output", out, err))


def call(port, method, path, status, data=b"", expect=None, *, chunked=False, length=None):
    conn = http.client.HTTPConnection(LOOPBACK, port, timeout=5)
    try:
        conn.request(method, path, body=data, encode_chunked=chunked)
        response = conn.getresponse()
        body = response.read()
        assert response.status == status, (method, path, response.status, status, body[:80])
        assert response.getheader("Connection") == "close"
        if status == 204:
            assert response.getheader("Content-Length") is None and body == b""
        else:
            expected_length = len(body) if length is None else length
            assert response.getheader("Content-Length") == str(expected_length), (method, path, body[:40])
        if expect is not None:
            assert body == expect, (method, path, len(body), body[:40])
        if status == 405:
            assert set(response.getheader("Allow").split(", ")) == {"GET", "HEAD", "POST", "PUT", "DELETE"}
        return body
    finally:
        conn.close()


def raw(port, data):
    with socket.create_connection((LOOPBACK, port), timeout=5) as sock:
        sock.sendall(data)
        sock.shutdown(socket.SHUT_WR)
        chunks = []
        while part := sock.recv(8192):
            chunks.append(part)
        return b"".join(chunks)


def framing(port):
    # Each rejected request names the same absent note. Verify zero
    # mutation and that the next connection still receives a response.
    preamble = b"POST /notes/128 HTTP/1.1\r\nHost: local\r\n"
    cases = [
        (b"Host: duplicate\r\n\r\n", 400),
        (b"Content-Length: 2\r\ncontent-length: 2\r\n\r\nok", 400),
        (b"Content-Length: 1\r\nContent-Length: 2\r\n\r\nok", 400),
        (b"Content-Length: 2\r\nTransfer-Encoding: chunked\r\n\r\n", 400),
        (b"Transfer-Encoding: chunked\r\nContent-Length: 0\r\n\r\n", 400),
        (b"X: bad\0value\r\n\r\n", 400),
        (b"Content-Length: 4\r\n\r\nabc", 400),
        (b"Content-Length: 65537\r\n\r\n", 413),
        (b"Transfer-Encoding: chunked\r\n\r\n10001\r\n", 413),
        (b"Transfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n", 400),
        (b"Transfer-Encoding: chunked\r\n\r\n1\r\naX", 400),
        (b"Transfer-Encoding: gzip\r\n\r\n", 501),
        (b"X: one\r\n" * 64 + b"\r\n", 431),
    ]
    for bad, status in cases:
        response = raw(port, preamble + bad)
        headers, body = response.split(b"\r\n\r\n", 1)
        assert headers.startswith(f"HTTP/1.1 {status} ".encode()), (bad, headers)
        assert b"Connection: close" in headers
        assert b"Content-Length: %d" % len(body) in headers
        call(port, "GET", "/notes/128", 404)
    head = raw(port, b"HEAD /notes/128 HTTP/1.1\r\nHost: a\r\nHost: b\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 400 ") and head.endswith(b"\r\n\r\n")
    assert raw(port, b"") == b""
    call(port, "GET", "/notes/128", 404)


def exercise(cmd, cwd):
    for invalid in [("",), ("-1",), ("65536",), ("1x",), ("4", "5")]:
        result = subprocess.run([*cmd, *invalid], cwd=cwd, capture_output=True, timeout=5)
        assert result.returncode == 2 and not result.stdout and result.stderr, (invalid, result)
    maximum = "/notes/18446744073709551615"
    payload = bytes(range(256)) * 256
    with running(cmd, cwd) as port:
        framing(port)
        for key in ("", "0", "01", "+1", "-1", "1/", "1/x", "1.1", "0x1", "%31",
                    "1%00", "abc", "18446744073709551616", "1011121314151617181920"):
            call(port, "POST", "/notes/" + key, 404, b"invalid")
        call(port, "POST", "/other/1", 404, b"invalid")
        call(port, "GET", maximum, 404, expect=b"Note not found")
        call(port, "HEAD", maximum, 404, expect=b"", length=len(b"Note not found"))
        call(port, "DELETE", maximum, 404)
        call(port, "PUT", maximum, 404, b"absent")
        call(port, "PATCH", maximum, 404)
        call(port, "POST", maximum, 400, expect=b"Note cannot be empty")
        assert not list(cwd.iterdir())
        call(port, "POST", maximum, 201, payload, payload)
        call(port, "GET", maximum, 200, expect=payload)
        call(port, "HEAD", maximum, 200, expect=b"", length=len(payload))
        head = raw(port, f"HEAD {maximum} HTTP/1.1\r\nHost: local\r\n\r\n".encode())
        assert head.endswith(b"\r\n\r\n") and b"Content-Length: 65536\r\n" in head
        call(port, "POST", maximum, 409, b"duplicate", b"Note already exists")
        call(port, "POST", maximum, 409)
        call(port, "PUT", maximum, 400, expect=b"Note cannot be empty")
        call(port, "PATCH", maximum, 405, expect=b"Method not allowed")
        call(port, "GET", maximum + "?view=raw", 200, expect=payload)
        new = [b"first", b"\x00\xff", b"last"]
        call(port, "PUT", maximum, 200, iter(new), b"".join(new), chunked=True)
        call(port, "GET", maximum, 200, expect=b"".join(new))
        for i in range(1, 111):
            body = f"record {i}".encode()
            call(port, "POST", f"/notes/{i}", 201, body, body)
    assert (cwd / "note-18446744073709551615.bin").read_bytes() == b"".join(new)
    with running(cmd, cwd) as port:
        for i in range(1, 111):
            call(port, "GET", f"/notes/{i}", 200, expect=f"record {i}".encode())
        call(port, "GET", maximum, 200, expect=b"".join(new))
        call(port, "DELETE", maximum, 204)
        call(port, "GET", maximum, 404)
        call(port, "DELETE", maximum, 404)
        call(port, "POST", maximum, 201, b"again", b"again")
        call(port, "DELETE", maximum, 204)
    assert not (cwd / "note-18446744073709551615.bin").exists()
    with running(cmd, cwd) as port:
        call(port, "GET", maximum, 404)
        call(port, "GET", "/notes/110", 200, expect=b"record 110")


def interchange(commands, cwd):
    # Reopen the same directory across architectures in both directions.
    # Also check that an explicitly requested free port is honored.
    cwd.mkdir(mode=0o700)
    data = bytes(range(256)) * 256
    key = "/notes/18446744073709551614"
    for writer, reader in [(commands[0], commands[-1]), (commands[-1], commands[0])]:
        with running(writer, cwd) as free_port:
            pass
        with running(writer, cwd, free_port) as port:
            call(port, "POST", key, 201, data, data)
        with running(reader, cwd) as port:
            call(port, "GET", key, 200, expect=data)
            call(port, "PUT", key, 200, b"changed", b"changed")
        with running(writer, cwd) as port:
            call(port, "GET", key, 200, expect=b"changed")
            call(port, "DELETE", key, 204)
        assert not list(cwd.iterdir())
        if len(commands) == 1:
            break


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        commands = binaries(root)
        for cpu, cmd in commands.items():
            cwd = root / f"data-{cpu}"
            cwd.mkdir(mode=0o700)
            exercise(cmd, cwd)
            print(f"Verified persistent Notes over IPv4 loopback on linux-{cpu}")
        interchange(list(commands.values()), root / "shared")
        print("Verified explicit port and storage interchange on", ", ".join(commands))


if __name__ == "__main__":
    main()
