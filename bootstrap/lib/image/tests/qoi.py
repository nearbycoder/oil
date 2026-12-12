"""Wire tests for Oil QOI. The small golden file was independently
encoded from the RGBA bytes by FFmpeg n9.0.2 and ImageMagick 7.1.2-34.
"""
import os
import struct
import subprocess
import sys


GOLDEN = bytes.fromhex("716f696600000005000000020400c17ea99e9754ffff010281003dc10000000000000001")
RGBA = bytes.fromhex("000000ff 000000ff 010100ff 0b0a0fff ff0102ff ff010281 00000000 010100ff 010100ff 010100ff")
END = bytes(7) + b"\x01"


def header(w=1, h=1, channels=4, space=0):
    return struct.pack(">4sIIBB", b"qoif", w, h, channels, space)


def run(command, data, status=0, expected=None, *args):
    result = subprocess.run([*sys.argv[1:], command, *args], input=data, capture_output=True, timeout=10)
    assert (result.returncode, result.stderr) == (status, b""), (command, data[:30], result)
    if status or expected is not None:
        assert result.stdout == (expected or b""), (command, result.stdout[:80], expected)
    return result.stdout


def validate():
    run("span", GOLDEN, 1)
    for i in range(14):
        run("header", header()[:i], 6)
    run("header", b"bad!" + header()[4:], 5)
    for bad in [header(0), header(1, 0), header(8193), header(1, 8193),
                header(8192, 2049), header(0xffffffff, 0xffffffff)]:
        run("header", bad, 4)
    for bad in [header(channels=2), header(channels=5), header(space=2)]:
        run("header", bad, 9)
    run("header", header(8192, 2048, 3, 1), expected=b"8192\n2048\n")
    run("validate", GOLDEN, expected=b"5\n2\n")
    run("validate", header(2, 31) + b"\xfd" + END, expected=b"2\n31\n")
    run("validate", header(3) + b"\x00\xc0\x00" + END, expected=b"3\n1\n")
    for short in [b"\x80", b"\xfe", b"\xfe\x00\x00", b"\xff\x00\x00\x00"]:
        run("validate", header() + short + END, 6)
    for bad in [header() + b"\xc0" + bytes(8), GOLDEN + b"x",
                header(2) + b"\x03\x03" + END, header(2) + b"\x00\x00" + END]:
        run("validate", bad, 7)
    run("validate", header() + b"\xc0", 6)
    for body in [b"", b"\xc1", b"\x6a\x6a", b"\xfd"]:
        run("validate", header() + body + END, 12)
    run("validate", header(3) + b"\xc1" + END, 12)
    run("validate", GOLDEN + END, 12)


def decode():
    run("decode", GOLDEN, expected=RGBA)
    for flag, code in [("short", 2), ("alias", 3), ("align", 1), ("wrong", 4)]:
        run("decode", GOLDEN, code, None, flag)
    # Runs crossing rows, the initial opaque black and its cached slot.
    run("decode", header(5, 13) + bytes([253, 192, 0, 53]) + END,
        expected=b"\0\0\0\xff" * 63 + bytes(4) + b"\0\0\0\xff")
    # Channel hints cannot override alpha. RGB keeps the previous alpha.
    body = bytes([255, 254, 0, 2, 19, 254, 31, 42, 255, 127, 128, 0, 191, 255])
    rgba = bytes([254, 0, 2, 19, 31, 42, 255, 19, 32, 43, 0, 19,
                  248, 11, 216, 19, 30, 42, 254, 19])
    run("decode", header(5, 1, 3, 1) + body + END, expected=rgba)
    # Same slot, different color. A stale cache must not survive replacement.
    run("decode", header(4) + bytes([254, 64, 0, 0, 254, 128, 0, 0, 0, 53]) + END,
        expected=bytes.fromhex("400000ff 800000ff 00000000 800000ff"))
    for tail, code in [(b"\xff\0\0\0", 6), (b"\xc2", 12), (b"\x11\x11", 7)]:
        run("decode", GOLDEN[:-9] + tail + END, code)
    run("decode", GOLDEN[:-1] + b"\0", 7)


def encode():
    prefix = struct.pack(">HH", 5, 2)
    for flag in ("exact", "bound"):
        run("encode", prefix + RGBA, 0, GOLDEN, "4", "0", flag)
    for flag, code in [("short", 2), ("alias", 3), ("scratch", 2)]:
        run("encode", prefix + RGBA, code, None, "4", "0", flag)
    run("encode", prefix + RGBA, 9, None, "4", "2")
    run("encode", prefix + RGBA, 9, None, "2", "0")
    run("encode", struct.pack(">HH", 1, 2) + bytes.fromhex("112233ff 112233fe"), 15, None, "3", "1")
    for n, body in [(1, b"\xc0"), (62, b"\xfd"), (63, b"\xfd\xc0"), (125, b"\xfd\xfd\xc0")]:
        run("encode", struct.pack(">HH", 1, n) + b"\0\0\0\xff" * n,
            0, header(1, n, 3, 1) + body + END, "3", "1")
    for rgba, body in [("feff01ff", "47"), ("d8e0d8ff", "8000"), ("261f26ff", "bfff"),
                       ("331199ff", "fe331199"), ("00000000", "00"), ("0000ff01", "ff0000ff01")]:
        run("encode", struct.pack(">HH", 1, 1) + bytes.fromhex(rgba),
            0, header() + bytes.fromhex(body) + END, "4", "0")
    for channels in (3, 4):
        raw = bytes((i * 133 + i // 7) % 256 if channels == 4 or i % 4 != 3 else 255
                    for i in range(119 * 131 * 4))
        packed = run("encode", struct.pack(">HH", 119, 131) + raw, 0, None, str(channels), "1")
        run("decode", packed, expected=raw)


def interop(magick):
    w, h = 73, 51
    raw = bytes(((i // 16) * 239 + (i % 4) * 13) % 256 for i in range(w * h * 4))
    native = subprocess.check_output([magick, "-size", f"{w}x{h}", "-depth", "8",
                                      "rgba:-", "qoi:-"], input=raw, timeout=15)
    run("decode", native, expected=raw)
    encoded = run("encode", struct.pack(">HH", w, h) + raw, 0, None, "4", "0")
    assert subprocess.check_output([magick, "qoi:-", "-depth", "8", "rgba:-"],
                                   input=encoded, timeout=15) == raw


if __name__ == "__main__":
    validate()
    decode()
    encode()
    if os.getenv("QOI_MAGICK"):
        interop(os.environ["QOI_MAGICK"])
    print("QOI comparisons passed")
