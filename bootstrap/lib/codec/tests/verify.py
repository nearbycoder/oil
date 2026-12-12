"""Cross-compile on each available seed and compare images and behavior."""
import argparse
import os
import platform
import subprocess
import tempfile
from pathlib import Path

import examples
import stress
import vectors

HERE = Path(__file__).resolve().parents[1]
SEEDS = HERE.parents[1] / "seeds"
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for arch, key in (("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")):
    if arch != HOST and os.getenv(key):
        RUNNERS[arch] = [os.environ[key]]


def verify(folder, name, sources, cases, extra=None):
    images = {}
    for host, runner in RUNNERS.items():
        seed = [*runner, SEEDS / f"oil-linux-{host}"]
        for target in ("x64", "arm64"):
            binary = folder / f"{name}-{host}-{target}"
            subprocess.run([*seed, "build", "--must-use", "--strict-borrows", *sources, "-o", binary,
                            "--target", "linux-" + target], timeout=30, check=True)
            image = binary.read_bytes()
            if images.setdefault(target, image) != image:
                raise AssertionError((name, target, "different images between seeds"))
            if host == target:
                for args, raw, expected, status, errors in cases:
                    proc = subprocess.run([*runner, binary, *args], input=raw, capture_output=True,
                                          timeout=60)
                    if (proc.returncode, proc.stderr) != (status, errors):
                        raise AssertionError((name, host, args, proc.returncode, proc.stderr, status, errors))
                    if proc.stdout != expected:
                        offset = next((i for i, (a, b) in enumerate(zip(proc.stdout, expected))
                                       if a != b), min(len(proc.stdout), len(expected)))
                        raise AssertionError((name, host, args, offset,
                                              proc.stdout[offset:offset+16], expected[offset:offset+16]))
                if extra:
                    extra([*runner, binary])
                print(f"Verified {name} on linux-{host}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stress", action="store_true", help="run large stream and raster checks")
    large = parser.parse_args().stress
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        verify(folder, "spans", ["common.oil", "tests/spans.oil"], [([], b"", b"", 0, b"")])

        v = vectors.Vectors()
        vectors.hex_vectors(v)
        vectors.base64_encode_vectors(v)
        vectors.base64_decode_vectors(v)
        vectors.base32_encode_vectors(v)
        vectors.base32_decode_vectors(v)
        vectors.percent_vectors(v)
        vectors.varint_vectors(v)
        vectors.sleb_vectors(v)
        vectors.zigzag_vectors(v)
        vectors.adler_vectors(v)
        vectors.crc_vectors(v)
        vectors.wire_vectors(v)
        vectors.int_vectors(v)
        vectors.base85_vectors(v)
        vectors.qp_vectors(v)
        vectors.crockford_vectors(v)
        vectors.uuid_vectors(v)
        vectors.zlib_vectors(v)
        dispatch, cases = v.build(folder)
        libs = ["common.oil", "hex.oil", "base64.oil", "base64-table.oil", "base32.oil",
                "percent.oil", "varint.oil", "checksum.oil", "wire.oil", "zlib.oil",
                "base85.oil", "quoted-printable.oil", "crockford.oil", "uuid.oil"]
        verify(folder, "codec guards", [*libs, "tests/guards.oil"], [([], b"", b"", 0, b"")])
        libs.extend(["tests/integers.oil", "tests/checksums.oil"])
        verify(folder, f"{v.count:,} codec cases", [*libs, dispatch, "tests/transform.oil"], cases)
        base64 = ["common.oil", "base64.oil", "base64-table.oil", "examples/base64.oil"]
        verify(folder, "streaming Base64", base64, examples.base64_stream(),
               stress.streaming if large else None)
        verify(folder, "Base85 filter", ["common.oil", "base85.oil", "examples/bounded.oil",
                                         "examples/base85.oil"], examples.base85_cases())
        zlib = ["common.oil", "wire.oil", "checksum.oil", "zlib.oil", "examples/bounded.oil"]
        verify(folder, "stored zlib streams", [*zlib, "examples/zlib.oil"], examples.zlib_stream(),
               stress.zlib_limit if large else None)
        verify(folder, "RGB24 PNG", ["../ascii.oil", "../parse.oil", *zlib, "examples/png.oil"],
               examples.png_cases(), stress.decoded_frames if large else None)


if __name__ == "__main__":
    main()
