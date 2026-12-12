"""Check transition boundaries and malformed TZif files without editing OS data."""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def block(version=b"\0", width=4, transitions=(-1, 100), indexes=b"\1\0",
          standard=b"", universal=b""):
    labels = b"OLD\0NEW\0"
    header = b"TZif" + version + bytes(15) + struct.pack(
        ">6I", len(universal), len(standard), 0, len(transitions), 2, len(labels))
    times = b"".join(t.to_bytes(width, "big", signed=True) for t in transitions)
    records = struct.pack(">iBBiBB", -3600, 0, 0, 19800, 1, 4)
    return header + times + indexes + records + labels + standard + universal


def check(path, data, expected=None):
    path.write_bytes(data)
    proc = subprocess.run([*sys.argv[1:], str(path)], capture_output=True, timeout=5)
    assert proc.returncode == (1 if expected is None else 0), (data[:65], proc)
    assert proc.stdout == (expected or b""), proc


def run(path):
    old = f"{(1 << 64) - 3600} OLD\n".encode()
    new = b"19800 NEW\n"
    expected = old + new * 3 + old * 2
    base = block()
    check(path, base, expected)
    check(path, block(standard=b"\1\1", universal=b"\0\1"), expected)
    check(path, block(transitions=(), indexes=b""), old * 6)
    for version in [b"2", b"3", b"4"]:
        full = block(version) + block(version, 8, (-1, 100, 4294967297), b"\1\0\1") + b"\n\n"
        check(path, full, old + new * 3 + old + new)
        check(path, full[:-1])
        check(path, full[:-4])
        check(path, full[:-1] + b"X")
        check(path, block(version))
        check(path, block(version) + block(b"\0", 8) + b"\n\n")
    for stop in range(len(base)):
        check(path, base[:stop])
    for offset, invalid in [(0, b"NOPE"), (4, b"9"), (52, b"\x02"), (54, b"\x7f\xff\xff\xff"),
                            (58, b"\x02"), (59, b"\x08"), (66, b"\x01"), (73, b"Q")]:
        check(path, base[:offset] + invalid + base[offset + len(invalid):])
    for offset in range(20, 44, 4):
        check(path, base[:offset] + b"\xff" * 4 + base[offset + 4:])
    for bad in [block(transitions=(0, 0)), block(transitions=(1, 0)),
                block(standard=b"\0\1", universal=b"\1\1"),
                block(standard=b"\1\x02"), base + b"x", bytes(16385)]:
        check(path, bad)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        run(Path(directory) / "test.tzif")
    print("Verified TZif v1 to v4, signed transitions, malformed inputs and zone path bounds")
