"""Run with the same output directory, target and optional runner as check.py."""
from pathlib import Path
import subprocess
import sys


def diagnostic(offset):
    return f"J408 incompatible value for filter at byte {offset}\n".encode()


def verify(binary, runner):
    def check(data, query, status, stdout, stderr, *flags, merged=None):
        command = [*runner, binary, *(flags or ("-ce",)), query]
        run = subprocess.run(command, input=data, capture_output=True, timeout=10)
        assert (run.returncode, run.stdout, run.stderr) == (status, stdout, stderr), (data, run)
        if merged is not None:
            run = subprocess.run(command, input=data, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=10)
            assert (run.returncode, run.stdout) == (status, merged), (data, run)

    path = ".a.b?"
    first = diagnostic(1)
    check(b'[]\n{}\n', path, 1, b"null\n", first)
    check(b'{}\n[]\n', path, 5, b"null\n", first)
    check(b'[]\n{}\n', path, 0, b"null\n", first, "-c")
    check(b'{}\n[]\n', path, 5, b"null\n", first, "-c")
    check(b'[]\n{"a":1}\n', path, 4, b"", first)
    check(b'{} [] {"a":1}', path, 1, b"null\n", first)
    check(b'[]\n{"a":0}\n{}\n', ".a.b", 1, b"null\n", first + diagnostic(3))
    check(b'1\n{}\n', " " * 4094 + ".x", 1, b"null\n", diagnostic(4095))
    check(b'[]\n{bad\n{}\n', path, 5, b"", first + b"J100 expected string at byte 4\n")

    # A row matching the previous projection must clear the error even if
    # replay could bypass the ordinary query. Check the flush order too.
    rows = b'{"a":{"b":1}}\n{"a":{"b":2}}\n[]\n{"a":{"b":3}}\n'
    for flags in (("-ce",), ("-ce", "--unbuffered")):
        check(rows, path, 0, b"1\n2\n3\n", first, *flags, merged=b"1\n2\n" + first + b"3\n")

    # Stop all iterators for the failed input. Its partial results remain
    # visible but do not set -e if the next input produces no results.
    partial = b'[{"x":1},2,{"x":3}]\n'
    check(partial, ".[].x", 5, b"1\n", diagnostic(4))
    check(partial + b'[]\n', ".[].x", 4, b"1\n", diagnostic(4))
    check(b'[null]\n' + partial + b'[]\n', ".[].x", 1, b"null\n1\n", diagnostic(4))
    check(partial + b'[{"x":4}]\n', ".[].x", 0, b"1\n4\n", diagnostic(4),
          merged=b"1\n" + diagnostic(4) + b"4\n")
    check(partial, ".[].x?", 0, b"1\n3\n", b"")

    check(b'null\n1\n{}\n', ".[1].x", 1, b"null\nnull\n", diagnostic(5), "--stream", "-ce",
          merged=b"null\n" + diagnostic(5) + b"null\n")
    check(b'\x1e[]\n\x1e{}\n', path, 1, b"\x1enull\n", first, "--seq", "-ce")
    print(f"{binary.name}: selector recovery, output order and final status passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() / f"ojq-{sys.argv[2]}", sys.argv[3:])
