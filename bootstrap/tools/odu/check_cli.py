"""Exercise the freestanding record reader. GNU du is only a test oracle."""
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

MAX = 2**64 - 1


def run(data, *options, expected=None, error=None):
    proc = subprocess.run([*sys.argv[1:], *options], input=data,
                          capture_output=True, timeout=20)
    if error is None:
        assert (proc.returncode, proc.stdout, proc.stderr) == (
            0, f"{expected}\n".encode(), b""
        ), proc
    else:
        assert proc.returncode == 2 and proc.stdout == b"", proc
        assert proc.stderr.startswith(error.encode()), proc


def encode(rows):
    return b"".join(f"{dev} {ino} {size}\n".encode() for dev, ino, size in rows)


def differential():
    rng = random.Random(3327)
    for n in (1, 2, 11, 64, 8193):
        keys = [(rng.getrandbits(64), i) for i in range(n)]
        rows = [(*key, rng.getrandbits(64)) for key in keys]
        rows += [(*key, MAX) for key in keys]
        rng.shuffle(rows)
        first = {}
        for dev, ino, amount in rows:
            first.setdefault((dev, ino), amount)
        run(encode(rows), "--capacity", str(n), expected=sum(first.values()))
    # Cross a full 4096-byte input page in a number and between CR and LF.
    run(b" " * 4093 + b"123456 0 1\r\n123456 0 2", expected=1)
    run(b" " * 4090 + b"1 2 3\r\n4 5 6\n", expected=9)
    run(b"\n\r\n\t  0\t0\t  9 \t\r\n0 0 1", expected=9)
    run(b"", expected=0)
    run(encode([(0, 0, MAX), (MAX, MAX, 1), (0, 0, MAX)]), expected=MAX + 1)
    run(encode([(i, MAX, MAX) for i in range(10000)]), expected=MAX * 10000)
    run(b"0 0 1\n", "--capacity", "1396728", expected=1)


def rejections():
    for raw, error in (
        (b"-1 1 0", "invalid byte"),
        (b"1\x002 3", "invalid byte"),
        (b"1 2 3 4", "too many fields"),
        (b"0 0 1\n\n4 5", "expected three fields on line 3"),
        (b"1 2 3\r", "expected LF"),
        (b"1 2 3\r4", "expected LF"),
        (b"1 2 18446744073709551616", "integer overflow"),
        (b"18446744073709551616 2 0", "integer overflow"),
        (b"1 18446744073709551616 0", "integer overflow"),
    ):
        run(raw, error=error)
    for value in ("", "0", "-3", "1396729", "000", "1e3", "9" * 200):
        run(b"", "--capacity", value, error="expected capacity")
    run(b"1 2 3\n1 2 9\n1 3 5", "--capacity", "1",
        error="inode capacity exceeded on line 3")
    run(b"", "--capacity", error="expected [--capacity N]")


def filesystem():
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        regular, link, sparse, symlink = [
            root / p for p in ("file with spaces", "-hard", "sparse", "sym")
        ]
        regular.write_bytes(b"abc" * 2000)
        link.hardlink_to(regular)
        with sparse.open("wb") as stream:
            stream.truncate(5 * 1024**3 + 7)
        symlink.symlink_to(regular.name)
        for paths in ([regular, link], [link, regular, sparse, symlink]):
            stats = [path.lstat() for path in paths]
            for flag in ("-b", "-B1"):
                rows = [(s.st_dev, s.st_ino, s.st_size if flag == "-b"
                         else s.st_blocks * 512) for s in stats]
                output = subprocess.check_output(
                    ["du", "-c", flag, "--", *paths], env={**os.environ, "LC_ALL": "C"}
                )
                total = int(output.splitlines()[-1].split(b"\t")[0])
                run(encode(rows), expected=total)


if __name__ == "__main__":
    help_output = subprocess.check_output([*sys.argv[1:], "--help"], timeout=10)
    assert help_output.startswith(b"Usage: odu-accumulate [--capacity N]")
    differential()
    rejections()
    filesystem()
    print("Verified streamed records, rejection paths and GNU du totals")
