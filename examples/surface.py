"""Read an Oil material record with ctypes. See docs/native-objects.md."""

import ctypes
from pathlib import Path
import sys


class Surface(ctypes.Structure):
    # Follow the generated header, including the 64-bit word for a bool.
    _fields_ = [
        ("field_red", ctypes.c_uint64),
        ("field_green", ctypes.c_uint64),
        ("field_blue", ctypes.c_uint64),
        ("field_roughness", ctypes.c_uint64),
        ("field_metallic", ctypes.c_uint64),
    ]

    def values(self):
        return tuple(getattr(self, field) for field, _ in self._fields_)


def load(path):
    library = ctypes.CDLL(str(Path(path).resolve(strict=True)))
    library.oil_surface.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(Surface), ctypes.c_size_t,
    ]
    library.oil_surface.restype = ctypes.c_uint64
    return library


def surface(library, name):
    if not isinstance(name, bytes):
        raise TypeError("expected a material name encoded as bytes")
    rec = Surface()
    if not library.oil_surface(name, len(name), ctypes.byref(rec), ctypes.sizeof(rec)):
        raise ValueError("Oil rejected the input span or result storage")
    return rec


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 examples/surface.py PATH_TO_LIBSURFACE")
    lib = load(sys.argv[1])
    if surface(lib, b"blue\0").values() != (128, 128, 128, 500, 0):
        sys.exit("expected the neutral material for an unknown name")
    rec = surface(lib, b"chrome")
    if lib.oil_surface(None, 1, ctypes.byref(rec), ctypes.sizeof(rec)):
        sys.exit("unexpected success for an invalid span")
    if rec.values() != (242, 245, 250, 25, 1):
        sys.exit("expected the previous chrome result to survive rejection")
    print(*surface(lib, b"blue").values())
