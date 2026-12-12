"""Check the freestanding command against GNU paste in the C locale."""

import os
import subprocess
import sys

command = sys.argv[1:]
os.environ["LC_ALL"] = "C"
checks = 0


def compare(args, data=b""):
    global checks
    reference = subprocess.run(["paste", *args], input=data, capture_output=True, timeout=10)
    actual = subprocess.run([*command, *args], input=data, capture_output=True, timeout=10)
    assert (actual.returncode, actual.stdout, bool(actual.stderr)) == (
        reference.returncode, reference.stdout, bool(reference.stderr)
    ), (args, data[:80], reference.returncode, reference.stdout[:80],
        actual.returncode, actual.stdout[:80], actual.stderr)
    checks += 1


for args in ([], ["-"], ["-", "-"], ["--", "-", "-", "-"]):
    for data in (b"", b"\n", b"hello", b"a\n\nb\nc\n", b"\xff\r\n\0\t\nlast"):
        compare(args, data)
for length in (65535, 65536, 65537, 220000):
    compare(["-", "-"], b"x" * length + b"\n\nend")
compare(["-X"])
print(f"opaste passed {checks} GNU comparisons for {command[-1]}")
