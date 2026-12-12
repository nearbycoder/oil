"""Check the freestanding command against GNU paste in the C locale."""

import os
import random
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

command = sys.argv[1:]
os.environ["LC_ALL"] = "C"
os.environ.pop("POSIXLY_CORRECT", None)
checks = 0


def compare(args, data=b"", cwd=None):
    global checks
    opts = dict(input=data, capture_output=True, timeout=10, cwd=cwd)
    reference = subprocess.run(["paste", *args], **opts)
    actual = subprocess.run([*command, *args], **opts)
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
for data in (b"", b"\n", b"one", b"a\nb\n\n", b"\n\n\n", b"\0\r\n\xff\nlast",
             b"long\n" * 40_000):
    compare(["-s"], data)
    compare(["--serial", "-", "-"], data)
compare(["-X"])
for args in (["-s", "-d,"], ["-sd", ":."], ["-sssd|"], ["--serial", "--delimiters", ""],
             ["-d", "abc", "-s", "--delimiters=--"], ["-s", "--delimiters="],
             ["-s", "-d", "-d"], ["-s", "-d", "é"], ["-d"], ["--delimiters"]):
    compare(args, b"a\n\nb\nc\nd\ne\nf\n")
for delim in ("", ",", "ab", "!?|", "\n", "123456"):
    compare(["-", "-", "--delimiters=" + delim, "-", "-"], b"a\nb\nc\nd\ne\nf\ng")
for delim in (r"\0", r"\0,\0:", r"\b\f\n\r\t\v", r"\\", r"\\0", r"\a\e\1\x41",
              r"\t\0\\", "\\", "bad\\", "\\\\\\"):
    compare(["-sd" + delim], b"one\n\nthree\n" * 6)
    compare(["--delimiters", delim, "-", "-", "-", "-"], b"\n\0\nlast")
compare(["-d\\", "-sd,"], b"x\ny\n")
compare(["-sd", r"\0," * 2730 + "xy"], b"v\n" * 5_466)
too_long = subprocess.run([*command, "-sd", "," * 8193], input=b"a\nb", capture_output=True,
                          timeout=10)
assert too_long.returncode == 1 and not too_long.stdout and b"8192" in too_long.stderr

for args in (["-z"], ["-z", "-", "-"], ["--zero-terminated", "-s", "-", "-"],
             ["-zsd", r"\0,\n"], ["-zd", r"\n\0", "-", "-", "-"]):
    for data in (b"", b"\0", b"\0\0", b"a\nb\0c\0\0last\n", bytes(range(256)) * 4):
        compare(args, data)
compare(["-z", "-", "-"], b"\n" * 65535 + b"\0\0" + b"x" * 4_200_000 + b"\0end")
compare(["-z", *(["-"] * 4096)], b"one\0two\0")
# Grouping a single stream must retain the column across reads, reset the
# separator cycle at the row boundary, and pad every partial final row.
for separator, flags in [(b"\n", []), (b"\0", ["-z"])]:
    for width in [2, 3, 5, 8]:
        records = [b"x" * 65535, b"", b"abc", b"y" * 65537, b"end"] * 4
        for extra in range(width):
            data = separator.join(records[:2 * width + extra]) + separator
            args = [*flags, "-d", r"\0:,\n", *(["-"] * width)]
            compare(args, data)
            compare(args, data + b"tail")
too_many = subprocess.run([*command, "-z", *(["-"] * 4097)], input=b"x\0",
                          capture_output=True, timeout=10)
assert too_many.returncode == 1 and not too_many.stdout and b"4096" in too_many.stderr

# Both a failed refill and a failed final flush must affect the exit status.
bad_input = os.open(".", os.O_RDONLY)
try:
    failure = subprocess.run([*command, "-z"], stdin=bad_input, capture_output=True, timeout=10)
    assert failure.returncode == 1 and not failure.stdout and b"read error" in failure.stderr
finally:
    os.close(bad_input)
