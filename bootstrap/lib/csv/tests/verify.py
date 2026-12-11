"""Build and execute Oil CSV tests with each available seed."""
import os
import platform
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT.parents[1] / "seeds"
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for cpu, key in (("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")):
    if cpu != HOST and os.environ.get(key):
        RUNNERS[cpu] = [os.environ[key]]


def build(folder, source, *libraries):
    name = Path(source).stem
    sources = [ROOT / (lib + ".oil") for lib in libraries] + [ROOT / source]
    images = {}
    commands = {}
    for host, prefix in RUNNERS.items():
        compiler = [*prefix, SEEDS / f"oil-linux-{host}"]
        for target in ("x64", "arm64"):
            out = folder / f"{name}-{host}-{target}"
            subprocess.run([*compiler, "build", *sources, "-o", out, "--target",
                            f"linux-{target}"], check=True, timeout=20)
            image = out.read_bytes()
            assert images.setdefault(target, image) == image, (name, host, target)
            if host == target:
                commands[target] = [*prefix, out]
    return commands


def run(cmd, args=(), data=b"", output=b"", status=0, stderr=b""):
    got = subprocess.run([*cmd, *args], input=data, capture_output=True, timeout=20)
    assert (got.returncode, got.stderr) == (status, stderr), (cmd, args, got.returncode, got.stderr)
    if got.stdout != output:
        at = next((i for i, (a, b) in enumerate(zip(got.stdout, output)) if a != b),
                  min(len(got.stdout), len(output)))
        raise AssertionError((cmd, args, at, got.stdout[at:at+32], output[at:at+32]))


def main():
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        for cmd in build(folder, "tests/layout.oil", "core", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/reader.oil", "core", "reader", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/errors.oil", "core", "reader", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/writer.oil", "core", "writer", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/rows.oil", "core", "reader", "writer", "rows", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/stream.oil", "core", "reader", "stream", "tests/assertions").values():
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                subprocess.run([*cmd, "1", "io"], stdin=fd, check=True, timeout=5)
            finally:
                os.close(fd)
            for cap in range(1, 9):
                run(cmd, [str(cap)], b'"a""b\n",\0,\r\n\nx')
                run(cmd, [str(cap), "bad"], b'"xy')
        for cmd in build(folder, "tests/sink.oil", "core", "reader", "writer", "rows",
                         "sink", "tests/assertions").values():
            run(cmd, output=b'",",x\r\n' * 2)
            with open("/dev/full", "wb") as full:
                subprocess.run([*cmd, "bad"], stdout=full, check=True, timeout=10)
        print("CSV checks passed on", ", ".join(RUNNERS))


if __name__ == "__main__":
    main()
