"""Exercise a compiled Oil executable through pipes, optionally under QEMU."""
import subprocess
import sys

COMMAND = sys.argv[1:]


def check(source, expected=b"", *, status=0, stderr=b"", args=()):
    run = subprocess.run([*COMMAND, *args], input=source, capture_output=True, timeout=15)
    observed = run.returncode, run.stdout, run.stderr
    if observed != (status, expected, stderr):
        raise AssertionError((source[:100], run.returncode, run.stdout[:300], run.stderr[:300]))


def streams():
    for source in [b"", b"// eof", bytes(range(1, 256)) * 31, b"/" * 2097152]:
        check(source, source)
    check(b"x" * 2097153, status=2, stderr=b"ofmt source exceeds byte limit 2097152\n")
    check(b"\n//\0\na", status=2, stderr=b"ofmt NUL at byte 3\n")


if __name__ == "__main__":
    streams()
