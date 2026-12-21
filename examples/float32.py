"""Call the binary32 camera curve. See docs/native-objects.md."""

import ctypes
from pathlib import Path
import struct
import sys


def load(path):
    library = ctypes.CDLL(str(Path(path).resolve(strict=True)))
    library.oil_camera_ease.argtypes = [ctypes.c_uint64]
    library.oil_camera_ease.restype = ctypes.c_uint64
    return library


def ease(library, progress):
    bits, = struct.unpack("<I", struct.pack("<f", progress))
    result = library.oil_camera_ease(bits)
    position, = struct.unpack("<f", struct.pack("<I", result))
    return position


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 examples/float32.py PATH_TO_LIBCAMERA")
    print(ease(load(sys.argv[1]), 0.25))
