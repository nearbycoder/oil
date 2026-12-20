"""Call the exported Oil functions in a shared library. See docs/native-objects.md."""

import ctypes
from pathlib import Path
import sys


def affected_frames(library, first, cut, end):
    # ctypes converts even negative and oversized integers to unsigned values.
    for frame in (first, cut, end):
        if type(frame) is not int or not 0 <= frame < 2**64:
            raise ValueError("expected an unsigned 64-bit frame number")
    if not library.oil_valid_cut(first, cut, end):
        raise ValueError("each shot must keep at least one frame")
    return library.oil_dirty_frames(first, end)


def load(path):
    library = ctypes.CDLL(str(Path(path).resolve(strict=True)))
    word = ctypes.c_uint64
    library.oil_valid_cut.argtypes = [word, word, word]
    library.oil_valid_cut.restype = word
    library.oil_dirty_frames.argtypes = [word, word]
    library.oil_dirty_frames.restype = word
    library.oil_camera_id.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    library.oil_camera_id.restype = word
    return library


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 examples/cut.py PATH_TO_LIBCUT")
    lib = load(sys.argv[1])
    for name, expected in [(b"chase", 1), (b"wheel", 2), (b"wheel\0", 0), (b"\xff", 0)]:
        if lib.oil_camera_id(name, len(name)) != expected:
            sys.exit("unexpected camera name result")
    print(affected_frames(lib, 96, 201, 228))
