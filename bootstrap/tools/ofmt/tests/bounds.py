"""Exercise limits in the complete formatter, with stdout held until success."""
import errno
import json
import os
import subprocess
import sys


def verify(command):
    def run(status, args=(), **io):
        result = subprocess.run([*command, *args], stderr=subprocess.PIPE, timeout=25, **io)
        assert result.returncode == status, (result.returncode, result.stderr)
        return result

    limit = 2**21
    exact = b"//" + b"x" * (limit - 3) + b"\n"
    assert run(0, input=exact, stdout=subprocess.PIPE).stdout == exact
    checked = run(0, ["--check"], input=exact, stdout=subprocess.PIPE)
    assert checked.stdout == checked.stderr == b""
    tail = run(1, ["--json"], input=exact[:-1], stdout=subprocess.PIPE)
    report = json.loads(tail.stdout)
    assert report["byte"] == limit - 1 and report["column"] == limit
    assert report["changed"] and report["outputBytes"] == limit
    # The second byte of a CRLF also counts against the output budget.
    windows = exact[:-2] + b"\r\n"
    assert run(0, ["--crlf"], input=windows, stdout=subprocess.PIPE).stdout == windows
    overflow = run(2, ["--crlf"], input=exact, stdout=subprocess.PIPE)
    assert overflow.stdout == b"" and overflow.stderr == b"ofmt output exceeds byte limit 2097152\n"

    nested = b"(" * 2048 + b"0" + b")" * 2048 + b"\n"
    assert run(0, input=nested, stdout=subprocess.PIPE).stdout == nested
    for source, expected, code in [
        (exact + b"x", b"ofmt source exceeds byte limit 2097152\n", "input"),
        (exact[:-1] + b"x", b"ofmt output exceeds byte limit 2097152\n", "output"),
        (b"{" * 800 + b"}" * 800, b"ofmt output exceeds byte limit 2097152\n", "output"),
        (b"x " * 10 + b"\0", b"ofmt NUL at byte 20\n", "lex"),
        (b";" * (2**20 + 1), b"ofmt too many tokens at byte 1048576\n", "lex"),
    ]:
        result = run(2, input=source, stdout=subprocess.PIPE)
        assert result.stdout == b"" and result.stderr == expected
        diagnostic = run(2, ["--json"], input=source, stdout=subprocess.PIPE)
        obj = json.loads(diagnostic.stdout)
        assert not obj["ok"] and obj["code"] == code and diagnostic.stderr == b"", obj

    directory = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
    try:
        result = run(2, ["--json"], stdin=directory, stdout=subprocess.PIPE)
        assert json.loads(result.stdout)["errno"] == errno.EISDIR
    finally:
        os.close(directory)
    if os.path.exists("/dev/full"):
        with open("/dev/full", "wb") as full:
            result = run(2, input=b"fn f()->unit{}", stdout=full)
            assert result.stderr == f"ofmt I/O error {errno.ENOSPC}\n".encode()
    print("Verified exact-fit, output expansion, token, nesting and I/O failures")


if __name__ == "__main__":
    verify(sys.argv[1:])
