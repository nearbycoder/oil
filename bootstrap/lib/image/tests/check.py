"""External test oracle using only Python's binary packing and zlib."""
import struct
import subprocess
import sys
import zlib
from pathlib import Path

MAGIC = b"\x89PNG\r\n\x1a\n"
COUNT = 0
MODES = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}


def chunk(kind, data=b""):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def header(w=3, h=2, depth=8, mode=6, compression=0, filtering=0, interlace=0):
    return MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, mode,
                                               compression, filtering, interlace))


def run(args, data, code=0, expected=None):
    global COUNT
    p = subprocess.run([*sys.argv[1:], *args], input=data, capture_output=True, timeout=10)
    assert (p.returncode, p.stderr) == (code, b""), (args, data[:40], p.returncode, code, p.stderr)
    if code or expected is not None:
        assert p.stdout == (expected or b""), (args, p.stdout[:32], (expected or b"")[:32])
    COUNT += 1
    return p.stdout


def headers():
    def check(data, code=0, size=(3, 2)):
        run(["header"], data, code, b"%d\n%d\n" % size if not code else b"")

    run(["span"], b"", 1)
    for n in range(33):
        check(header()[:n], 6)
    for mode, depths in MODES.items():
        for depth in depths:
            check(header(mode=mode, depth=depth, interlace=1))
        check(header(mode=mode, depth=3), 9)
    for w, h in [(8192, 2048), (1, 8192), (1, 1)]:
        check(header(w, h), size=(w, h))
    for w, h in [(0, 1), (1, 0), (8193, 1), (1, 8193), (8192, 2049), (0xFFFFFFFF, 1)]:
        check(header(w, h), 4)
    for opt in [dict(mode=1), dict(depth=4), dict(compression=1), dict(filtering=1), dict(interlace=2)]:
        check(header(**opt), 9)
    for pos, code in [(0, 5), (7, 5), (11, 7), (12, 7), (23, 8), (32, 8)]:
        bad = bytearray(header())
        bad[pos] ^= 1
        check(bad, code)


def main():
    headers()
    print(f"{Path(sys.argv[-1]).name} passed {COUNT} PNG comparisons")


if __name__ == "__main__":
    main()
