"""Independently composite every source pixel at all eight orientations."""
import sys
import zlib
from pathlib import Path

from check import chunk, END, header


def pixels(path, w, h, mode, channels):
    data = Path(path).read_bytes()
    payload = data[41:-16]
    assert data == header(w, h, 8, mode) + chunk(b"IDAT", payload) + END
    rows = zlib.decompress(payload)
    size = w * channels + 1
    assert len(rows) == h * size and not any(rows[::size])
    return [[rows[p:p + channels] for p in range(i + 1, i + size, channels)]
            for i in range(0, len(rows), size)]


def verify():
    src = pixels(sys.argv[1], 32, 24, 6, 4)
    sheet = pixels(sys.argv[2], 608, 304, 2, 3)
    assert {p[3] for row in src for p in row} == {0, 91, 255}
    for mode in range(8):
        image = [line[::-1] for line in src] if mode >= 4 else src
        for _ in range(mode % 4):
            image = list(zip(*image[::-1]))
        x0, y0 = (mode % 4) * 152 + 4, (mode // 4) * 152 + 4
        x1, y1 = 72 - len(image[0]) * 2, 72 - len(image) * 2
        for y in range(144):
            for x in range(144):
                ink = (36, 38, 57) if (x // 8 + y // 8) % 2 else (48, 52, 74)
                if y in (0, 143) or x in (0, 143):
                    ink = (78, 80, 103)
                i, j = (x - x1) // 4, (y - y1) // 4
                if 0 <= i < len(image[0]) and 0 <= j < len(image):
                    *rgb, a = image[j][i]
                    ink = [(c * a + d * (255 - a) + 127) // 255 for c, d in zip(rgb, ink)]
                assert sheet[y0 + y][x0 + x] == bytes(ink), (mode, x, y)
    print("Verified eight 4x orientations and alpha compositing")


if __name__ == "__main__":
    verify()