if Path("/dev/full").exists():
    with open("/dev/full", "wb") as full:
        failure = subprocess.run([*command, "-sz"], input=b"last", stdout=full,
                                 stderr=subprocess.PIPE, timeout=10)
        assert failure.returncode == 1 and b"write error" in failure.stderr

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    for name, data in {"left": b"\0\nA\n", "right": b"\nB\nC\nlast", "empty": b"",
                       "-dash": b"\r\n\xff"}.items():
        (root / name).write_bytes(data)
    for args in (["left"], ["left", "right"], ["right", "empty", "left"],
                 ["empty", "empty"], ["empty", "right", "empty"],
                 ["-", "left", "right", "-", "left"], ["--", "-dash", "left"],
                 ["left", "missing", "-"], ["left", ".", "-", "right", "-"]):
        compare(args, b"a\nb\nc\n", root)
        compare(["-s", *args], b"a\nb\nc\n", root)
    compare(["left", "--serial", "missing", "right", "-", "-", "missing"], b"stdin", root)
    if Path("/dev/stdin").exists():
        compare(["left", "/dev/stdin", "right"], b"p\nq\n", root)
        compare(["-s", "left", "/dev/stdin", "right"], b"p\nq\n", root)
    for args in (["-d", ",:"], ["--delimiters="], ["-sd|:"], ["-s", "--delimiters", ".;"]):
        compare([*args, "empty", "left", "right", "-", "empty", "right"], b"p\nq\nr", root)
    (root / "binary").write_bytes(b"\0one\ntwo\0\xff\0")
    for args in (["-z"], ["-szd", r"\n;\0"], ["--zero-terminated", "-d", r"\0,"]):
        compare([*args, "empty", "binary", "-", "left", "-", "binary"], b"\0x\ny\0z", root)
    rng = random.Random(200)
    for _ in range(48):
        flags = rng.choice(["-s", "-z", "-sz", "--serial", "--zero-terminated"])
        delim = rng.choice(["", ",", "abc", r"\0-", r"\t\0\n", r"\\", r"\q:\f"])
        files = rng.choices(["left", "right", "empty", "binary", "-", "-"], k=rng.randrange(8))
        data = bytes(rng.choices([0, 1, 9, 10, 13, 32, 128, 255], k=rng.randrange(60)))
        compare([flags, "-d", delim, *files], data, root)
    # Regular files give deterministic 64 KiB reads. Delimiters may fall
    # just before, at, or just after the boundary, including at EOF.
    for separator, flags in [(b"\n", []), (b"\0", ["-z"])]:
        for length in [65534, 65535, 65536]:
            block = b"x" * length + separator
            (root / "edge").write_bytes(block)
            (root / "runs").write_bytes(block + separator * 3 + b"last" + block * 2)
            compare(["-sd", r"\0,:", *flags, "edge", "runs", "-", "edge", "-"],
                    block + b"end", root)
            compare(["-sd", "", *flags, "runs", "edge"], cwd=root)
    (root / "full").write_bytes(b"x" * 4_000_000)
    compare(["full", "empty"], cwd=root)
    compare(["-s", "full", "left"], cwd=root)
    compare(["full", "left", "-", "full"], b"input", root)
    with (root / "full").open("ab") as large:
        large.write(b"\0")
    compare(["-sz", "full", "left"], cwd=root)
    # Include an empty operand after an exact fit, then overflow by one.
    with (root / "full").open("ab") as large:
        large.truncate(32_000_000)
    subprocess.run([*command, "full", "empty"], cwd=root, stdout=subprocess.DEVNULL,
                   timeout=10, check=True)
    (root / "one").write_bytes(b"!")
    limit = subprocess.run([*command, "full", "one"], cwd=root, capture_output=True, timeout=10)
    assert limit.returncode == 1 and not limit.stdout and b"32000000" in limit.stderr
    with (root / "full").open("ab") as large:
        large.write(b"\nlast\n")
    with (root / "result").open("w+b") as out:
        subprocess.run([*command, "-sd,", "full", "one"], cwd=root, stdout=out,
                       timeout=10, check=True)
        assert out.tell() == 32_000_008
        out.seek(-8, os.SEEK_END)
        assert out.read() == b",last\n!\n"
    with (root / "result").open("w+b") as out:
        subprocess.run([*command, "full"], cwd=root, stdout=out, timeout=10, check=True)
        assert out.tell() == 32_000_006
        out.seek(-6, os.SEEK_END)
        assert out.read() == b"\nlast\n"
print(f"opaste passed {checks} GNU comparisons for {command[-1]}")
