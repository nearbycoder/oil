"""Compile both Linux targets with each available Oil seed and compare bytes."""
import datetime
import email.utils
import hashlib
import http.client
import io
import os
import platform
import subprocess
import tempfile
from pathlib import Path

from socket_peer import persistent, sample, wire

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT.parents[1]
REQUEST = ("core", "request", "headers", "trailers", "framing", "chunks", "parser")
RESPONSE = ("core", "response", "emit")
CONDITIONS = (*REQUEST, "date", "etag", "conditions")
RETRIEVAL = (*CONDITIONS, "ranges", "response", "emit", "range_writer", "retrieval")
SERVER = (*REQUEST, "query", "response", "emit", "chunk_writer", "local")
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for cpu, key in (("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")):
    if cpu != HOST and os.environ.get(key):
        RUNNERS[cpu] = [os.environ[key]]


def seeds(folder):
    for entry in (BOOT / "SHA256SUMS").read_text().splitlines():
        checksum, name = entry.split()
        data = (BOOT / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == checksum
        output = folder / Path(name).name
        output.write_bytes(data)
        output.chmod(0o700)


def build(folder, source, libraries):
    name = Path(source).stem
    sources = [ROOT / (lib + ".oil") for lib in libraries] + [ROOT / source]
    images = {}
    commands = {}
    for host, prefix in RUNNERS.items():
        compiler = [*prefix, folder / f"oil-linux-{host}"]
        for target in ("x64", "arm64"):
            out = folder / f"{name}-{host}-{target}"
            subprocess.run([*compiler, "build", *sources, "-o", out, "--target",
                            f"linux-{target}"], check=True, timeout=20)
            image = out.read_bytes()
            assert images.setdefault(target, image) == image, (name, host, target)
            if host == target:
                commands[target] = [*prefix, out]
    return commands


def check(folder, name, *libs):
    for cmd in build(folder, f"tests/{name}.oil", [*libs, "tests/assertions"]).values():
        subprocess.run(cmd, check=True, timeout=15)


def check_dates(folder):
    stamps = [0, 951827696, 4107542400, 253402300799, *(i * 123731983 for i in range(2048))]
    epoch = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
    expected = "".join(email.utils.format_datetime(epoch + datetime.timedelta(seconds=s),
                                                   usegmt=True) for s in stamps)
    for cmd in build(folder, "tests/date.oil", ("core", "date", "tests/assertions")).values():
        assert subprocess.check_output(cmd, timeout=15) == expected.encode("ascii")


def check_retrieval(folder):
    class Buffer:
        def __init__(self, wire):
            self.wire = wire

        def makefile(self, mode):
            assert mode == "rb"
            return io.BytesIO(self.wire)

    for cmd in build(folder, "examples/partial_get.oil", RETRIEVAL).values():
        reply = http.client.HTTPResponse(Buffer(subprocess.check_output(cmd, timeout=15)))
        reply.begin()
        assert reply.status == 206 and reply.will_close
        assert reply.getheader("ETag") == '"rev3"'
        assert reply.getheader("Content-Range") == "bytes 4-11/12"
        assert reply.getheader("Content-Type") == "text/plain"
        assert reply.getheader("Last-Modified") == "Sun, 06 Nov 1994 08:49:37 GMT"
        assert reply.getheader("Date") == "Sun, 06 Nov 1994 08:49:38 GMT"
        assert reply.length == 8 and reply.read() == b"document"


def main():
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        folder = Path(temp)
        seeds(folder)
        check(folder, "core", "core")
        check_dates(folder)
        check(folder, "request", "core", "request")
        check(folder, "headers", "core", "request", "headers")
        check(folder, "etag", "core", "request", "headers", "etag")
        check(folder, "encoding", *REQUEST, "encoding", "response", "emit")
        check(folder, "conditions", *CONDITIONS, "response", "emit", "chunk_writer")
        check(folder, "ranges", "core", "request", "headers", "ranges", "response", "emit", "range_writer")
        check(folder, "retrieval", *RETRIEVAL)
        check_retrieval(folder)
        check(folder, "framing", "core", "request", "headers", "trailers", "framing")
        check(folder, "parser", *REQUEST)
        check(folder, "reply", *REQUEST)
        check(folder, "roundtrip", *RETRIEVAL, "query", "encoding", "chunk_writer")
        check(folder, "partials", *REQUEST, "errors")
        check(folder, "chunks", *REQUEST)
        check(folder, "trailers", *REQUEST)
        check(folder, "query", *REQUEST, "query")
        check(folder, "response", "core", "response")
        check(folder, "emit", *RESPONSE)
        check(folder, "local", *REQUEST, "local")
        for cmd in build(folder, "tests/wire.oil", [*REQUEST, "local", "tests/assertions"]).values():
            wire(cmd, folder)
        check(folder, "chunk_writer", *RESPONSE, "chunk_writer")
        for cmd in build(folder, "examples/server.oil", SERVER).values():
            sample(cmd, folder)
            persistent(cmd, folder)
        print("HTTP checks passed on", ", ".join(RUNNERS))


if __name__ == "__main__":
    main()
