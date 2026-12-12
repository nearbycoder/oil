"""Compare the standalone executable with GNU cut on byte streams."""
import os
import subprocess
import sys

COMMAND = sys.argv[1:]
ENV = {**os.environ, "LC_ALL": "C"}
checks = 0


def compare(args, data=b"1234567890\n"):
    global checks
    ref, got = (subprocess.run(cmd + args, input=data, capture_output=True,
                               env=ENV, timeout=10)
                for cmd in (["cut"], COMMAND))
    if (got.returncode, got.stdout) != (ref.returncode, ref.stdout):
        raise AssertionError((args, data[:80], ref.returncode, ref.stdout[:80],
                              got.returncode, got.stdout[:80], got.stderr[:160]))
    if bool(got.stderr) != bool(ref.stderr):
        raise AssertionError((args, got.stderr[:160], ref.stderr[:160]))
    checks += 1


def byte_cases():
    data = b"\n\na\nab\nabc\nabcd\n\n12345\r\n" + bytes(range(256)) * 4
    for arg in ["1", "2-3", "10-", "-4", "0002-003", "18446744073709551614"]:
        compare(["-b", arg], data)
    for size in [0, 1, 63, 64, 65, 65535, 131072, 131073, 500000]:
        compare(["-b1-8"], b"p" * size)
    compare(["-b4095-"], b"a" * 300000 + b"\nabc\n" + b"b" * 70000)
    for args in [[], ["-b"], ["-b1", "-b2"]]:
        compare(args)
    for value in ["", "-", "0", "0-5", "3-2", "1--", "x", "18446744073709551615",
                  "18446744073709551616", "999999999999999999999999"]:
        compare(["-b", value])


def size_limit():
    record = b"x" * (16 * 1024 * 1024)
    compare(["-b16777216"], record + b"\ny\n")
    failure = subprocess.run(COMMAND + ["-b1"], input=record + b"x\n",
                             capture_output=True, env=ENV, timeout=10)
    assert failure.returncode == 1 and not failure.stdout
    assert b"16 MiB" in failure.stderr


byte_cases()
size_limit()
print(f"ocut: {checks} GNU cut comparisons passed ({COMMAND[-1]})")
