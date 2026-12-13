"""Run checked Linux images with curl and a binary HTTP/1.1 client."""
from contextlib import contextmanager
from http.client import HTTPResponse
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "tests"))
from verify import HTTP, REQUEST, build

SOURCES = [HTTP / (s + ".oil") for s in REQUEST[:7]]
SOURCES += [ROOT / "multipart.oil", ROOT / "save.oil"]
SERVER = [HTTP / (s + ".oil") for s in ("response", "emit", "local")]
TOKEN = b"Oil.Token-123"
DISP = b'Content-Disposition: form-data; name="file"; filename="a.bin"'
KIND = b"Content-Type: application/octet-stream"
TYPE = b"multipart/form-data; boundary="
BINARY = (bytes(range(256)) + b"\r\n--Oil.Token-1234\r\n--Oil.Token-123--garbage"
          b"\r\n--oil.token-123\r\n--Oil.Token-12\r\r\n")
FILE = DISP + b"\r\n" + KIND + b"\r\n\r\n" + BINARY
FIELD = b'Content-Disposition: form-data; name="caption"\r\n\r\n'


@contextmanager
def server(command, directory, dest):
    path = directory / "socket"
    with subprocess.Popen([*command, path, dest], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          cwd=directory) as process:
        try:
            assert select.select([process.stdout], [], [], 5)[0], "no ready signal"
            assert process.stdout.readline() == b"ready\n"
            yield path
            assert process.wait(timeout=8) == 0, process.stderr.read()
            assert process.stderr.read() == process.stdout.read() == b""
        finally:
            if process.poll() is None:
                process.kill()


def form(*parts, token=TOKEN):
    delimiter = b"--" + token
    return b"".join(delimiter + b"\r\n" + part + b"\r\n" for part in parts) + delimiter + b"--\r\n"


def request(body, content_type=TYPE + TOKEN, *, extra=b"", length=None, chunked=False,
            method=b"POST", route=b"/upload"):
    start = method + b" " + route + b" HTTP/1.1\r\nHost: local\r\n" + extra
    if content_type is not None:
        start += b"Content-Type: " + content_type + b"\r\n"
    if chunked:
        framing = b"Transfer-Encoding: chunked\r\n\r\n"
        chunks = [body[i:i + 3] for i in range(0, len(body), 3)]
        return start + framing + b"".join(b"%x\r\n" % len(c) + c + b"\r\n" for c in chunks) + b"0\r\n\r\n"
    size = len(body) if length is None else length
    return start + b"Content-Length: %d\r\n\r\n" % size + body


def exchange(command, wire, status, expected=None, *, conflict=None, fragment=False):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        dest = folder / "received"
        if conflict == "missing parent":
            dest = folder / "missing" / "received"
        if conflict == "exists":
            dest.write_bytes(b"kept")
        if conflict == "link":
            dest.symlink_to("missing")
        with server(command, folder, dest) as path, socket.socket(socket.AF_UNIX) as client:
            client.settimeout(8)
            client.connect(str(path))
            if fragment:
                for i in range(0, len(wire), 7):
                    client.sendall(wire[i:i + 7])
            else:
                client.sendall(wire)
            client.shutdown(socket.SHUT_WR)
            with HTTPResponse(client) as response:
                response.begin()
                assert response.status == status, (wire[:240], response.status, status)
                assert response.getheader("Connection") == "close"
                assert response.getheader("Content-Length") == "0" and response.read() == b""
                if status == 405:
                    assert response.getheader("Allow") == "POST"
        if conflict == "exists":
            assert dest.read_bytes() == b"kept"
        elif conflict == "link":
            assert dest.is_symlink() and not (folder / "missing").exists()
        elif expected is not None:
            assert dest.read_bytes() == expected and dest.stat().st_mode & 0o077 == 0
        else:
            assert not dest.exists() and not dest.is_symlink()


def curl(command):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        source = folder / "original"
        source.write_bytes(BINARY * 20)
        dest = folder / "stored"
        with server(command, folder, dest) as path:
            code = subprocess.check_output([
                "curl", "--disable", "--noproxy", "*", "--silent", "--show-error",
                "--unix-socket", path, "-F", "caption=Oil",
                "-F", f"file=@{source};filename={folder}/../{folder.name}/ignored",
                "-H", "Expect:", "-w", "%{http_code}", "http://local/upload"
            ], timeout=8)
        assert code == b"201" and dest.read_bytes() == source.read_bytes()
        assert not (folder / "ignored").exists()


