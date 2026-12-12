"""Exercise the format-dispatch API via the freestanding example."""
import itertools
import os
import subprocess
import sys
import zlib
from pathlib import Path

import check
import qoi


def run(args, data, status=0):
    *emulator, converter, probe, source = sys.argv[1:]
    command = [probe, *args] if args else [converter]
    p = subprocess.run([*emulator, *command], input=data, capture_output=True, timeout=15)
    assert (p.returncode, p.stderr) == (status, b""), (data[:40], p)
    if status:
        assert not p.stdout
    return p.stdout


def convert(data, status=0):
    return run([], data, status)


def verify(w, h, pixels, depth, mode):
    # Literal-only QOI input exercises arbitrary alpha and hidden RGB.
    image = qoi.header(w, h, 4, 1) + b"".join(b"\xff" + px for px in pixels) + qoi.END
    expected = b"".join(pixels)
    result = convert(image)
    assert result.startswith(check.header(w, h, depth, mode))
    assert run(["decode"], result) == expected
    if os.getenv("PNG_MAGICK"):
        assert subprocess.check_output([os.environ["PNG_MAGICK"], "png:-", "-depth", "8",
                                       "rgba:-"], input=result, timeout=15) == expected


def all_deltas():
    # Walk every DIFF and LUMA payload. The first 64 pixels are
    # independent two-bit differences. The remaining 16384 exercise
    # every combination of green and the two residuals.
    body = bytearray()
    rgba = bytearray()
    r = g = b = 0
    for dr, dg, db in itertools.product(range(-2, 2), repeat=3):
        body.append(64 | (dr+2) << 4 | (dg+2) << 2 | (db+2))
        r, g, b = (r+dr) % 256, (g+dg) % 256, (b+db) % 256
        rgba.extend((r, g, b, 255))
    for dg, rg, bg in itertools.product(range(-32, 32), range(-8, 8), range(-8, 8)):
        body.extend((128 | (dg+32), (rg+8) << 4 | (bg+8)))
        r, g, b = (r+dg+rg) % 256, (g+dg) % 256, (b+dg+bg) % 256
        rgba.extend((r, g, b, 255))
    png = convert(qoi.header(257, 64, 3) + body + qoi.END)
    assert run(["decode"], png) == rgba


def main():
    all_deltas()
    # Compare PNG input conversion to the independent QOI golden bytes.
    samples = [tuple(qoi.RGBA[i:i+4]) for i in range(0, len(qoi.RGBA), 4)]
    assert convert(check.asset(5, 2, 8, 6, 1, samples)) == qoi.GOLDEN
    for mode in (0, 2, 4, 6):
        colors = [bytes((i, i, i)) if mode in (0, 4) else bytes((i, 128, 71)) for i in range(5)]
        verify(5, 1, [rgb + bytes([i if mode in (4, 6) else 255])
                      for i, rgb in enumerate(colors)], 8, mode)
    verify(37, 23, [bytes.fromhex("abcd1234"), bytes.fromhex("000000ff")] * 425 + [bytes(4)], 2, 3)
    verify(257, 1, [i.to_bytes(4, "big") for i in range(257)], 8, 6)
    verify(53, 7, [bytes([i % 2] * 3 + [255]) for i in range(53*7)], 1, 3)
    for bad, code in [(b"", 6), (b"bogus", 5), (check.MAGIC[:6], 6), (check.MAGIC[:7] + b"x", 5),
                      (qoi.GOLDEN[:4], 6), (qoi.GOLDEN[:-1] + b"x", 7),
                      (qoi.header(2) + b"\0\0" + qoi.END, 7), (check.header(), 6),
                      (check.header(8192, 2048) + check.chunk(b"IDAT", zlib.compress(b"")) + check.END, 2)]:
        convert(bad, code)
    source = Path(sys.argv[-1]).read_bytes()
    encoded = convert(source)
    assert encoded.startswith(qoi.header(32, 24))
    png = convert(encoded)
    assert run(["decode"], png) == run(["decode"], source)
    print(f"Converted courier PNG ({len(source)} bytes) to QOI ({len(encoded)}) and PNG ({len(png)})")


if __name__ == "__main__":
    main()
