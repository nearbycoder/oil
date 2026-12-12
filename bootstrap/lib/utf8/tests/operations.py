"""Offline differential tests. Pass module names to select a subset."""
import random
import sys
import tempfile
from pathlib import Path

from verify import check_program, position_cases

CORE = ["codec", "validate"]
RANGES = ["unicode/classify", "ranges"]

def transcode_cases(folder):
    rng = random.Random(856)
    data = bytearray()
    for big, encoding in enumerate(("utf-16-le", "utf-16-be")):
        def add(raw):
            try:
                encoded = raw.decode(encoding).encode()
            except UnicodeDecodeError:
                data.extend((big, len(raw), 255))
                data.extend(raw)
            else:
                data.extend((big, len(raw), len(encoded)))
                data.extend(raw + encoded)

        for text in ["", "A\0雪ß🌙", "\ufeff\ufffe\uffff", "\U0010ffff", "👩🏽‍💻" * 8]:
            add(text.encode(encoding))
        # Check every single unit, including each unpaired surrogate.
        for unit in range(65536):
            add(unit.to_bytes(2, "big" if big else "little"))
        for i in range(1024):
            add(chr(65536 + 1025 * i).encode(encoding))
        for _ in range(1500):
            add("A🙂".encode(encoding) + rng.randbytes(rng.randrange(40)))
    path = folder / "transcode.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


TESTS = {
    "transcode": (CORE + ["utf16", "buffers", "transcode"], transcode_cases),
    "lines": (CORE + RANGES + ["utf16", "positions", "lines"], position_cases),
}


def main():
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for name in sys.argv[1:] or TESTS:
            libraries, fixtures = TESTS[name]
            check_program(folder, name, libraries + ["tests/assertions"], fixtures(folder))


if __name__ == "__main__":
    main()
