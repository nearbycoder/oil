"""Trace the standalone Oil parser and compare the integrated CLI with GNU du."""

import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OIL = ROOT / "target/release/oil"
OUT = ROOT / "out"
VALUES = ("block-size", "max-depth", "threshold", "exclude", "exclude-from",
          "files0-from", "time-style")
FLAGS = ("null", "all", "apparent-size", "bytes", "total", "dereference-args",
         "human-readable", "inodes", "dereference", "count-links", "no-dereference",
         "separate-dirs", "si", "summarize", "time", "one-file-system")

# NUL-delimited calls preserve arbitrary argv bytes, including newlines.
TRACE = r"""
static o_num o_du_option(o_bytes name, o_bytes value) {
    o_write(O_BYTES("--"));
    o_write(name);
    o_write(O_BYTES("="));
    o_write(value);
    putchar(0);
    return o_equal(name, O_BYTES("max-depth")) && o_equal(value, O_BYTES("bad"));
}

static o_num o_du_input(o_bytes path) {
    o_write(O_BYTES("input:"));
    o_write(path);
    putchar(0);
    return o_equal(path, O_BYTES("rejected"));
}

static o_bool o_du_posix(void) { return getenv("POSIXLY_CORRECT") != NULL; }

static o_num o_du_finish(void) {
    o_write(O_BYTES("finish\0"));
    return getenv("FAIL_FINISH") != NULL;
}
"""


def build(header, binary):
    subprocess.run(
        [OIL, "build", HERE / "main.oil", "--host", header, "--lib", "m", "-o", binary],
        check=True,
    )


def compare(binary, work):
    """Exercise combinations whose results depend on the final host settings."""
    work.mkdir()
    (work / "tree/sub").mkdir(parents=True)
    (work / "tree/sub/data").write_bytes(b"x" * 1025)
    (work / "tree/link").symlink_to("sub/data")
    (work / "tree/a=b").write_bytes(b"abc")
    (work / "-h").write_bytes(b"operand")
    (work / "-").write_bytes(b"dash")
    for i, path in enumerate(("tree", "tree/sub", "tree/sub/data", "tree/a=b", "tree/link")):
        os.utime(work / path, ns=(1_600_000_000_000_000_000 - i,
                                  1_700_000_000_012_345_000 + i), follow_symlinks=False)
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "TZ": "UTC"}
    checked = 0

    def check(*args, data=b"", **variables):
        nonlocal checked

        def run(program):
            return subprocess.run([program, *args], cwd=work, env=env | variables, input=data,
                                  capture_output=True, timeout=5)

        expected = run("du")
        actual = run(binary)
        if (actual.returncode, actual.stdout) != (expected.returncode, expected.stdout):
            raise AssertionError((args, variables, expected, actual))
        if actual.returncode:
            assert actual.stderr, args
        checked += 1

    check()
    check("-", "-bc", "--", "-h")
    check("tree", "-ac0d1", "--apparent", "-B", "1KiB")
    check("tree", "-clh", "tree/link", "-HD")
    check("--dereference", "-P", "-xS", "tree")
    check("-ab", "-t-1K", "tree")
    check("-ac", "--th", "1K", "-B512", "tree")
    check("--inodes", "-ad", "0", "tree")
    check("-shkm", "--si", "-b", "-k", "tree/sub/data")
    check("--su", "tree", "--bl=1K", "--to")
    check("missing", "-c", "tree")
    for args in (("-as",), ("-sd1",), ("-d",), ("-B0",), ("-az",), ("--ti",),
                 ("--all=",), ("--max-depth=bad",), ("--unknown",), ("-t", "-0")):
        check(*args)
    check("--exclude=a=b", "tree", "-ab")
    check("-aX-", "tree", data=b"a=b\n")
    check("--files0-from=-", "-bc0", data=b"tree/sub/data\0-h\0")
    check("--files0-from", "-", "tree")
    check("--time", "--time-style=+%Y=%m", "tree/sub/data")
    check("--time=status", "--time-style", "iso", "tree")
    check("--time=", "tree")
    check("--time=mtime", "tree")
    check("--time=ac", "--time-s", "+s=%12s.%N", "tree/sub/data")
    check("--time=st", "tree", "--time", "-a0bcL", TIME_STYLE="+%FT%T.%3N%:z")
    check("-abSc", "--time-style=+%s=%N\n%_3q", "--time", "tree", TIME_STYLE="invalid")
    check("--time", "--time-style=invalid", "-clD", "tree/link", "--time-style=full-iso",
          "tree/sub", TZ="NPT-5:45")
    check("-Abckt1K", "tree/sub/data", "tree/a=b", DU_BLOCK_SIZE="si")
    check("-Act-1KB", "-B", "3", "tree", BLOCK_SIZE="1", POSIXLY_CORRECT="1")
    check("-Ac", "--threshold=-1KiB", "tree", DU_BLOCK_SIZE="512B", BLOCK_SIZE="1")
    check("-A", "tree/sub/data", "-h", POSIXLY_CORRECT="")
    check("-b", "-", "-h", POSIXLY_CORRECT="1")
    check("-A", "-t", "1K", "tree", "-B1", "tree/sub/data", POSIXLY_CORRECT="0")
    check("--time", "tree", "--time-style=iso", POSIXLY_CORRECT="", TIME_STYLE="+%s")
    print(f"{checked} odu CLI comparisons with GNU du passed")


