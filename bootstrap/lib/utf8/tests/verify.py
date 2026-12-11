"""Independently compare Oil output to Python's strict UTF-8 codec."""
import os
import platform
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SEEDS = HERE.parents[1] / "seeds"


def check_program(folder, name, libraries, executions):
    sources = [HERE / f"{lib}.oil" for lib in libraries]
    sources.append(HERE / "tests" / f"{name}.oil")
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    for target, var in (("x64", "QEMU_X86_64"), ("arm64", "QEMU_AARCH64")):
        if target != host and os.environ.get(var):
            runners[target] = [os.environ[var]]
    images = {}
    for machine, runner in runners.items():
        seed = [*runner, SEEDS / f"oil-linux-{machine}"]
        for target in ("x64", "arm64"):
            out = folder / f"{name}-{machine}-{target}"
            subprocess.run([*seed, "build", *sources, "-o", out,
                            "--target", "linux-" + target], timeout=30, check=True)
            image = out.read_bytes()
            assert images.setdefault(target, image) == image, (machine, target, name)
            if machine == target:
                for args, expected in executions:
                    got = subprocess.run([*runner, out, *args], capture_output=True, timeout=90)
                    assert got.returncode == 0 and not got.stderr, (machine, name, got.stderr)
                    if got.stdout != expected:
                        mismatch = next((i for i, pair in enumerate(zip(got.stdout, expected))
                                         if pair[0] != pair[1]), min(len(expected), len(got.stdout)))
                        raise AssertionError((machine, name, mismatch,
                                              got.stdout[mismatch:mismatch+8], expected[mismatch:mismatch+8]))
                print(f"{name} verified on linux-{machine}")


def main():
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        scalars = "".join(chr(c) for c in range(0x110000) if not 0xd800 <= c <= 0xdfff)
        check_program(folder, "codec", ["codec"], [([], scalars.encode())])
        print(f"Compared all {len(scalars):,} scalar encodings and round trips")


if __name__ == "__main__":
    main()
