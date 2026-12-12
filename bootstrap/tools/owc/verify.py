"""Run GNU wc and owc with the same input and compare unmodified output bytes."""

import os
from pathlib import Path
from subprocess import PIPE, run
import sys
from random import Random
from tempfile import TemporaryDirectory


os.environ["LC_ALL"] = "C"
os.environ.pop("POSIXLY_CORRECT", None)
command = [str(Path(x).resolve()) for x in sys.argv[1:]]
cases = 0


def check(args, data=b"", *, source=None, sink=None):
    global cases

    def invoke(program):
        if source is None:
            return run([*program, *args], input=data, stdout=sink or PIPE, stderr=PIPE, timeout=10)
        with open(source, "rb") as stream:
            return run([*program, *args], stdin=stream, stdout=PIPE, stderr=PIPE, timeout=10)

    ref = invoke(["wc"])
    got = invoke(command)
    if (got.returncode, got.stdout, bool(got.stderr)) != (ref.returncode, ref.stdout, bool(ref.stderr)):
        raise AssertionError((args, len(data), source, ref, got))
    cases += 1


def streams():
    for data in (b"", b"tail", b"\n\n\r\n", bytes(range(256)), b"a\n" * 131073):
        for args in (["-c"], ["--chars"], ["-l"], ["-lcm"], ["--lines", "--bytes"],
                     ["-ll", "-"], ["-cm", "--", "-"]):
            check(args, data)
    Path("regular").write_bytes(b"abc\n" * 50)
    for args in (["-l"], ["-lc"], ["-cm", "-"]):
        check(args, source="regular")
    for bad in ("-x", "-lx", "--unknown", "--bytes=4"):
        check([bad], b"input")
    with open("/dev/full", "wb") as sink:
        check(["-c"], b"payload", sink=sink)


def words():
    rng = Random(221)
    for data in (b"", b"a bc", b"\t\v\f \n\r", bytes(range(256)) * 257,
                 (b"word \0\xff \xff" * 21000) + b"end", b"x" * 300001,
                 rng.randbytes(300000), (b" ab cd" * 30000) + b"\n"):
        for args in ([], ["-w"], ["--words", "--bytes"], ["-lw"], ["-cmlww"]):
            check(args, data)
    for n in (1, 62, 63, 64, 65, 126, 127, 128, 4095, 65535, 131071, 131072, 131073):
        check(["-lw"], b" " * n + b"a b" + b"x" * n + b"\tq\n")
    for sep in b" \n\t\r\v\f":
        check(["--w"], (bytes([sep]) + b"z" * 63) * 401)
    for data in [b"a\xa0b", (b"w\xa0" * 200) + b"word"]:
        check(["-w"], data)
        os.environ["POSIXLY_CORRECT"] = "1"
        check(["-w"], data)
        del os.environ["POSIXLY_CORRECT"]
    check(["--li", "--w", "--c"], b"one\ntwo three")


def widths():
    for data in (b"", b"\t", b"\t\t \t", b"\x00\xff\v\x7f\x80", b"abc\rdefgh",
                 b"ab\vcd\fefg", b"ab\0c\bd\tz\r\nq", b"a\nbbbb", bytes(range(256)),
                 b"x" * 131071 + b"\t\n" + b"y" * 131080, Random(1537).randbytes(70000)):
        for args in (["-L"], ["--max-line-length", "-wc"], ["-mLclw"]):
            check(args, data)
    for n in range(18):
        check(["--ma"], b"a" * n + b"\tb")


with TemporaryDirectory() as directory:
    os.chdir(directory)
    streams()
    words()
    widths()

print(f"owc: {cases} GNU wc cases passed on {command[-1]}")
