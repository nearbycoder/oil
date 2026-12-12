"""Offline differential tests. Pass module names to select a subset."""
import random
import sys
import tempfile
from pathlib import Path

from verify import check_program, position_cases

CORE = ["codec", "validate"]
RANGES = ["unicode/classify", "ranges"]
FOLD = ["unicode/fold_data", "unicode/full_data", "casefold"]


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


def search_cases(folder):
    rng = random.Random(977)
    data = bytearray()
    pairs = [("", ""), ("x", ""), ("", "x"), ("🙂Straße!", "STRASSE"), ("ß", "s"),
             ("ßs", "s"), ("sß", "ss"), ("ﬃ", "ff"), ("fﬃ", "ffi"),
             ("ßßss", "sss"), ("İi", "i"), ("İ", "i\u0307"), ("É", "e\u0301"),
             ("Σσς", "ςΣ"), ("x\0ß", "\0ss"), ("ababaababab", "ababab")]
    alphabet = "SßSsẞiİ\u0307ﬃFFfIΣσςKk𐐨🚀雪\0"
    for _ in range(1800):
        text = "".join(rng.choices(alphabet, k=rng.randrange(24)))
        a, b = sorted(rng.choices(range(len(text) + 1), k=2))
        pairs += [(text, text[a:b].casefold()), (text, "".join(rng.choices(alphabet, k=rng.randrange(6))))]
    for text, needle in pairs:
        # Independently compare every complete source substring.
        folded = needle.casefold()
        first, end = next(((len(text[:i].encode()), len(text[:j].encode()))
                           for i in range(len(text) + 1) for j in range(i, len(text) + 1)
                           if text[i:j].casefold() == folded), (255, 255))
        data.extend((len(text.encode()), len(needle.encode()), first, end))
        data.extend(text.encode() + needle.encode())
    path = folder / "search.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


TESTS = {
    "search": (CORE + RANGES + FOLD + ["buffers", "search"], search_cases),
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
