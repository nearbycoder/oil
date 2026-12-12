"""Exercise the descriptor metadata path on Darwin and Linux without procfs."""

from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory


def verify(command, directory):
    def check(args, expected, **kwargs):
        result = run([*command, *args], capture_output=True, cwd=directory, timeout=10, **kwargs)
        if (result.returncode, result.stdout, result.stderr) != (0, expected, b""):
            raise RuntimeError(f"expected {expected!r}, got {result!r}")

    size = (1 << 32) + 361
    with (directory / "sparse").open("w+b") as stream:
        stream.truncate(size)
        stream.seek(104)
        check(["-c"], f"{size - 104}\n".encode(), stdin=stream)
        if stream.tell() != size:
            raise RuntimeError("byte count did not consume stdin")
        stream.seek(size - 42)
        check(["-c", "-", "-"], b"        42 -\n         0 -\n        42 total\n", stdin=stream)
        stream.seek(size + 1)
        check(["-c"], b"0\n", stdin=stream)
        if stream.tell() != size + 1:
            raise RuntimeError("byte count rewound stdin beyond EOF")
    (directory / "empty").touch()
    check(["-c", "empty"], b"0 empty\n")
    check(["-c"], b"5\n", input=b"a\x00b\nc")
    (directory / "small").write_bytes(b"x" * 100 + b"\n")
    (directory / "list").write_bytes(b"small\x00small\x00")
    check(["-l", "--files0-from", "list"], b"  1 small\n  1 small\n  2 total\n")
    print("Verified owc descriptor offsets, sparse input, EOF, pipe and list padding")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        verify([str(Path(p).resolve()) for p in sys.argv[1:]], Path(tmp))
