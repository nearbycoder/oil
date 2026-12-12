"""Run GNU wc and owc with the same input and compare unmodified output bytes."""

import os
from pathlib import Path
from random import Random
from select import select
from subprocess import PIPE, Popen, run
import sys
from tempfile import TemporaryDirectory
from threading import Thread


os.environ["LC_ALL"] = "C"
os.environ.pop("POSIXLY_CORRECT", None)
command = [str(Path(x).resolve()) for x in sys.argv[1:]]
cases = 0


def check(args, data=b"", *, source=None, sink=None, offset=0, closed=False, fifo=None):
    global cases

    def invoke(program):
        if fifo is not None:
            writer = Thread(target=feed, args=(fifo,), daemon=True)
            writer.start()
        result = call(program)
        if fifo is not None:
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
    check(["-" + "lw" * 4096], b"one two\n")
    for bad in ("-x", "-lx", "--unknown", "--bytes=4"):
        check([bad], b"input")
    # Use regular files to force a complete last mask or read, without
    # relying on the chunk sizes delivered through a pipe.
    for boundary in (64, 131072):
        data = b"a" * (boundary - 2) + b"\t\nz"
        for size in (boundary - 1, boundary, boundary + 1):
            Path("edge").write_bytes(data[:size])
            check(["-lwmcL"], source="edge")


def io_errors():
    # Keep the writer open. The second read gets EAGAIN, not EOF. Include
    # the partial word and unfinished line, then continue to the next file.
    reader, writer = os.pipe()
    try:
        os.set_blocking(reader, False)
        os.write(writer, b"hello world\nun")
        result = run([*command, "-lwmcL", "--total=only", "-", "a"], stdin=reader,
                     capture_output=True, timeout=5)
        assert result.returncode == 1 and result.stdout == b"2 4 16 16 11\n" and result.stderr, result
    finally:
        os.close(reader)
        os.close(writer)

    with open("/dev/full", "wb") as full:
        for args in (["-c"], ["--total=only", "a", "b"], ["--help"], ["--version"]):
            check(args, b"payload", sink=full)
            result = run([*command, *args], input=b"payload", capture_output=True,
                         preexec_fn=lambda: os.close(1), timeout=5)
            assert (result.returncode, result.stdout, result.stderr) == (1, b"", b"owc: write error\n"), result
        # A failed debug diagnostic must affect status without losing rows.
        for args, expected in [(["--debug", "-l", "a", "b"], b"1 a\n0 b\n1 total\n"),
                               (["-c", "missing", "a"], b"2 a\n2 total\n"), (["-x"], b"")]:
            result = run([*command, *args], input=b"", stdout=PIPE, stderr=full, timeout=5)
            assert (result.returncode, result.stdout) == (1, expected), result
        result = run([*command, "--version"], input=b"", stdout=full, stderr=full, timeout=5)
        assert result.returncode == 1, result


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
    # The set of whitespace masks can change on every read. Keep a word
    # open across a boundary, then close it with the next separator class.
    blocks = b"".join((b"x" * 63 + bytes([sep]) + b"y" * (131072 - 64))
                      for sep in b" \t\v\r\f\n\xa0")
    Path("classes").write_bytes(blocks + b"\r\nlast\tword")
    check(["-lw"], source="classes")
    check(["-w"], blocks + b"\f\vx\t\ry\n")
    check([], (b"a\tb\tc\r\n" * 20000) + b"last\vrow\fend\xa0")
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
    # Test inode size and the inherited position independently. A second
    # "-" must start at EOF, even after an intervening named file.
    for offset in (0, 3, 199, 200, 215):
        for args in (["-c"], ["-m", "-"], ["-cm", "-", "a", "-"]):
            check(args, source="regular", offset=offset)
        with open("regular", "rb", buffering=0) as stream:
            stream.seek(offset)
            got = run([*command, "-c"], stdin=stream, capture_output=True, timeout=5, check=True)
            assert int(got.stdout) == max(0, 200 - offset)
            assert stream.tell() == max(200, offset)
    # GNU wc 9.12 can subtract the initial offset twice on a page-aligned
    # file. Check the exact remaining size and observed descriptor position.
    size = Path("sparse").stat().st_size
    check(["-c", "-", "-"], source="sparse")
    for offset in (25, 2**32 + 25, size - 7):
        with open("sparse", "rb", buffering=0) as stream:
            stream.seek(offset)
            got = run([*command, "-c", "-", "-"], stdin=stream,
                      capture_output=True, timeout=5, check=True)
            assert got.stdout.split() == [str(size - offset).encode(), b"-", b"0", b"-",
                                           str(size - offset).encode(), b"total"]
            assert stream.tell() == size
    with open("regular", "ab") as stream:
        got = run([*command, "-c"], stdin=stream, capture_output=True, timeout=5)
        assert got.returncode == 1 and got.stderr, got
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
        check([fields, "a", "fifo", "b"], fifo=b"text \n" * 100000)


