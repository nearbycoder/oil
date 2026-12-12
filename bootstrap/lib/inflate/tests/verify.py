"""Cross-compile every decoder test on all available seed architectures."""
import argparse
import os
import platform
import subprocess
import tempfile
from pathlib import Path

import bitstreams
import differential
import limits
import streams

HERE = Path(__file__).resolve().parents[1]
SOURCES = ["../codec/common.oil", "../codec/checksum.oil", "inflate.oil", "gzip.oil", "dictionary.oil"]
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for arch, key in [("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")]:
    if arch != HOST and os.getenv(key):
        RUNNERS[arch] = [os.environ[key]]


def run_test(folder, name, cases, sources=SOURCES):
    images = {}
    for host, runner in RUNNERS.items():
        for target in ("x64", "arm64"):
            path = folder / f"{Path(name).stem}-{host}-{target}"
            seed = HERE.parents[1] / "seeds" / f"oil-linux-{host}"
            subprocess.run([*runner, seed, "build", *sources, name, "-o", path, "--target",
                            f"linux-{target}"], timeout=20, check=True)
            data = path.read_bytes()
            if images.setdefault(target, data) != data:
                raise AssertionError(("cross-build mismatch", name, host, target))
            if host == target:
                for i, (args, raw, answer, status, errors) in enumerate(cases):
                    proc = subprocess.run([*runner, path, *args], input=raw, capture_output=True,
                                          timeout=30)
                    if (proc.returncode, proc.stdout, proc.stderr) != (status, answer, errors):
                        raise AssertionError((name, host, i, args, proc.returncode, proc.stdout[:50],
                                              proc.stderr, status, answer[:50], errors))
                print(f"Verified {name} on linux-{host}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stress", action="store_true", help="include 8 MiB input and 16 MiB output cases")
    large = parser.parse_args().stress
    with tempfile.TemporaryDirectory() as folder:
        run_test(Path(folder), "tests/bits.oil", [([], b"", b"", 0, b"")])
        run_test(Path(folder), "tests/ranges.oil", [([], b"", b"", 0, b"")])
        run_test(Path(folder), "tests/trees.oil", [([], b"", b"", 0, b"")])
        run_test(Path(folder), "tests/matches.oil", [([], b"", b"", 0, b"")])
        run_test(Path(folder), "tests/prefix.oil", list(streams.prefix_cases()), SOURCES[:3])
        cases = [*streams.stored_cases(), *streams.zlib_cases(), *streams.fixed_cases(),
                 *streams.dynamic_cases(), *streams.gzip_cases(), *streams.member_cases(),
                 *streams.multiblock_cases(), *streams.dictionary_cases(), *bitstreams.malformed_trees(),
                 *bitstreams.window_cases(), *bitstreams.distance_table()]
        run_test(Path(folder), "tests/decode.oil", cases)
        commands = list(streams.command_cases())
        if large:
            commands.extend(limits.cases())
        run_test(Path(folder), "examples/unpack.oil", commands, SOURCES[:4])
        run_test(Path(folder), "tests/batch.oil", list(differential.batches(differential.mutations())))


if __name__ == "__main__":
    main()
