"""Real HTTP and binary RESP clients on temporary owner-only Unix sockets."""
import contextlib
import http.client
import os
import socket
import subprocess
import sys
import tempfile
import time


@contextlib.contextmanager
def serve(program, mode, connections):
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        path = directory + "/service"
        proc = subprocess.Popen([*program, mode, path, str(connections)], stdout=subprocess.PIPE)
        try:
            assert proc.stdout.readline() == b"ready\n"
            assert os.stat(path).st_mode & 0o077 == 0
            yield path
            assert proc.wait(10) == 0
            assert not os.path.exists(path)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


def client(path):
    stream = socket.socket(socket.AF_UNIX)
    stream.settimeout(10)
    stream.connect(path)
    return stream


def check_http(program):
    data = b"\x00\xff\r\n" * 1024
    cases = [
        ("GET", "/health", b"", 200, b"ok\n"),
        ("PUT", "/cache/a%2Fb", data, 204, b""),
        ("GET", "/cache/a%2fb?ignored=yes", b"", 200, data),
        ("HEAD", "/cache/a%2Fb", b"", 200, b""),
        ("GET", "/cache/a/b", b"", 404, b""),
        ("GET", "/cache/", b"", 404, b""),
        ("POST", "/cache/a", b"", 405, b""),
        ("GET", "/cache/" + "a" * 65, b"", 400, b""),
        ("DELETE", "/cache/a%2Fb", b"", 204, b""),
        ("GET", "/cache/a%2Fb", b"", 404, b""),
        ("PUT", "/cache/a", data + b"!", 413, b""),
    ]
    with serve(program, "http", len(cases)) as path:
        for method, target, body, status, expected in cases:
            with client(path) as stream:
                stream.sendall((f"{method} {target} HTTP/1.1\r\nHost: test\r\n"
                                f"Content-Length: {len(body)}\r\n\r\n").encode() + body)
                response = http.client.HTTPResponse(stream, method=method)
                response.begin()
                assert response.status == status, (target, response.status, status)
                assert response.read() == expected, target
                if status == 405:
                    assert response.getheader("Allow") == "GET, HEAD, PUT, DELETE"
                if method == "HEAD":
                    assert response.getheader("Content-Length") == str(len(data))


def bulk(value):
    return b"$%d\r\n" % len(value) + value + b"\r\n"


def cmd(*args):
    return b"*%d\r\n" % len(args) + b"".join(bulk(a) for a in args)


def receive(stream, expected):
    buf = b""
    while len(buf) < len(expected):
        chunk = stream.recv(len(expected) - len(buf))
        assert chunk, (len(buf), expected[:60])
        buf += chunk
    assert buf == expected, (buf[:120], expected[:120])


def check_resp(program):
    key = b"\x00x\r\n"
    data = bytes(range(256)) * 16
    ok, miss = b"+OK\r\n", b"$-1\r\n"
    invalid = b"-ERR invalid command or argument\r\n"
    with serve(program, "resp", 4) as path:
        with client(path) as stream:
            for byte in cmd(b"piNG", key):
                stream.sendall(bytes([byte]))
            receive(stream, bulk(key))
            cases = [
                ((b"PING",), b"+PONG\r\n"),
                ((b"get", key), miss),
                ((b"Set", key, data, b"NX"), ok),
                ((b"SET", key, b"other", b"NX"), miss),
                ((b"GET", key), bulk(data)),
                ((b"EXISTS", key), b":1\r\n"),
                ((b"SET", key, b"", b"ex", b"60", b"XX"), ok),
                ((b"GET", key), bulk(b"")),
                ((b"SET", key, data, b"xx", b"px", b"1"), ok),
            ]
            stream.sendall(b"".join(cmd(*args) for args, _ in cases))
            receive(stream, b"".join(reply for _, reply in cases))
            time.sleep(0.02)
            stream.sendall(cmd(b"GET", key) + cmd(b"SET", b"", b"persist"))
            receive(stream, miss + ok)
        with client(path) as stream:
            stream.sendall(cmd(b"GET", b"") + cmd(b"DEL", b"") * 2)
            receive(stream, bulk(b"persist") + b":1\r\n:0\r\n")
            for extra in [(b"px", b"0"), (b"ex", b"18446744073709552"), (b"xx", b"nx"), (b"px",)]:
                stream.sendall(cmd(b"SET", key, b"x", *extra))
                receive(stream, invalid)
            stream.sendall(cmd(b"GET", key) + cmd(b"SET", b"k" * 65, b"v"))
            receive(stream, miss + invalid)
            stream.sendall(b"".join(cmd(b"set", str(i).encode(), b"v") for i in range(129)))
            receive(stream, ok * 128 + b"-ERR cache full\r\n")
        with client(path) as stream:
            stream.sendall(b"*2\r\n$3\r\nGET\r\n$4097\r\n")
            receive(stream, b"-ERR invalid frame\r\n")
            assert not stream.recv(1)
        with client(path) as stream:
            stream.sendall(cmd(b"GET", b"127"))
            receive(stream, bulk(b"v"))


if __name__ == "__main__":
    check_http(sys.argv[1:])
    check_resp(sys.argv[1:])
    print("HTTP cache and RESP2 sessions passed")
