"""Run GNU wc and owc with the same input and compare unmodified output bytes."""

import os
from pathlib import Path
from subprocess import PIPE, run
import sys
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


with TemporaryDirectory() as directory:
    os.chdir(directory)
    streams()

print(f"owc: {cases} GNU wc cases passed on {command[-1]}")
