"""Independent byte-level checks for the macOS target proof."""
import hashlib
from pathlib import Path
import subprocess
import sys


def verify_sha(tmp, command):
    data = tmp / "digest-input"
    for size in (0, 1, 3, 55, 56, 57, 63, 64, 65, 112, 119, 120, 128,
                 4095, 4096, 4097, 16384, 65535):
        value = b"abc" if size == 3 else bytes((x * 7 + 149) % 256 for x in range(size))
        data.write_bytes(value)
        actual = subprocess.check_output([*command, data], timeout=15)
        if actual != hashlib.sha256(value).digest():
            raise AssertionError(f"SHA-256 mismatch at length {size}")


if __name__ == "__main__":
    directory, arch, *runner = sys.argv[1:]
    folder = Path(directory)
    verify_sha(folder, [*runner, folder / f"sha-{arch}"])
    print(f"Verified signature digest on linux-{arch}")
