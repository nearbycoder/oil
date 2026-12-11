"""Verify output size, RGB composition, scratch space and error handling."""
from pathlib import Path
import subprocess
import sys

from oracle import over


def verify(command):
    for name, w, h in [("small", 4, 3), ("wide", 8192, 1), ("tall", 1, 8192)]:
        data = subprocess.check_output([*command, name], timeout=15)
        expected = bytearray(f"P6\n{w} {h}\n255\n".encode())
        for i in range(w * h):
            rgb = over((i * 2654435769) & 0xFFFFFFFF, 0xFF223344)
            expected.extend((rgb & 0xFFFFFF).to_bytes(3, "big"))
        assert data == expected, (name, data[:32], expected[:32])
    for name, code in [("invalid", 1), ("short", 5), ("color", 3)]:
        p = subprocess.run([*command, name], capture_output=True, timeout=10)
        assert p.returncode == code and not p.stdout, p
    if Path("/dev/full").is_char_device():
        with open("/dev/full", "wb") as full:
            p = subprocess.run(command, stdout=full, timeout=10)
            assert p.returncode == 28, p
    print(f"{Path(command[-1]).name} passed row export and error checks")


if __name__ == "__main__":
    verify(sys.argv[1:])
