"""Run GNU wc and owc with the same input and compare unmodified output bytes."""

import os
from pathlib import Path
from subprocess import PIPE, run
from threading import Thread
import sys
from random import Random
from tempfile import TemporaryDirectory


os.environ["LC_ALL"] = "C"
os.environ.pop("POSIXLY_CORRECT", None)
command = [str(Path(x).resolve()) for x in sys.argv[1:]]
cases = 0


def check(args, data=b"", *, source=None, sink=None, offset=0, closed=False, fifo=False):
    global cases

    def invoke(program):
        if fifo:
            writer = Thread(target=feed, daemon=True)
            writer.start()
        result = call(program)
        if fifo:
            writer.join(timeout=5)
            assert not writer.is_alive()
        return result

    def call(program):
        if closed:
            return run([*program, *args], capture_output=True, timeout=10, preexec_fn=lambda: os.close(0))
        if source is None:
            return run([*program, *args], input=data, stdout=sink or PIPE, stderr=PIPE, timeout=10)
        with open(source, "rb") as stream:
            stream.seek(offset)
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


def files():
    for name, data in [("a", b"x\n"), ("b", b"y " * 3), ("empty", b""), ("-l", b"--"),
                       ("tab", b"\t\t\t"), ("two words", b"W\r\nZ"), ("raw-\udcff", b"\xff"),
                       ("multi", b"A" * 131071 + b" \tb" * 47131 + b"\nmore")]:
        Path(name).write_bytes(data)
    Path("alias").symlink_to("a")
    Path("broken").symlink_to("missing")
    Path("loop").symlink_to("loop")
    with open("sparse", "wb") as stream:
        stream.truncate(5 * 1024**3)
    for args in (["a"], ["multi"], ["a", "b"], ["a", "b", "a"], ["a", "empty", "tab"],
                 ["two words", "raw-\udcff"], ["empty", "alias", "multi"], ["-", "-"],
                 ["a", "-", "b", "-", "tab"], ["-", "alias"], ["a", "/dev/null"], ["."],
                 ["a", ".", "b"], ["missing"], ["missing", "broken"], ["loop", "a", "a/more"],
                 [""], ["a", "", "b"], ["--", "-l", "a"], ["-l", "a", "-w", "multi"]):
        for fields in ([], ["-l"], ["-Lclwm"], ["-c"]):
            check(fields + args, b"unread data\n\0a")
    for args in (["-c", "sparse"], ["-mc", "sparse", "a", "sparse"], ["-m", "sparse", "-"],
                 ["-c", "/proc/version"], ["-c", "/dev/stdin", "-"], ["--", "-l"],
                 ["-l", "a", "a", "a", "a", "a"], ["a", "-w", "-"], ["a", "-bad"]):
        check(args, b"stream")
    for args in ([], ["-"], ["-c", "-"], ["a", "-"], ["-", "a", "-"], ["a", "b"]):
        check(args, source="regular", offset=8)
        check(args, closed=True)
    os.environ["POSIXLY_CORRECT"] = "1"
    check(["a", "-l"])
    del os.environ["POSIXLY_CORRECT"]

    # Both programs must open and drain a named pipe rather than trust st_size.
    os.mkfifo("fifo")
    for fields in ("-c", "-lw"):
        check([fields, "a", "fifo", "b"], fifo=True)


def feed():
    with open("fifo", "wb") as stream:
        stream.write(b"text \n" * 100000)


def formatting():
    names = ["before\nafter", "\n", "'\n'", "\n\x07\b\t\x0b\f\r", "x\n\udcff\x7f\x01",
             "\n'\\\tq", "\n'\n", "a\tb", "a\rb", "many\n\n'quotes'\n\"\t\\", "raw\udc80\nx"]
    for name in names:
        Path(name).write_bytes(b"\t\xff ok\n")
        check([name])
    check(["-wmcL", *names])
    for mode in ("auto", "always", "only", "never"):
        for args in ([], ["-"], ["a"], ["a", "b", "empty"], ["-l", "multi"],
                     ["-lcwmL", "tab", "a", "-"], ["-L", "tab", "tab"],
                     ["missing"], ["missing", "broken"], ["a", ".", "empty"]):
            check(["--total=" + mode, *args], b"a\tplease\xff\n")
    for args in (["--total", "al", "a"], ["a", "--to=o", "b"], ["--t", "au"],
                 ["--total=only", "--total=n", "multi"], ["--d", "-l"],
                 ["--debug", "-lw"], ["--debug", "-cm"], ["--debug", "-L"],
                 ["--total"], ["--total="], ["--total=a"], ["--total=ALWAYS"],
                 ["--total", "bad", "a"], ["--totals=never"], ["--tots"]):
        check(args, b"one\ntwo\n")
    for flag, expected in [("--help", b"--max-line-length"), ("--version", b"owc")]:
        result = run([*command, flag], input=b"", capture_output=True, timeout=10, check=True)
        assert expected in result.stdout and not result.stderr, result


with TemporaryDirectory() as directory:
    os.chdir(directory)
    streams()
    words()
    widths()
    files()
    formatting()

print(f"owc: {cases} GNU wc cases passed on {command[-1]}")
