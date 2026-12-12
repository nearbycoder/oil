"""Compare binary stdout, status and presence of diagnostics with GNU head."""

import os
from pathlib import Path
from random import Random
from select import select
import subprocess
import sys
import tempfile


COMMAND = [str(Path(part).resolve()) for part in sys.argv[1:]]
os.environ["LC_ALL"] = "C"
os.environ.pop("POSIXLY_CORRECT", None)


def compare(args, data=b"", cwd=None):
    expected, actual = (
        subprocess.run([*cmd, *args], input=data, capture_output=True, timeout=10, cwd=cwd)
        for cmd in (["head"], COMMAND)
    )
    assert actual.returncode == expected.returncode, (
        args, actual.returncode, actual.stderr, expected.returncode, expected.stderr)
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


def io_errors():
    with open("/dev/full", "wb") as full:
        for args in (["-n1"], ["-v", "-c0"], ["-c-1"], ["-n-1"]):
            for cmd in (["head"], COMMAND):
                proc = subprocess.run([*cmd, *args], input=b"a\nb\n", stdout=full,
                                      stderr=subprocess.PIPE, timeout=5)
                assert proc.returncode == 1 and proc.stderr, (cmd, args, proc)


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


def counts():
    data = b"abc\x00\n" * 3500
    for value in ("-0", "-K", "-2kB", "-1KiB", "-+2", "000004", "+13",
                  "  +2", "b", "2b", "K", "kiB", "1KB", "2kB", "1m", "0MiB",
                  "1Q", "0YB", "18446744073709551615", "18446744073709551616",
                  "18446744073709551616K", "18446744073709551616x", "123abc",
                  "++1", "+K", "  K", "1Ki", "1B", "1bB", "1 ", "0x3", "3.5k"):
        compare(["-c", value], data)
    compare(["-n" + "0" * 30000 + "2"], data)
    compare(["--lines=1kB"], data)
    compare(["--bytes=1MB"], bytes(range(256)) * 4200)
    compare(["-c1MiB"], bytes(range(256)) * 4200)
    for args in (["-0"], ["-1"], ["-2c"], ["-2zv"], ["-1b"], ["-3kl"],
                 ["-2kq"], ["-2m"], ["-2qv"], ["-2ck"], ["-2lc"], ["-2kc"],
                 ["-2", "-c1"], ["-3c", "-n2"], ["-q", "-2"], ["-2", "-1"],
                 ["-2n"], ["-2K"], ["-1kB"], ["-1v2"]):
        compare(args, data)


def varied_records():
    rng = Random(0x0EAD)
    for _ in range(36):
        data = rng.randbytes(rng.randrange(1, 220000))
        sep = rng.choice([b"\n", b"\0"])
        n = rng.choice([0, 1, 2, 63, 64, data.count(sep), rng.randrange(1000)])
        mode = rng.choice(["-n", "-n-"])
        compare((["-z"] if sep == b"\0" else []) + [mode + str(n)], data)


def files():
    with tempfile.TemporaryDirectory() as cwd:
        inputs = {"a": b"one\ntwo\nthree", "two words": b"2\0three\n\xff",
                  "empty": b"", "-n1": b"zero\0x", "it's": b"x", "a\nb": b"\x01",
                  "$b'": b"xyz", "x\t\n": b"end\n", "ø": b"hi", "#p": b"z"}
        for name, data in inputs.items():
            Path(cwd, name).write_bytes(data)
        for args in (["a"], ["-v", "a"], ["a", "-n1", "two words"],
                     ["a", "-c", "2", "empty", "a", "-q"], ["-v", "--", "-n1"],
                     ["-n1", "missing", "a", ".", "two words", "missing"],
                     ["-n0", ".", "empty", "a"], ["-n0", "missing"], [""],
                     ["-c2", "-", "a", "missing", "-", "two words", "-"],
                     ["-n1", "-", "-"], ["--zero", "empty", "-", "a"],
                     ["-n", "bad", "a"], ["a", "-c-"], ["--", *inputs]):
            compare(args, b"abcd\nef\ng\0h", cwd)
        os.environ["POSIXLY_CORRECT"] = "1"
        try:
            compare(["a", "-n1"], cwd=cwd)
        finally:
            del os.environ["POSIXLY_CORRECT"]
        args = ["-n1", "-", "empty", "-", "a", "-"]
        with Path(cwd, "a").open("rb") as source:
            expected = subprocess.check_output(["head", *args], stdin=source, cwd=cwd)
            source.seek(0)
            assert subprocess.check_output([*COMMAND, *args], stdin=source,
                                           cwd=cwd, timeout=5) == expected
        # Exercise full-size regular-file reads and final-block selection.
        Path(cwd, "large").write_bytes(b"\n" * 270000)
        for count in (1, 65535, 65536, 131071, 131072, 131073, 262144):
            compare(["-n", str(count), "large"], cwd=cwd)


