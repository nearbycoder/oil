"""Exercise exclusive file reads, descriptor lifetime and stdin on Linux."""
import os
import platform
import resource
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def cap_descriptors():
    # Fewer descriptors than the number of opens in each test loop.
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))


def verify():
    arch = {"aarch64": "arm64", "x86_64": "x64"}[platform.machine()]
    targets = {arch: []}
    if arch == "x64" and os.environ.get("QEMU_AARCH64"):
        targets["arm64"] = [os.environ["QEMU_AARCH64"]]
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        empty, data, full, absent = [folder / n for n in ("empty", "a file", "full", "absent")]
        empty.touch()
        data.write_bytes(bytes(range(256)) * 4096)
        full.write_bytes(bytes(range(256)) * 16384)
        images = {}
        for host, runner in targets.items():
            compiler = [*runner, ROOT / "seeds" / f"oil-linux-{host}"]
            bad = folder / "bad.oil"
            for effects, body, diagnostic in [
                ("native", 'file_read("file",0,1)', "missing effect"),
                ("fs", 'file_read("file",0,1)', "missing effect"),
                ("fs", 'redirect_input("file")', "missing effect"),
                ("native", 'redirect_input("file")', "missing effect"),
                ("native", "read_cells(0,1)", "missing effect"),
                ("stdin", "read_cells(0,1)", "missing effect"),
                ("stdout", "process_exit(1)", "missing effect"),
                ("native", "process_exit(true)", "invalid arguments"),
                ("native,fs", 'file_read(1,0,1)', "invalid arguments"),
                ("native,stdin", 'read_cells(0,false)', "invalid arguments"),
            ]:
                bad.write_text(f"fn main()->unit needs{{{effects}}}{{let x={body};}}")
                check = subprocess.run([*compiler, "check", bad], capture_output=True, timeout=10)
                assert check.returncode == 2 and diagnostic.encode() in check.stderr, check
            for target in ("x64", "arm64"):
                exe = folder / f"{host}-{target}"
                subprocess.run([*compiler, "build", HERE / "file.oil", "-o", exe,
                                "--target", f"linux-{target}"], check=True, timeout=15)
                assert images.setdefault(target, exe.read_bytes()) == exe.read_bytes()
                if host != target:
                    continue
                for args, status, output in [
                    ([empty, data, absent], 0, b"\0\xffBdone\n"),
                    (["exit"], 1, b""),
                    (["diff"], 2, b""),
                    (["full", full], 0, b""),
                ]:
                    r = subprocess.run([*runner, exe, *args], input=b"A\0\xffB",
                                       preexec_fn=cap_descriptors, capture_output=True, timeout=20)
                    assert (r.returncode, r.stdout, r.stderr) == (status, output, b""), r
                print(f"Verified file, stdin, exit, effects and descriptor bounds on linux-{target}")


if __name__ == "__main__":
    verify()
