"""Compile both Linux targets with each available Oil seed and compare bytes."""
import hashlib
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


def main():
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        folder = Path(temp)
        seeds(folder)
        check(folder, "core", "core")
        check(folder, "request", "core", "request")
        check(folder, "headers", "core", "request", "headers")
        check(folder, "framing", "core", "request", "headers", "trailers", "framing")
        check(folder, "parser", *REQUEST)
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