def verify():
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        header = Path(tmp) / "trace.h"
        header.write_text(TRACE)
        binary = Path(tmp) / "odu"
        build(header, binary)
        checked = 0

        def run(args, fail_finish=False):
            return subprocess.run(
                [binary, *args], env={"FAIL_FINISH": "1"} if fail_finish else {},
                input=b"", capture_output=True, timeout=5,
            )

        def check(args, *calls, status=0, fail_finish=False):
            nonlocal checked
            result = run(args, fail_finish)
            expected = b"".join(call + b"\0" for call in (*calls, b"finish"))
            if (result.returncode, result.stdout) != (status, expected):
                raise AssertionError((args, result, status, expected))
            checked += 1

        check([])
        check(["--"])
        check(["one", "--all", "two", "--total"], b"input:one", b"--all=", b"input:two", b"--total=")
        check(["-", "--", "--", "-a", ""], b"input:-", b"input:--", b"input:-a", b"input:")
        check([b"\xff\nx"], b"input:\xff\nx")
        check(["--time", "access", "--time=status"], b"--time=", b"input:access", b"--time=status")
        for name in VALUES:
            call = f"--{name}=-x=y".encode()
            check([f"--{name}=-x=y", "file"], call, b"input:file")
            check([f"--{name}", "-x=y", "file"], call, b"input:file")
            check([f"--{name}"], b"--=", status=1)
        check(["--exclude=", "--exclude", "--", "--all"], b"--exclude=", b"--exclude=--", b"--all=")
        for bad in ("--all=", "--total=yes", "--time=", "--=a"):
            check([bad, "ignored"], b"--=", status=1)
        check(["--unknown", "ignored"], b"--=", status=1)
        check(["--max-depth=bad", "--all"], b"--max-depth=bad", status=1)
        check(["rejected", "--all"], b"input:rejected", status=1)
        check([], status=1, fail_finish=True)

        check(["-0aAbc"], b"--null=", b"--all=", b"--apparent-size=", b"--bytes=", b"--total=")
        check(["-DHLlPSsx"], b"--dereference-args=", b"--dereference-args=", b"--dereference=",
              b"--count-links=", b"--no-dereference=", b"--separate-dirs=", b"--summarize=",
              b"--one-file-system=")
        check(["-hkmhB2MiB", "-b"], b"--human-readable=", b"--block-size=1K",
              b"--block-size=1M", b"--human-readable=", b"--block-size=2MiB", b"--bytes=")
        for flag, name, value in (("B", "block-size", "512"), ("d", "max-depth", "0"),
                                  ("t", "threshold", "-1K"), ("X", "exclude-from", "a=b")):
            call = f"--{name}={value}".encode()
            check(["-ac" + flag + value, "-0"], b"--all=", b"--total=", call, b"--null=")
            check(["-ac" + flag, value, "path"], b"--all=", b"--total=", call, b"input:path")
            check(["-" + flag], b"--=", status=1)
        check(["-X", "--", "-aX-"], b"--exclude-from=--", b"--all=", b"--exclude-from=-")
        check(["-d=1"], b"--max-depth==1")
        check(["-azb", "ignored"], b"--all=", b"--=", status=1)
        check(["-d", "bad", "--all"], b"--max-depth=bad", status=1)

        # Neither informational exit may trigger the implicit traversal of ".".
        help_text = run(["--help", "ignored", "--version"], fail_finish=True)
        assert help_text.returncode == 0 and help_text.stdout.startswith(b"Usage: odu ")
        assert b"\0" not in help_text.stdout
        for name in (b"--files0-from", b"--time-style", b"--block-size", b"--version"):
            assert name in help_text.stdout
        version = run(["file", "-h", "--version", "--unknown"], fail_finish=True)
        assert version.returncode == 0 and version.stdout == (
            b"input:file\0--human-readable=\0odu (Oil) 0.3.0\n"
        )
        checked += 2
        check(["--", "--help", "--version"], b"input:--help", b"input:--version")
        check(["--exclude", "--help"], b"--exclude=--help")
        check(["--help=value"], b"--=", status=1)
        check(["--version="], b"--=", status=1)
        check(["--unknown", "--help"], b"--=", status=1)

        # Check every prefix, including exact names that prefix other options.
        names = FLAGS + VALUES + ("help", "version")
        for key in sorted({s[:i] for s in names for i in range(1, len(s) + 1)}):
            matches = [key] if key in names else [s for s in names if s.startswith(key)]
            arg = "--" + key
            if len(matches) != 1:
                check([arg, "ignored"], b"--=", status=1)
            elif matches[0] in VALUES:
                expected = f"--{matches[0]}=a=b".encode()
                check([arg + "=a=b"], expected)
                check([arg, "a=b"], expected)
            elif matches[0] in FLAGS:
                check([arg], f"--{matches[0]}=".encode())
            else:
                output = run([arg])
                assert output.returncode == 0
                assert output.stdout == run(["--" + matches[0]]).stdout
                checked += 1
        print(f"{checked} odu CLI checks passed")
        host = HERE / "usage.h"
        if host.exists():
            build(host, binary)
            compare(binary, Path(tmp) / "work")


if __name__ == "__main__":
    verify()
