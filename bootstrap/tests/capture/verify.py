"""Check all stdout paths, error recovery and capture storage on both seeds."""
import os
import platform
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    host = {"aarch64": "arm64", "x86_64": "x64"}[platform.machine()]
    runners = {host: []}
    if host == "x64" and os.environ.get("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    payload = '{"scene":18446744073709551615\nλ}\n0'.encode() + b"\x00ABA\x01"
    images = {}
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        for arch, runner in runners.items():
            compiler = [*runner, ROOT / "seeds" / f"oil-linux-{arch}"]
            for effects, expr, diagnostic in [
                ("native", "capture_begin(0,1)", b"missing effect"),
                ("stdout", "capture_begin(0,1)", b"missing effect"),
                ("native", "capture_end()", b"missing effect"),
                ("stdout", "capture_end()", b"missing effect"),
                ("native,stdout", "capture_begin(0,true)", b"invalid arguments"),
            ]:
                invalid = folder / "bad.oil"
                invalid.write_text(f"fn main()->unit needs{{{effects}}}{{let x={expr};}}")
                r = subprocess.run([*compiler, "check", invalid], capture_output=True, timeout=10)
                assert r.returncode == 2 and diagnostic in r.stderr, r
            for target in ("x64", "arm64"):
                exe = folder / f"app-{arch}-{target}"
                subprocess.run([*compiler, "build", HERE / "main.oil", "-o", exe,
                                "--target", f"linux-{target}"], check=True, timeout=15)
                assert images.setdefault(target, exe.read_bytes()) == exe.read_bytes()
                if arch == target:
                    r = subprocess.run([*runner, exe], capture_output=True, input=b"", timeout=20)
                    assert (r.returncode, r.stdout, r.stderr) == (
                        0, b"before\n" + payload + b"OK\nafter\n", b"diagnostic"), r
            print(f"Verified bounded stdout capture and recovery on linux-{arch}")


if __name__ == "__main__":
    main()
