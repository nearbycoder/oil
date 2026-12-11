"""Check the compiled Oil CLI against deterministic, single-threaded ripgrep."""

import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[2] / "out" / "ogrep"
SAMPLE = b"one\nOne two\ntwo=2\n-one\n--\nfinal line"


def verify(binary):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "data file").write_bytes(b"one\nthree\n")
        (root / "--name").write_bytes(b"-one\ntwo\n")
        (root / "patterns").write_bytes(b"^one\r\ntwo=2\n")
        count = 0

        def check(*args, data=SAMPLE):
            nonlocal count
            count += 1

            def run(*command):
                return subprocess.run(
                    [*command, *args], cwd=root, input=data, capture_output=True, timeout=10
                )

            ref = run("rg", "--no-config", "--color=never", "-j1")
            actual = run(binary)
            if (actual.returncode, actual.stdout) != (ref.returncode, ref.stdout):
                raise AssertionError((args, data[:100], ref, actual))

        check("one")
        check("absent")
        check("one", "-")
        check("-")
        check("")
        check("--", "-one")
        check("--", "--")
        check("--no-config", "--color=never", "--ignore-case", "^one")
        check("--color", "never", "--regexp=two=2")
        check("--regexp=one", "--regexp", "two")
        check("--regexp=")
        check("--regexp", "--")
        check("one", "data file")
        check("data file", "--regexp", "three")
        check("--regexp=-one", "--", "--name")
        check("--file=patterns")
        check("--file", "patterns", "--regexp", "final")
        check("--file", "-", "data file", data=b"three\n")
        check()
        check("--")
        check("--regexp")
        check("--file", "missing")
        check("one", "missing")
        check("--color")
        check("--ignore-case=true", "one")
        check("--no-config=", "one")
        check("--unknown", "one")
        check("[")

        check("--no-config", "--color=never", "-a", "-e", "one", "--", "-")
        check("-a", "one", data=b"before\0one\n")
        check("-e", "-one")
        check("-e", "--")
        check("-e--")
        check("-e=")
        check("-e==")
        check("-etwo=2")
        check("-e", "one", "-etwo", "-e=final")
        check("-fpatterns")
        check("-if=patterns")
        check("-f", "patterns", "-e", "final")
        check("-inf-", "data file", data=b"ONE\n")
        check("-Fin", "one")
        check("-niFe=one")
        check("-iNe", "one", "-n")
        check("-is", "one")
        check("-si", "one")
        check("-Sw", "one")
        check("-ixv", "one")
        check("-Poe", "(?<=-)one")
        check("-Hnb0", "one")
        check("-HInN", "one")
        check("-l0", "one")
        check("-q", "one")
        check("-q", "absent")
        check("-c", "one")
        check("-oc", "one", data=b"one one\none\n")
        check("-im1", "one")
        check("-m=2", "one")
        check("-m", "0", "one")
        check("-m", "-1", "one")
        check("-m2n", "one")
        check("--max-count=1", "one")
        check("--max-count", "18446744073709551616", "one")
        check("-ior<$1>", "(one)")
        check("-r=", "one")
        check("-r", "--", "one")
        check("--replace=$2=$1", "(o)(ne)")
        check("--replace", "a=b", "one")
        check("-e")
        check("-im")
        check("-r")
        check("-f")
        check("-i=one")
        check("-i!", "one")
        print(f"{count} ogrep CLI parity checks passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT)
