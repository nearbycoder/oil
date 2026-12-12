"""Compare rectangle decoding against individual pixels, including Adam7."""
import struct

from check import CHANNELS, MODES, asset, chunk, run, scaled
from qoi import END, header


def region(kind, data, w, rgba, rect, code=0, option=""):
    x, y, width, height = rect
    request = struct.pack(">HHHH", *rect) + data
    expected = b"".join(rgba[4*(w*i+x):4*(w*i+x+width)] for i in range(y, y+height))
    run([kind, option], request, code, b"" if code else expected)


def png_regions():
    w, h = 19, 13
    for mode, depths in MODES.items():
        for depth in depths:
            count = 1 << depth
            values = [tuple((i * 43 + j * 257 + i // 7) % count for j in range(CHANNELS[mode]))
                      for i in range(w * h)]
            extra = b""
            if mode == 3:
                palette = [bytes((i, i ^ 99, 255-i, i ^ 13)) for i in range(count)]
                extra = chunk(b"PLTE", b"".join(px[:3] for px in palette))
                extra += chunk(b"tRNS", bytes(px[3] for px in palette))
                rgba = b"".join(palette[i] for i, in values)
            else:
                rgba = bytearray()
                for px in values:
                    rgb = px[:3] if mode in (2, 6) else px[:1] * 3
                    rgba.extend(scaled(i, depth) for i in rgb)
                    rgba.append(scaled(px[-1], depth) if mode in (4, 6) else 255)
            for interlace in (0, 1):
                data = asset(w, h, depth, mode, interlace, values, extra)
                for rect in [(3, 2, 11, 7), (18, 12, 1, 1), (0, 0, 2, 1)]:
                    region("png", data, w, rgba, rect)
    # Invalid sample in the final full-width row outside the requested crop.
    values = [(0,)] * (w * h - 1) + [(1,)]
    bad = asset(w, h, 1, 3, 1, values, chunk(b"PLTE", b"rgb"))
    region("png", bad, w, b"", (0, 0, 1, 1), 14)
    invalid("png", data, w, h)


def invalid(kind, data, w, h):
    for rect in [(w, 0, 1, 1), (0, h, 1, 1), (1, 1, w, h)]:
        region(kind, data, w, b"", rect, 4)
    region(kind, data, w, b"", (0, 0, 1, 1), 4, "huge")


def qoi_regions():
    w, h = 11, 7
    body = bytes.fromhex("ff 87654321 c8 40 fd 35 c1 40")
    # 1 literal, 9 repeats, a DIFF, 62 repeats, an INDEX, 2 repeats, a DIFF.
    data = header(w, h) + body + END
    rgba = bytes.fromhex("87654321") * 10 + bytes.fromhex("85634121") * 63
    rgba += bytes(4) * 3 + bytes.fromhex("fefefe00")
    for rect in [(0, 0, w, h), (5, 0, 6, 7), (10, 6, 1, 1)]:
        region("qoi", data, w, rgba, rect)
    # A maximum-width sheet has no room for guard columns in a full
    # raster. Decode the final pixel into a small, padded destination.
    last = header(8192) + b"\xfd" * 132 + b"\xc6\xff\xfa\xfb\xfc\xfd" + END
    region("qoi", last, 8192, bytes(8191 * 4) + bytes.fromhex("fafbfcfd"), (8191, 0, 1, 1))
    invalid("qoi", data, w, h)
    region("qoi", data[:-9] + b"\xc1" + END, w, b"", (0, 0, 1, 1), 12)


if __name__ == "__main__":
    png_regions()
    qoi_regions()
    print("PNG and QOI region comparisons passed")