def regular_stdin():
    # An independent reader sharing the descriptor must be able to
    # continue where head stopped, even with no further '-' operands.
    with tempfile.TemporaryFile(buffering=0) as source:
        for base in (0, 2**32 + 23):
            source.seek(base)
            source.write(b"skip\nfirst\0second\n" + b"x" * 131072 + b"\0last\nend")
            end = source.tell()
            for offset in (base + 5, base + 9, end, end + 3):
                for args in (["-n1"], ["-zn1"], ["-c-9"], ["-q", "-c-1", "-", "-"],
                             ["-n-1"], ["-zn-1"], ["-n-0"]):
                    source.seek(offset)
                    expected = subprocess.check_output(["head", *args], stdin=source, timeout=5)
                    source.seek(offset)
                    actual = subprocess.check_output([*COMMAND, *args], stdin=source, timeout=5)
                    assert actual == expected, (args, offset)
                    assert source.tell() == offset + len(actual), (args, offset, source.tell())


def negative_bytes():
    data = bytes(range(256)) * 2100 + b"end"
    for n in (0, 1, 3, 511, 4096, 8191, 131071, 131072, 131073,
              len(data) - 1, len(data), len(data) + 1, 2**64):
        compare(["-c", f"-{n}"], data)
    for args in (["-c-1"], ["--bytes=-23"], ["-c-9", "-n2"], ["-n1", "-c-5"],
                 ["-c--1"], ["-c-+"], ["-c-"]):
        compare(args, data[:100])
        compare(args)

    with tempfile.TemporaryDirectory() as cwd:
        path = Path(cwd, "binary")
        path.write_bytes(data)
        compare(["-c-17", "binary", "-", "binary"], data[:123], cwd)
        limit = 16 * 1024 * 1024
        path.write_bytes(bytes(range(256)) * (limit // 256 + 1024))
        compare(["-c", f"-{limit}", "binary"], cwd=cwd)
        compare(["-c", f"-{limit + 1}", "binary"], cwd=cwd)
        too_big = subprocess.run([*COMMAND, "-c", f"-{limit + 1}"],
                                 input=path.read_bytes(), capture_output=True, timeout=10)
        assert too_big.returncode == 1 and not too_big.stdout
        assert b"16 MiB" in too_big.stderr


def negative_records():
    for sep, flags in [(b"\n", []), (b"\0", ["-z"])]:
        for data in (b"", sep, sep * 2, b"tail", sep.join([b"", b"ab", b"", b"x"]),
                     b"\xff" * 131070 + sep * 3 + b"tail",
                     sep.join([b"a" * 180000, b"b" * 131072, b"c", b""])):
            for count in (0, 1, 2, 3, 5):
                compare([*flags, f"-n-{count}"], data)
        compare([*flags, "--lines=-10000"], (b"ab" + sep) * 22000 + b"partial")
        compare([*flags, "-n", "-65536"], sep * 140000)
    for args in (["-n-0", "-c2"], ["-n-2", "-n1"], ["-n", "-"], ["-n--1"]):
        compare(args, b"a\nb\nc")
    with tempfile.TemporaryDirectory() as cwd:
        path = Path(cwd, "large")
        # The suffix crosses the physical end of the ring. The bytes
        # eventually printed include a record that straddles that wrap.
        mib = 1024 * 1024
        path.write_bytes(b"a" * (2 * mib) + b"\n" + b"b" * mib + b"\n"
                         + b"c" * (14 * mib) + b"\nz")
        for flag in ("-n-2", "-n-1"):
            compare([flag, "large"], cwd=cwd)
            compare([flag], path.read_bytes())
        path.write_bytes(b"x" * (16 * mib))
        compare(["-n-1", "large"], cwd=cwd)
        with path.open("ab") as stream:
            stream.write(b"y")
        compare(["-n-1", "large"], cwd=cwd)
        Path(cwd, "small").write_bytes(b"yes\nno")
        proc = subprocess.run([*COMMAND, "-q", "-n-1", "-", "small"], cwd=cwd,
                              input=path.read_bytes(), capture_output=True, timeout=10)
        assert proc.returncode == 1 and proc.stdout == b"yes\n"
        assert b"16 MiB" in proc.stderr


if __name__ == "__main__":
    prefixes()
    options()
    counts()
    varied_records()
    files()
    regular_stdin()
    io_errors()
    negative_bytes()
    negative_records()
    print("ohead differential checks passed", *COMMAND)
