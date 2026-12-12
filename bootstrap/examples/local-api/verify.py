"""Build freestanding servers, then exercise real IPv4 loopback connections."""
import json
import os
import platform
import select
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
LIB = BOOT / "lib"
HTTP = "core request headers trailers framing chunks parser response emit local"
JSON = "strings parse navigation values quote builder"
SOURCES = [LIB / "ascii.oil", LIB / "parse.oil"]
SOURCES += [LIB / "http" / f"{name}.oil" for name in HTTP.split()]
SOURCES += [LIB / "json" / f"{name}.oil" for name in JSON.split()]
SOURCES += [HERE / "score.oil", HERE / "main.oil"]

GET = b"GET /score HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
POST = b"POST /score HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
LENGTH = b"Content-Length: "
ERRORS = {400: "bad request", 404: "not found", 405: "method not allowed",
          413: "body too large", 431: "headers too large", 501: "unsupported request"}


def build(folder):
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    emulators = {"arm64": "QEMU_AARCH64", "x64": "QEMU_X86_64"}
    images, commands = {}, {}
    for cpu, variable in emulators.items():
        if cpu != host and not os.environ.get(variable):
            continue
        runner = [] if cpu == host else [os.environ[variable]]
        seed = [*runner, BOOT / "seeds" / f"oil-linux-{cpu}"]
        subprocess.run([*seed, "check", *SOURCES], check=True, timeout=30)
        for target in emulators:
            exe = folder / f"local-api-{cpu}-{target}"
            subprocess.run([*seed, "build", *SOURCES, "-o", exe, "--target", f"linux-{target}"],
                           check=True, timeout=30)
            image = exe.read_bytes()
            assert images.setdefault(target, image) == image, (cpu, target)
            if target == cpu:
                commands[cpu] = [*runner, exe]
    return commands


