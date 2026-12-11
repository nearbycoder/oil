"""Check optional ELF storage and the boundaries of packed 32-bit pixels."""
import os
import platform
import subprocess
import tempfile
from pathlib import Path

from check_elf import check_elf

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    if host == "x64" and os.environ.get("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    images = {}
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        source = folder / "query.oil"
        source.write_text("fn main()->unit needs{stdout}{print(pixel_capacity())}")
        for arch, runner in runners.items():
            seed = ROOT / "seeds" / f"oil-linux-{arch}"
            compiler = [*runner, seed]
            check_elf(seed.read_bytes(), f"linux-{arch}")
            for effect, expr, reason in [
                ("stdout", "pixel_load(0)", b"missing effect"),
                ("stdout", "pixel_store(0,1)", b"missing effect"),
                ("native", "pixel_load(true)", b"invalid arguments"),
                ("native", "pixel_store(0,false)", b"invalid arguments"),
                ("native", "pixel_capacity(1)", b"invalid arguments"),
            ]:
                bad = folder / "bad.oil"
                bad.write_text(f"fn main()->unit needs{{{effect}}}{{let x={expr};}}")
                r = subprocess.run([*compiler, "check", bad], capture_output=True, timeout=10)
                assert r.returncode == 2 and reason in r.stderr, r
            for target in ("x64", "arm64"):
                for pixels, path in [(False, source), (True, HERE / "pixels.oil")]:
                    exe = folder / f"{arch}-{target}-{pixels}"
                    subprocess.run([*compiler, "build", path, "-o", exe,
                                    "--target", f"linux-{target}"], check=True, timeout=10)
                    image = exe.read_bytes()
                    check_elf(image, f"linux-{target}", pixels=pixels)
                    assert images.setdefault((target, pixels), image) == image
                    if arch != target:
                        continue
                    result = subprocess.run([*runner, exe], capture_output=True, timeout=20, check=True)
                    assert result.stdout == (b"A\n" if pixels else b"") + b"16777216\n"
                    if pixels:
                        for case in ("load", "store", "huge", "huge-store", "color", "cell"):
                            r = subprocess.run([*runner, exe, case], capture_output=True, timeout=5)
                            assert r.returncode == 2 and not r.stdout, (case, r)
            print(f"Verified all 16,777,216 optional packed pixels on linux-{arch}")


if __name__ == "__main__":
    main()
