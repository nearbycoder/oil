"""Build the Oil CLI against a tracing host and check the exact calls it makes."""

import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OIL = ROOT / "target/release/oil"
OUT = ROOT / "out"

# NUL-delimited calls preserve arbitrary argv bytes, including newlines.
TRACE = r"""
static o_num o_du_option(o_bytes name, o_bytes value) {
    o_write(O_BYTES("--"));
    o_write(name);
    o_write(O_BYTES("="));
    o_write(value);
    putchar(0);
    return !name.n || o_equal(name, O_BYTES("unknown")) ||
           (o_equal(name, O_BYTES("max-depth")) && o_equal(value, O_BYTES("bad")));
}

static o_num o_du_input(o_bytes path) {
    o_write(O_BYTES("input:"));
    o_write(path);
    putchar(0);
    return o_equal(path, O_BYTES("rejected"));
}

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
        for name in ("block-size", "max-depth", "threshold", "exclude", "exclude-from",
                     "files0-from", "time-style"):
            call = f"--{name}=-x=y".encode()
            check([f"--{name}=-x=y", "file"], call, b"input:file")
            check([f"--{name}", "-x=y", "file"], call, b"input:file")
            check([f"--{name}"], b"--=", status=1)
        check(["--exclude=", "--exclude", "--", "--all"], b"--exclude=", b"--exclude=--", b"--all=")
        for bad in ("--all=", "--total=yes", "--time=", "--=a"):
            check([bad, "ignored"], b"--=", status=1)
        check(["--unknown", "ignored"], b"--unknown=", status=1)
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
            b"input:file\0--human-readable=\0odu (Oil) 0.1.0\n"
        )
        checked += 2
        check(["--", "--help", "--version"], b"input:--help", b"input:--version")
        check(["--exclude", "--help"], b"--exclude=--help")
        check(["--help=value"], b"--=", status=1)
        check(["--version="], b"--=", status=1)
        check(["--unknown", "--help"], b"--unknown=", status=1)
        print(f"{checked} odu CLI checks passed")


if __name__ == "__main__":
    verify()
