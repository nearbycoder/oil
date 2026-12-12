"""Optional two-way checks with the ImageMagick 7 PNG codec."""
import struct
import subprocess
import sys


def run(command, data):
    return subprocess.check_output(command, input=data, timeout=15)


def verify():
    magick, *probe = sys.argv[1:]
    w, h = 31, 29
    prefix = struct.pack(">HH", w, h)
    formats = {"PNG8": (8, 3), "PNG24": (8, 2), "PNG32": (8, 6),
               "PNG48": (16, 2), "PNG64": (16, 6)}

    def native(png):
        return run([magick, "png:-", "-depth", "8", "rgba:-"], png)

    for layout, (depth, kind) in formats.items():
        # A small palette fits in PNG8. For PNG48 and PNG64, use
        # replicated bytes so rounding policy is irrelevant.
        rgba = b"".join(bytes((i % 8 * 32, (i // 8) % 4 * 64, (i // 32) % 4 * 64,
                               255 if layout == "PNG8" else i % 256)) for i in range(w * h))
        for flag, interlace in enumerate(("none", "PNG")):
            png = run([magick, "-size", f"{w}x{h}", "-depth", "8", "rgba:-",
                       "-interlace", interlace, layout + ":-"], rgba)
            assert png[24:29] == bytes((depth, kind, 0, 0, flag))
            assert run([*probe, "decode"], png) == native(png), (layout, flag)
    for mode in (0, 2, 4, 6):
        rgba = bytearray()
        for i in range(w * h):
            rgba.extend([i % 256] * 3 if mode in (0, 4) else [i % 9, i % 199, i % 256])
            rgba.append(i % 256 if mode in (4, 6) else 255)
        for method in range(5):
            png = run([*probe, "encode", str(mode), str(method)], prefix + rgba)
            assert native(png) == rgba, (mode, method)
    print("Verified 10 ImageMagick inputs and 20 Oil outputs")


if __name__ == "__main__":
    verify()