@contextmanager
def server(command, *args):
    proc = subprocess.Popen([*command, *args], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert select.select([proc.stdout], [], [], 10)[0], "missing startup port"
        line = proc.stdout.readline()
        assert line, proc.communicate(timeout=3)
        port = int(line)
        assert 1 <= port <= 65535
        yield port
        # No termination signal. The final client must see EOF and the server
        # must close its listener and exit successfully on its own.
        out, err = proc.communicate(timeout=5)
        assert (proc.returncode, out, err) == (0, b"", b""), (proc.returncode, out, err)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()


def exchange(port, wire, *, eof=False, split=False):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(10)
        sock.connect(("127.0.0.1", port))
        if split:
            # Even trailing whitespace must arrive before dispatch.
            sock.sendall(wire[:-1])
            assert not select.select([sock], [], [], 0.05)[0], "premature response"
            wire = wire[-1:]
        sock.sendall(wire)
        if eof:
            sock.shutdown(socket.SHUT_WR)
        data = b""
        while part := sock.recv(1024):
            data += part
            assert len(data) <= 512
        return data


def check(port, wire, status, expected=None, **options):
    response = exchange(port, wire, **options)
    headers, body = response.split(b"\r\n\r\n", 1)
    line, *fields = headers.split(b"\r\n")
    assert line.startswith(f"HTTP/1.1 {status} ".encode()), (wire, response)
    assert b"Connection: close" in fields and b"Content-Type: application/json" in fields
    assert b"Cache-Control: no-store" in fields
    if status == 405:
        assert b"Allow: GET, HEAD, POST" in fields
    if expected is None:
        expected = {"error": ERRORS[status]}
    payload = json.dumps(expected, separators=(",", ":")).encode()
    lengths = [field for field in fields if field.startswith(LENGTH)]
    assert lengths == [LENGTH + str(len(payload)).encode()], (wire, response)
    assert body == (b"" if wire.startswith(b"HEAD ") else payload), (wire, response)


def score(home, away, revision):
    return {"home": home, "away": away, "revision": revision}


def post(data):
    return POST + LENGTH + b"%d\r\n\r\n" % len(data) + data


def exercise(command):
    for args in ([""], ["0"], ["+1"], ["9x"], ["256"], ["1", "2"]):
        got = subprocess.run([*command, *args], capture_output=True, timeout=5)
        assert got.returncode == 2 and not got.stdout and got.stderr, (args, got)

    current = score(255, 2, 1)
    valid = b'{"home":9,"away":0,"revision":1}'
    attempt = post(valid)
    bad = [
        (b"GET /score HTTP/1.1\n\n", 400),
        (GET.replace(b"Host:", b"X:"), 400),
        (GET.replace(b"GET", b"HEAD").replace(b"Host:", b"X:"), 400),
        (GET.replace(b"/score", b"/other"), 404),
        (GET.replace(b"GET /score", b"HEAD /other"), 404),
        (attempt.replace(b"/score", b"/score?x"), 404),
        (attempt.replace(b"POST", b"PUT"), 405),
        (attempt.replace(b"POST", b"GET"), 400),
        (attempt.replace(b"application/json", b"text/plain"), 400),
        (attempt.replace(LENGTH, b"Content-Type: application/json\r\n" + LENGTH), 400),
        (POST + b"\r\n" + valid, 400),
        (attempt.replace(LENGTH, b"content-length: %d\r\n" % len(valid) + LENGTH), 400),
        (attempt.replace(LENGTH, b"Transfer-Encoding: chunked\r\n" + LENGTH), 400),
        (POST + b"Transfer-Encoding: chunked\r\n\r\n%x\r\n" % len(valid) + valid + b"\r\n0\r\n\r\n", 400),
        (POST + b"Transfer-Encoding: gzip\r\n\r\n", 501),
        (POST + LENGTH + b"257\r\n\r\n", 413),
        (GET[:-2] + b"X: x\r\n" * 16 + b"\r\n", 431),
        ((GET[:-2] + b"X: ").ljust(2045, b"x") + b"\r\n\r\n", 431),
    ]
    for length in (b"", b"-1", b"+2", b"1 2", b"1, 1", b"1x", b"9223372036854775808"):
        bad.append((POST + LENGTH + length + b"\r\n\r\n", 400))
    for body in (b"", b"{}", b"[]", valid[:-1], valid + b" null", valid + b"\0",
                 valid[:-1] + b',"extra":1}', valid.replace(b"away", b"h\\u006fme"),
                 valid.replace(b"away", b"\xff"), valid.replace(b"away", b"other"),
                 valid.replace(b'"revision":1', b'"revision":256')):
        bad.append((post(body), 400))
    for value in (b"01", b"-1", b"0.5", b"256", b"1e99", b"true", b'"9"', b"null", b"[9]"):
        bad.append((post(valid.replace(b"9", value)), 400))

    with server(command, str(len(bad) + 12)) as port:
        check(port, GET, 200, score(0, 0, 0))
        # Hit the 16-field, 2048-byte metadata and 256-byte body limits together.
        body = b'{"revision":0,"away":2.0,"h\\u006fme":255}'.ljust(256)
        header = POST + b"cOnTeNt-LeNgTh:\t0256 \r\n" + b"X: x\r\n" * 12 + b"X: "
        check(port, header.ljust(2044, b"x") + b"\r\n\r\n" + body, 200, current, split=True)
        check(port, GET.replace(b"GET", b"HEAD"), 200, current)
        check(port, post(body), 409, current)
        check(port, post(json.dumps(score(3, 1, 255)).encode()), 409, current)
        check(port, GET + attempt, 200, current)
        for wire, status in bad:
            check(port, wire, status)
        # A syntactically valid JSON prefix is insufficient. An explicit
        # EOF is a 400 and an idle peer gets disconnected after five seconds.
        truncated = post(valid + b" ")[:-1]
        check(port, truncated, 400, eof=True)
        start = time.monotonic()
        idle = exchange(port, truncated)
        assert idle == b"" and time.monotonic() - start >= 4.9
        empty = exchange(port, b"", eof=True)
        assert empty == b""
        check(port, GET, 200, current)
        check(port, attempt, 200, score(9, 0, 2))
        check(port, GET, 200, score(9, 0, 2))

    # Exercise the default budget, a fresh state, and the maximum revision.
    for args, count in (([], 64), (["255"], 255)):
        with server(command, *args) as port:
            for i in range(count):
                body = json.dumps(score(i, 255 - i, i)).encode()
                check(port, post(body), 200, score(i, 255 - i, i + 1))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for cpu, command in build(Path(tmp)).items():
            exercise(command)
            print(f"Verified local JSON API on linux-{cpu} over 127.0.0.1")
