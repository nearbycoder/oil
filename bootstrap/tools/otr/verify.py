"""Check bytes and status against GNU tr, with pipes for both streams."""
import os
import subprocess
import sys

os.environ["LC_ALL"] = "C"
command = sys.argv[1:]
sample = bytes(range(256))
checks = 0


def check(*args, data=sample):
    global checks
    expected = subprocess.run(["tr", *args], input=data, capture_output=True, timeout=10)
    actual = subprocess.run([*command, *args], input=data, capture_output=True, timeout=10)
    if (actual.returncode, actual.stdout) != (expected.returncode, expected.stdout):
        raise AssertionError((args, expected.returncode, expected.stdout[:300],
                              expected.stderr, actual.returncode, actual.stdout[:300], actual.stderr))
    if expected.returncode and not actual.stderr:
        raise AssertionError(("missing diagnostic", args))
    checks += 1


check("abc", "ABC", data=b"")
check("abc", "zyx", data=sample * 1153 + b"abc")
check("abc", "x")
check("abca", "1234")
check("abca", "123456")
check("-t", "abca", "12")
check("--truncate-set1", "a", "")
check("a", "-")
check("--", "-x", "ab")
check(b"\xff\x81", b"\x82\xf0")
check("", "")
check("", "x")
check("x", "")
check()
check("a")
check("a", "b", "c")
check("-q", "a", "b")

help_result = subprocess.run([*command, "--help"], capture_output=True, check=True, timeout=10)
assert b"Usage: otr" in help_result.stdout
with open("/dev/full", "wb") as full:
    failure = subprocess.run([*command, "a", "b"], input=b"a", stdout=full,
                             stderr=subprocess.PIPE, timeout=10)
    assert failure.returncode == 1 and failure.stderr
print(f"otr: {checks} GNU tr comparisons, help and write failure passed")
