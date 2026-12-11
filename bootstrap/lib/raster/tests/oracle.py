"""Compare every output word and all padding against a Python raster oracle."""
import random
import struct
import subprocess
import sys
from pathlib import Path

ARG = struct.Struct("<16Q256I")
OUT = struct.Struct("<Q256I")
SIGN = 1 << 63
MASK = (1 << 64) - 1
CAP = 1 << 24
IMAGE = [(i * 0x9E3779B9) & 0xFFFFFFFF for i in range(256)]
rng = random.Random(704)
payload = bytearray()
expected = []


def case(args, status, pixels=IMAGE, initial=IMAGE):
    words = [n & MASK for n in args]
    payload.extend(ARG.pack(*words, *([0] * (16 - len(words))), *initial))
    expected.append((args, OUT.pack(status, *pixels)))


def surface(base, w, h, pitch):
    return base | ((w - 1) << 24) | ((h - 1) << 37) | ((pitch - 1) << 50)


BASE, W, H, PITCH = 11, 13, 9, 19
DST = surface(BASE, W, H, PITCH)


def at(x, y):
    return BASE + y * PITCH + x


def visible(x, y):
    return 0 <= x < W and 0 <= y < H


def surfaces():
    for layout in [(0, 1, 1, 1), (CAP - 1, 1, 1, 8192), (0, 8192, 2048, 8192),
                   (0, 1, 8192, 1), (CAP - 13, 4, 2, 9), (BASE, W, H, PITCH)]:
        case((0, *layout), surface(*layout))
    for bad in [(0, 3, 1, 2), (0, 0, 1, 1), (0, 1, 0, 1), (0, 1, 8193, 1),
                (0, 1, 1, 8193), (CAP - 12, 4, 2, 9), (MASK, 1, 1, 1), (0, 1, MASK, 1)]:
        case((0, *bad), SIGN + 1)
    for s in [SIGN, MASK, surface(CAP - 1, 2, 1, 2), surface(0, 5, 1, 4)]:
        case((1, s, 0, 0), SIGN + 1)
        case((2, s, 0, 0, 0), SIGN + 1)
    for x in (-32769, -32768, -1, 0, 1, W - 1, W, 32767, 32768):
        for y in (-1, 0, H - 1, H):
            case((1, DST, x, y), IMAGE[at(x, y)] if visible(x, y) else SIGN + 2)
            pixels = IMAGE.copy()
            if visible(x, y):
                pixels[at(x, y)] = 0xFFFFFFFF
            status = int(visible(x, y)) if -32768 <= x <= 32767 else SIGN + 2
            case((2, DST, x, y, 0xFFFFFFFF), status, pixels)
    case((2, DST, 0, 0, 1 << 32), SIGN + 3)


def verify():
    surfaces()
    command = sys.argv[1:]
    got = subprocess.check_output(command, input=bytes(payload), timeout=30)
    assert len(got) == len(expected) * OUT.size, (len(got), len(expected))
    for i, (args, wanted) in enumerate(expected):
        output = got[i * OUT.size:(i + 1) * OUT.size]
        if output != wanted:
            differences = [(j, a, b) for j, (a, b) in enumerate(
                zip(OUT.unpack(output), OUT.unpack(wanted))) if a != b]
            raise AssertionError((i, args, differences[:10]))
    print(f"{Path(command[-1]).name} passed {len(expected)} raster comparisons")


if __name__ == "__main__":
    verify()
