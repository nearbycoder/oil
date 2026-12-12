"""Compare binary stdout, status and presence of diagnostics with GNU head."""

import os
from pathlib import Path
from select import select
import subprocess
import sys


COMMAND = [str(Path(part).resolve()) for part in sys.argv[1:]]
os.environ["LC_ALL"] = "C"
os.environ.pop("POSIXLY_CORRECT", None)


def compare(args, data=b""):
    expected, actual = (
        subprocess.run([*cmd, *args], input=data, capture_output=True, timeout=10)
        for cmd in (["head"], COMMAND)
    )
    assert actual.returncode == expected.returncode, (args, actual, expected)
    assert bool(actual.stderr) == bool(expected.stderr), (args, actual.stderr, expected.stderr)
    if actual.stdout != expected.stdout:
        sizes = len(actual.stdout), len(expected.stdout)
        offset = next((i for i, (a, b) in enumerate(zip(actual.stdout, expected.stdout))
                       if a != b), min(sizes))
        raise AssertionError((args, sizes, offset, actual.stdout[offset:offset + 50],
                              expected.stdout[offset:offset + 50]))


def short_reads(args, chunks):
    # Require progress between writes, then leave the writer open. A reader
    # that fills a block or waits for EOF after the limit would hang here.
    proc = subprocess.Popen([*COMMAND, *args], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, bufsize=0)
    with proc:
        try:
            for chunk in chunks:
                proc.stdin.write(chunk)
                assert select([proc.stdout], [], [], 5)[0], args
                assert proc.stdout.read(len(chunk)) == chunk, args
            assert proc.wait(timeout=5) == 0
            assert proc.stdout.read() == b""
        finally:
            if proc.poll() is None:
                proc.kill()


def prefixes():
    lines = b"data\x00" + b"\xff\r\n" + b"\n" * 15 + b"last"
    for args in ([], ["-n", "0"], ["-n1"], ["-n", "+2"], ["-n16"],
                 ["-n99"], ["-c3"], ["-c", "0"], ["-c999"], ["-n1", "-c2"]):
        compare(args, lines)
        compare(args)
    compare(["-n", "10000"], b"abc\0" * 3 + b"a populated row\n" * 20000)
    compare(["-c", "1048576"], bytes(range(256)) * 5000)
    compare(["-n2"], b"x" * 300000 + b"\n" * 3)
    for n in (1, 2, 63, 64, 65, 8191, 8192, 8193, 131072):
        compare(["-n", str(n)], b"\n" * 140000)
    for args in (["-n"], ["-c"], ["-n", ""], ["-n+"], ["-cx"], ["-n1.5"], ["-x"]):
        compare(args, lines)
    short_reads(["-n2"], [b"abc", b"\n1\0", b"\xff\n"])
    short_reads(["-c6"], [b"a", b"bcd", b"ef"])
    short_reads(["-n0"], [])


def options():
    data = b"one\n\0\0\xffa\nb\0last" * 12
    for args in (["-z"], ["-zn2"], ["-vzn", "3"], ["-z", "--bytes=4"],
                 ["--zero-terminated", "--lines", "20"], ["-n2", "--b=1"],
                 ["--zero", "--l=2"], ["-vqv", "-c0"], ["-v", "--quiet"],
                 ["--verbose", "--silent"], ["--verb", "--", "-"],
                 ["--ver"], ["--verbose=true"], ["--lines="], ["--bytes"],
                 ["--unknown"], ["--=42"], ["-zc-"], ["-nz1"], ["-qz!"]):
        compare(args, data)
    compare(["-zn2"], b"a" * 131071 + b"\0\0more")
    short_reads(["-zn2"], [b"\n", b"\0xyz", b"\0"])
    for option, fragment in [("--help", b"--lines"), ("--version", b"ohead")]:
        assert fragment in subprocess.check_output([*COMMAND, option], timeout=5)


if __name__ == "__main__":
    prefixes()
    options()
    print("ohead differential checks passed", *COMMAND)
