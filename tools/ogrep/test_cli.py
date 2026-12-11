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
        print(f"{count} ogrep CLI parity checks passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT)
