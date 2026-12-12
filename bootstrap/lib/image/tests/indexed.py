"""Inspect indexed PNG framing and filtered rows independently of Oil."""
import os
import struct
import subprocess
import zlib

from check import END, chunk, filter_row, header, run


def verify(w, h, colors, method):
    count = len(colors)
    depth = next(d for d in (1, 2, 4, 8) if count <= 1 << d)
    order = [i if i < count else (i * 173 + i // 5) % count for i in range(w*h)]
    rgba = b"".join(colors[i] for i in order)
    data = run(["indexed", "3", str(method)], struct.pack(">HH", w, h) + rgba)
    prefix = header(w, h, depth, 3) + chunk(b"PLTE", b"".join(c[:3] for c in colors))
    alpha = bytes(c[3] for c in colors).rstrip(b"\xff")
    if alpha:
        prefix += chunk(b"tRNS", alpha)
    assert data.startswith(prefix)
    pos = len(prefix)
    length = struct.unpack_from(">I", data, pos)[0]
    payload = data[pos+8:pos+8+length]
    assert data[pos:] == chunk(b"IDAT", payload) + END
    previous = b""
    raw = bytearray()
    for y in range(h):
        bits = "".join(f"{i:0{depth}b}" for i in order[w*y:w*(y+1)])
        bits += "0" * (-len(bits) % 8)
        row = int(bits, 2).to_bytes(len(bits) // 8, "big")
        raw.extend(filter_row(row, previous, 1, method))
        previous = row
    assert zlib.decompress(payload) == raw
    run(["decode"], data, expected=rgba)
    if os.getenv("PNG_MAGICK") and method == 4:
        assert subprocess.check_output([os.environ["PNG_MAGICK"], "png:-", "-depth", "8",
                                       "rgba:-"], input=data, timeout=15) == rgba


def main():
    # Equal RGB with distinct alpha remains distinct, including alpha zero.
    transparent = [bytes.fromhex(c) for c in ("00220000", "00220001", "002200ff")]
    verify(7, 5, transparent, 4)
    verify(1, 1, [bytes(4)], 0)
    for count in (1, 2, 3, 4, 5, 16, 17, 255, 256):
        colors = [bytes((i, 255-i, i ^ 77, 255 if i >= count//2 else i)) for i in range(count)]
        for method in range(5):
            verify(29, 11, colors, method)
    # Stress probing across slot 511 and a stored DEFLATE block boundary.
    colors = [n.to_bytes(4, "big")[1:] + b"\xff" for n in range(200000)
              if (((n | 0xff000000) * 2654435761) >> 23) & 511 == 511][:32]
    assert len(colors) == 32
    verify(257, 257, colors, 1)
    tiny = struct.pack(">HH", 2, 2) + bytes(16)
    for option, code in [("short", 2), ("scratch", 2), ("unaligned", 1), ("alias", 3)]:
        run(["indexed", "3", "0", option], tiny, code)
    run(["indexed", "3", "5"], tiny, 13)
    colors = [i.to_bytes(4, "big") for i in range(257)]
    run(["indexed", "3", "0", "too_many"], struct.pack(">HH", 257, 1) + b"".join(colors), 15)
    print("Indexed PNG comparisons passed")


if __name__ == "__main__":
    main()
