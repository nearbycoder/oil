"""Real HTTP clients over loopback and Unix sockets, plus binary RESP2."""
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
                ((b"exists", key, key, b"missing"), b":2\r\n"),
                ((b"mget", key, b"missing", key), b"*3\r\n" + bulk(data) + miss + bulk(data)),
                ((b"MGET", key, key, key, key, key), b"*5\r\n" + bulk(data) * 5),
                ((b"DEL", key, b"n" * 65), invalid),
                ((b"TTL", key), b":-1\r\n"),
                ((b"PEXPIRE", key, b"60000"), b":1\r\n"),
                ((b"TTL", key), b":60\r\n"),
                ((b"PERSIST", key), b":1\r\n"),
                ((b"PERSIST", key), b":0\r\n"),
                ((b"PTTL", key), b":-1\r\n"),
                ((b"EXPIRE", key, b"-1"), b":1\r\n"),
                ((b"PTTL", key), b":-2\r\n"),
                ((b"PEXPIRE", key, b"90"), b":0\r\n"),
                ((b"GETDEL", key), miss),
                ((b"SET", key, b"temporary"), ok),
                ((b"EXPIRE", key, b"9223372036854776"), invalid),
                ((b"PEXPIRE", key, b"-"), invalid),
                ((b"GETDEL", key), bulk(b"temporary")),
                ((b"SET", key, b""), ok),
                ((b"SET", b"second", data), ok),
                ((b"DEL", key, key, b"second"), b":2\r\n"),
                ((b"SET", key, data), ok),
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
            stream.sendall(cmd(b"EXPIRE", b"127", b"60") + cmd(b"PTTL", b"127"))
            receive(stream, b":1\r\n")
            ttl = b""
            while not ttl.endswith(b"\r\n"):
                digit = stream.recv(1)
                assert digit and len(ttl) < 10
                ttl += digit
            assert ttl.startswith(b":") and 0 < int(ttl[1:]) <= 60000
            stream.sendall(cmd(b"GET", b"127"))
            receive(stream, bulk(b"v"))


@contextlib.contextmanager
def loopback(program, connections, timeout_ms=5000):
    proc = subprocess.Popen([*program, "0", str(connections), str(timeout_ms)], stdout=subprocess.PIPE)
    try:
        port = int(proc.stdout.readline())
        assert 0 < port <= 65535
        yield ("127.0.0.1", port)
        assert proc.wait(10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def request(method, path, body=b""):
    return (f"{method} {path} HTTP/1.1\r\nHost: local\r\n"
            f"Content-Length: {len(body)}\r\n\r\n").encode() + body


def read_http(sock, expected, status=200):
    response = http.client.HTTPResponse(sock)
    response.begin()
    assert response.status == status and response.read() == expected, (response.status, status)


def check_loopback(program):
    with loopback(program, 7 + 1 + 1 + 24 + 3 + 4) as address:
        with contextlib.ExitStack() as sockets:
            peers = []
            for i in range(7):
                peer = sockets.enter_context(socket.create_connection(address, 3))
                peer.sendall(request("PUT", f"/cache/{i}", bytes([i]) * 4096)[:-1])
                peers.append(peer)
            # The eighth request must complete while seven bodies are incomplete.
            with socket.create_connection(address, 3) as health:
                health.sendall(request("GET", "/health"))
                read_http(health, b"ok\n")
            with socket.create_connection(address, 3) as missing:
                missing.sendall(request("GET", "/cache/0"))
                read_http(missing, b"", 404)
            for i in reversed(range(7)):
                peers[i].sendall(bytes([i]))
                peers[i].shutdown(socket.SHUT_WR)
            for peer in peers:
                read_http(peer, b"", 204)
        for _ in range(3):
            with contextlib.ExitStack() as sockets:
                batch = [sockets.enter_context(socket.create_connection(address, 5)) for _ in range(8)]
                for i, peer in enumerate(batch):
                    peer.sendall(request("GET", f"/cache/{i % 7}"))
                for i in reversed(range(8)):
                    read_http(batch[i], bytes([i % 7]) * 4096)
        # Wait until the first reply has started before replacing its value.
        with socket.create_connection(address, 3) as reader:
            reader.sendall(request("GET", "/cache/0"))
            assert reader.recv(1, socket.MSG_PEEK) == b"H"
            with socket.create_connection(address, 3) as writer:
                writer.sendall(request("PUT", "/cache/0", b"updated"))
                read_http(writer, b"", 204)
            read_http(reader, b"\0" * 4096)
        with socket.create_connection(address, 3) as new:
            new.sendall(request("GET", "/cache/0"))
            read_http(new, b"updated")
        # Each of these connections must be reclaimed, including the early EOF.
        with socket.create_connection(address, 3):
            pass
        with socket.create_connection(address, 3) as invalid:
            invalid.sendall(b"malformed\r\n\r\n")
            read_http(invalid, b"", 400)
        with socket.create_connection(address, 3) as too_big:
            too_big.sendall(request("PUT", "/cache/4", b"x" * 4097)[:-4097])
            read_http(too_big, b"", 413)
        with socket.create_connection(address, 3) as last:
            last.sendall(request("GET", "/cache/4"))
            read_http(last, b"\x04" * 4096)
    with loopback(program, 2, 300) as address:
        with socket.create_connection(address, 3) as stalled:
            stalled.sendall(b"GET /hea")
            assert stalled.recv(1) == b""
        with socket.create_connection(address, 3) as health:
            health.sendall(request("GET", "/health"))
            read_http(health, b"ok\n")


if __name__ == "__main__":
    service, tcp, *prefix = sys.argv[1:]
    check_http([*prefix, service])
    check_resp([*prefix, service])
    check_loopback([*prefix, tcp])
    print("Unix HTTP, concurrent loopback HTTP and RESP2 sessions passed")