def feed(payload):
    with open("fifo", "wb") as stream:
        stream.write(payload)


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


def lists():
    for data in (b"", b"\0", b"\0\0", b"a", b"regular\0", b"b\0a\0a", b"b\0\0a",
                 b"-\0a\0-\0", b"regular\0-\0", b"a\0.\0b\0", b"missing\0broken\0",
                 b"before\nafter\0two words\0raw-\xff\0-l", b"/dev/null\0a\0", b"tab\0multi",
                 b"x" * 4100 + b"\0a\0"):
        Path("names").write_bytes(data)
        check(["--files0-from=names"], b"text\n")
        check(["--files0-from", "-"], data)
        check(["--f=-"], source="names")
        check(["-lLwmc", "--total=only", "--files=names"], b"xyz")
        check(["-l", "--files0-from=-"], data)
    for args in (["--files0-from=missing"], ["--files0-from=."], ["--files0-from="],
                 ["--files0-from=-", "a"], ["a", "--files0-from=names"],
                 ["--files0-from=-", "--total=always"], ["--files0-from"], ["--foo=names"],
                 ["--files0-from=bad", "--files0-from=names"]):
        check(args)
    check(["--files0-from=fifo"], b"stream\n", fifo=b"regular\0-\0a\0")
    check(["--files0-from=-", "--total=always"], closed=True)
    # With stdin closed the list itself can acquire fd 0. Its six bytes
    # must not increase the field width for the eight bytes in a and b.
    Path("names").write_bytes(b"a\0-\0b\0")
    check(["--files0-from", "names"], closed=True)
    check(["--files0-from", "missing", "--files0-from=names"], b"data")
    check(["--files0-from=missing", "--files0-from", "names"], b"data")
    check(["--files0-from=list", "a", "--files0-from=-"])
    long_path = b"./" * 1000 + b"regular"
    data = (long_path + b"\0") * 70 + b"two words"
    Path("list").write_bytes(data)
    check(["-lw", "--files0-from=list"])
    check(["-lw", "--files0-from=-"], data)
    # A valid 4095-byte path must survive intact. A longer record is one
    # failed input, even across many reads or at EOF without a trailing NUL.
    limit = b"./" * 2047 + b"a"
    for data in (limit + b"\0" + limit + b"x\0b", b"a\0" + b"x" * 131073,
                 b"x" * (8 * 1024**2 + 1) + b"\0a\0b"):
        check(["-c", "--files0-from=-"], data)


def list_boundaries():
    # A pipe can deliver a complete record before EOF and split the next one.
    for prefix, suffix, expected in [(b"reg", b"ular", b"200 regular\n202 total\n"),
                                     (b"./" * 2047, b"a\0", b"2 " + b"./" * 2047 + b"a\n4 total\n")]:
        with Popen([*command, "--files0-from=-", "-c"], stdin=PIPE, stdout=PIPE, stderr=PIPE) as p:
            p.stdin.write(b"a\0" + prefix)
            p.stdin.flush()
            if not select([p.stdout], [], [], 5)[0]:
                p.kill()
                raise AssertionError("first filename was buffered until EOF")
            first = p.stdout.readline()
            out, err = p.communicate(suffix, timeout=5)
            assert (p.returncode, first, out, err) == (0, b"2 a\n", expected, b"")

    # 2048 valid maximum-length names exactly fill both the list buffer
    # and the string arena, including their NUL terminators.
    record = b"./" * 2047 + b"a\0"
    names = record * 2048
    Path("capacity").write_bytes(names)
    check(["-c", "--total", "only", "--files0-from", "capacity"])
    check(["-c", "--total", "only", "--files0-from", "-"], source="capacity")
    # A pipe bypasses the list buffer limit. Detect exhaustion of the
    # string arena before attempting to copy the next unterminated name.
    p = run([*command, "-c", "--total", "only", "--files0-from", "-"],
            input=names + b"b", capture_output=True, timeout=10)
    assert (p.returncode, p.stdout, p.stderr) == (1, b"", b"owc: file name storage exhausted\n"), p
    # One byte beyond the list limit must fail before producing any rows.
    with open("capacity", "ab") as stream:
        stream.write(b"b")
    p = run([*command, "--files0-from=capacity"], input=b"", capture_output=True, timeout=10)
    assert p.returncode == 1 and not p.stdout and b"8 MiB" in p.stderr, p


with TemporaryDirectory() as directory:
    os.chdir(directory)
    streams()
    words()
    widths()
    files()
    io_errors()
    formatting()
    lists()
    list_boundaries()

print(f"owc: {cases} GNU wc cases passed on {command[-1]}")