def suite(command):
    curl(command)
    complete = form(FIELD + b"hello", FILE, FIELD + b"world")
    exchange(command, request(complete), 201, BINARY)
    exchange(command, request(complete, chunked=True), 201, BINARY, fragment=True)
    exchange(command, request(form(DISP + b"\r\n\r\n")[:-2]), 201, b"")
    exchange(command, request(form(DISP.replace(b"a.bin", b"") + b"\r\n\r\n")), 201, b"")
    quoted = b"Oil: a/b?+(),='"
    part = KIND + b'\r\ncontent-disposition: FORM-data; Filename="name;a"; name = file\r\n\r\nabc'
    exchange(command, request(form(part, token=quoted),
                              b'Multipart/Form-Data; Boundary = "' + quoted + b'"'), 201, b"abc")
    exchange(command, request(complete), 409, conflict="exists")
    exchange(command, request(complete), 409, conflict="link")
    exchange(command, request(complete), 500, conflict="missing parent")
    exchange(command, request(complete, route=b"/other"), 404)
    exchange(command, request(complete, method=b"GET"), 405)
    for content_type in (None, b"text/plain", TYPE, TYPE + b'""', TYPE + b'"space "',
                         TYPE + b"bad token", TYPE + b'"bad!"', TYPE + TOKEN + b"; boundary=again"):
        exchange(command, request(complete, content_type), 400)
    for extra in (b"Content-Type: " + TYPE + TOKEN + b"\r\n", b"Content-Encoding: gzip\r\n"):
        exchange(command, request(complete, extra=extra), 400)
    for bad in (b"", b"preamble\r\n" + complete, complete + b"extra", complete[:-1], complete[:-3],
                complete[:39], complete.replace(b"\r\n", b"\n"), form(FIELD), form(FILE, FILE),
                form(FILE, b"broken"), form(FILE, FILE.replace(b'"file"', b'"another"')),
                form(FILE, FIELD.replace(b"caption", b"file"))):
        exchange(command, request(bad), 400)
    for headers in (DISP + b"; name=x", DISP + b"; filename=y", DISP.replace(b"name=", b"foo=", 1),
                    DISP.replace(b'"a.bin"', b'"a\0b"'), DISP.replace(b'a.bin"', b'broken'),
                    DISP + b"\r\n" + DISP, DISP + b"\r\nContent-Transfer-Encoding: base64",
                    DISP + b"\r\nContent-Type: multipart/mixed", KIND):
        exchange(command, request(form(headers + b"\r\n\r\nabc")), 400)
    # Every prefix short of the two closing dashes must be rejected,
    # even with a correct HTTP length for that prefix.
    minimal = form(DISP + b"\r\n\r\nx", token=b"a")[:-2]
    for end in range(len(minimal)):
        exchange(command, request(minimal[:end], TYPE + b"a"), 400)
    exchange(command, request(complete, length=len(complete) + 1), 400)
    exchange(command, request(complete, extra=b"X-Too-Long: " + b"z" * 8192 + b"\r\n"), 431)
    exchange(command, request(b"", length=1081345), 413)
    for size in (70, 71):
        token = b"z" * size
        wire = request(form(FILE, token=token), TYPE + token)
        exchange(command, wire, 201 if size == 70 else 400, BINARY if size == 70 else None)
    for size in (1024, 1025):
        header = DISP.replace(b"a.bin", b"x" * (size - len(DISP) + 5))
        exchange(command, request(form(header + b"\r\n\r\n")), 201 if size == 1024 else 413,
                 b"" if size == 1024 else None)
    exchange(command, request(form(FILE, *([FIELD] * 7))), 201, BINARY)
    exchange(command, request(form(FILE, *([FIELD] * 8))), 413)
    exchange(command, request(form(FILE, FIELD + b"a" * 4096)), 201, BINARY)
    exchange(command, request(form(FILE, FIELD + b"a" * 4097)), 413)
    large = bytes(range(256)) * 4096
    exchange(command, request(form(DISP + b"\r\n\r\n" + large)), 201, large)
    exchange(command, request(form(DISP + b"\r\n\r\n" + large + b"x")), 413)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for cpu, checks in build(directory, "index", [*SOURCES, ROOT / "tests/index.oil"]).items():
            dest = directory / f"file-{cpu}"
            subprocess.run([*checks, dest], check=True, timeout=10)
            assert dest.read_bytes() == b"ok"
        for cpu, command in build(directory, "server", [*SOURCES, *SERVER, ROOT / "server.oil"]).items():
            suite(command)
            print(f"Oil multipart uploads passed on linux-{cpu}", flush=True)
