"""Run the bounded Oil HTTP client against a loopback HTTP/1.1 fixture."""
import json
import os
import platform
import resource
import socket
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = Path(os.getenv("OIL_SEED_DIR", HERE.parents[2] / "seeds")).resolve()
PARSER = ("core", "request", "headers", "trailers", "framing", "chunks", "parser")
FILES = [HERE.parents[1] / "http" / (name + ".oil") for name in PARSER]
FILES += [HERE / "client.oil", HERE / "tests.oil"]
TOKEN = b"0123456789abcdef0123456789abcdef"
BODY = b'{"id":42}'


def check(compiler, folder):
    command = [*compiler, "check", "--json", "--all", "--checked"]
    subprocess.run([*command, *FILES], check=True, timeout=15)
    for effects, call, error in [
        ("local", "let h = loopback_try_connect(1);", "missing effect"),
        ("network", "let h = loopback_try_connect(1);", "missing effect"),
        ("network, local", 'let h = loopback_try_connect("1");', "invalid arguments"),
        ("network, local", "loopback_try_connect(1);", "discarded result"),
    ]:
        source = folder / "bad.oil"
        source.write_text(f"fn main() -> unit needs {{ {effects} }} {{ {call} }}")
        run = subprocess.run([*command, source], capture_output=True, timeout=15)
        assert run.returncode == 2, run
        assert error in json.loads(run.stdout)["diagnostics"][0]["message"], run


def request(peer, port, target, body, authorized):
    expected = [target + b" HTTP/1.1", f"Host: 127.0.0.1:{port}".encode(),
                b"Connection: close", b"Accept: application/json"]
    if authorized:
        expected.append(b"Authorization: Bearer " + TOKEN)
    if body is not None:
        expected += [b"Content-Type: application/json", f"Content-Length: {len(body)}".encode()]
    with peer.makefile("rb") as stream:
        for line in expected:
            actual = stream.readline(2048)
            assert actual == line + b"\r\n", (line, actual)
        assert stream.readline(2) == b"\r\n"
        if body:
            assert stream.read(len(body)) == body


def serve(server, port):
    large = bytes(range(256)) * 256
    for target, body, authorized, response in [
        (b"GET /item?id=42", None, True, b"200 OK\r\nContent-Length: 9\r\n\r\n" + BODY),
        (b"POST /item", BODY, True, b"409 Conflict\r\nTransfer-Encoding: chunked\r\n\r\n"
                                    b"2\r\nst\r\n3\r\nale\r\n0\r\n\r\n"),
        (b"PUT /item", BODY, True, b"200 OK\r\nContent-Length: 7\r\n\r\nupdated"),
        (b"DELETE /item", BODY, True, b"204 No Content\r\n\r\n"),
        (b"DELETE /item/42", None, False, b"404 Not Found\r\nContent-Length: 0\r\n\r\n"),
        (b"POST /empty", b"", False, b"204 No Content\r\n\r\n"),
        (b"POST /echo", large, False, b"200 OK\r\nContent-Length: 65536\r\n\r\n" + large),
        (b"GET /truncated", None, False, b"200 OK\r\nContent-Length: 4\r\n\r\nabc"),
        (b"GET /duplicate", None, False, b"200 OK\r\nContent-Length: 0\r\nContent-Length: 0\r\n\r\n"),
        (b"GET /interim", None, False, b"100 Continue\r\n\r\n"),
        (b"GET /oversize", None, False, b"200 OK\r\nContent-Length: 65537\r\n\r\n"),
        (b"GET /fields", None, False, b"200 OK\r\n" + b"X: value\r\n" * 33 + b"\r\n"),
        (b"GET /metadata", None, False, b"200 OK\r\nX: " + b"a" * 8192 + b"\r\n\r\n"),
        (b"GET /timeout", None, False, None),
        (b"GET /again", None, False, b"404 Not Found\r\nConnection: close\r\n\r\ngone"),
    ]:
        with server.accept()[0] as peer:
            peer.settimeout(3)
            request(peer, port, target, body, authorized)
            if response is None:
                # Leave a partial reply unreadable until the client's deadline.
                peer.sendall(b"HTTP/1.1 200 ")
                assert peer.recv(1) == b""
            else:
                peer.sendall(b"HTTP/1.")
                time.sleep(0.002)
                peer.sendall(b"1 " + response)


def exercise(command):
    with socket.socket() as server, socket.socket() as refused:
        server.bind(("127.0.0.1", 0))
        server.listen(16)
        server.settimeout(5)
        port = server.getsockname()[1]
        # Reserve another port without listening. An asynchronous connect
        # to it must fail, and each attempt must release its socket and slot.
        refused.bind(("127.0.0.1", 0))
        for limit in (4, 24):
            args = [*command, str(port)]
            if limit != 4:
                args.append(str(refused.getsockname()[1]))

            def restrict():
                resource.setrlimit(resource.RLIMIT_NOFILE, (limit, limit))

            with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  preexec_fn=restrict) as child:
                try:
                    if limit == 4:
                        for _ in range(2):
                            with server.accept()[0] as peer:
                                peer.settimeout(3)
                                assert peer.recv(1) == b""
                    else:
                        serve(server, port)
                    output = child.communicate(timeout=5)[0]
                    assert (child.returncode, output) == (0, b"ok\n"), (child.returncode, output)
                finally:
                    if child.poll() is None:
                        child.kill()


def verify():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    for arch, key in [("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")]:
        if arch != host and os.getenv(key):
            runners[arch] = [os.environ[key]]
    images = {}
    for arch, runner in runners.items():
        compiler = [*runner, SEEDS / f"oil-linux-{arch}"]
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            check(compiler, folder)
            for target in ("x64", "arm64"):
                image = folder / target
                subprocess.run([*compiler, "build", "--checked", *FILES, "-o", image,
                                "--target", f"linux-{target}"], check=True, timeout=15)
                data = image.read_bytes()
                assert images.setdefault(target, data) == data
            exercise([*runner, folder / arch])
            print(f"Verified loopback_try_connect and HTTP client on linux-{arch} --checked")


if __name__ == "__main__":
    verify()
