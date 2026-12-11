"""Check the supported ogrep subset against ripgrep without measuring speed."""

from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def search(path):
    cases = [
        ("", b""), ("", b"\n\nx"), ("x", b"one\ntwo\n"), ("two", b"one\ntwo"),
        ("wo", b"two two\nONE\r\ntwo\r\n"), ("λ", "λ\nxλx\nω\n".encode()),
        ("-v", b"-v\n-v\0\0\n"), ("[.]", b".\n[.]\n"),
        ("fold", b"a" * 65535 + b"fold\n\n\n" + b"b" * 200000 + b"fold"),
        ("ab", (b"ba\nab\n" * 40000) + b"\xffab"),
    ]
    for pattern, data in cases:
        for mode in ([], ["-n"], ["-c"], ["-v"]):
            flags = ["-F", *mode, "--", pattern]
            ref = subprocess.run(["rg", "--no-config", "-a", "--color=never", *flags],
                                 input=data, capture_output=True, timeout=10)
            got = subprocess.run([path, *flags], input=data, capture_output=True, timeout=10)
            if ref.returncode not in (0, 1) or (ref.returncode, ref.stdout) != (got.returncode, got.stdout):
                raise RuntimeError((flags, ref.returncode, got.returncode, ref.stdout[:80], got.stdout[:80]))
    print(f"ogrep and rg agree on {4 * len(cases)} output and exit-code checks")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder) / "ogrep"
        subprocess.run([ROOT / "target/release/oil", "build", ROOT / "bench/programs/ogrep.oil",
                        "-o", binary], check=True)
        search(binary)
