"""Offline differential tests. Pass module names to select a subset."""
import itertools
import random
import sys
import tempfile
from pathlib import Path

from verify import check_program, position_cases

CORE = ["codec", "validate"]
RANGES = ["unicode/classify", "ranges"]
GRAPHEME = ["codec", "unicode/grapheme_data", "grapheme", "caret", "buffers"]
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


# Concatenating these units preserves the indicated grapheme boundaries.
CLUSTERS = ["a", "b", "雪", "👩🏽‍💻", "e\u0301", "é", "🇩🇪", "🇯🇵", "क्‍ष", "\0", "\r\n"]


def cluster_pairs():
    rng = random.Random(315)
    yield list("kitten"), list("sitting")
    yield ["a", "b"], ["a\u0301", "b"]
    yield ["🇦🇧", "🇨", "z"], ["🇦🇨", "z"]
    yield ["👩", "💻", "a"], ["👩‍💻", "a"]
    yield ["a", "\r", "b"], ["a", "\r\n", "b"]
    yield [], []
    yield ["é"], ["e\u0301"]
    yield ["a", "👩🏽‍💻", "b"], ["a", "🇯🇵", "b"]
    yield ["a", "b"] * 60, ["b", "a"] * 60
    words = [list(s) for n in range(5) for s in itertools.product("ab", repeat=n)]
    yield from itertools.product(words, repeat=2)
    for _ in range(500):
        left = rng.choices(CLUSTERS, k=rng.randrange(12))
        pre, post = sorted(rng.choices(range(len(left) + 1), k=2))
        right = left[:pre] + rng.choices(CLUSTERS, k=rng.randrange(6)) + left[post:]
        yield left, right


def distance_cases(folder):
    data = bytearray()
    for left, right in cluster_pairs():
        # Full matrix oracle, independent of banding and row reuse.
        scores = [[i] + [0] * len(right) for i in range(len(left) + 1)]
        scores[0] = list(range(len(right) + 1))
        for i, x in enumerate(left, 1):
            for j, y in enumerate(right, 1):
                scores[i][j] = min(scores[i-1][j-1] + (x != y),
                                   scores[i][j-1] + 1, scores[i-1][j] + 1)
        a = "".join(left).encode()
        b = "".join(right).encode()
        data.extend((len(a), len(b), scores[-1][-1]))
        data.extend(a + b)
    path = folder / "distance.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def delta_cases(folder):
    data = bytearray()
    for left, right in cluster_pairs():
        # Compare entire tokens, preserving common bytes that form clusters.
        a = "".join(left).encode()
        b = "".join(right).encode()
        while left and right and left[0] == right[0]:
            left, right = left[1:], right[1:]
        start = len(a) - len("".join(left).encode())
        while left and right and left[-1] == right[-1]:
            left, right = left[:-1], right[:-1]
        old_end = start + len("".join(left).encode())
        new_end = start + len("".join(right).encode())
        data.extend((len(a), len(b), start, old_end, new_end))
        data.extend(a + b)
    path = folder / "delta.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def batch_cases(folder):
    rng = random.Random(765)
    data = bytearray()
    samples = [
        ([], [(0, 0, "X"), (0, 0, "Y")]),
        (["a", "b"], [(1, 1, "\u0301"), (1, 2, "x")]),
        (["a", "b", "c"], [(0, 1, "α"), (1, 2, ""), (2, 3, "β")]),
        (["🇦🇧", "🇨🇩"], [(0, 0, "🇪"), (1, 2, "🇫")]),
    ]
    for _ in range(1200):
        text = rng.choices(CLUSTERS, k=rng.randrange(10))
        points = sorted(rng.choices(range(len(text) + 1), k=2 * rng.randrange(6)))
        edits = [(first, last, "".join(rng.choices(CLUSTERS + ["\u0301"], k=rng.randrange(3))))
                 for first, last in zip(points[::2], points[1::2])]
        samples.append((text, edits))
    for text, edits in samples:
        raw = "".join(text).encode()
        updated = text.copy()
        for first, last, value in reversed(edits):
            updated[first:last] = [value]
        wanted = "".join(updated).encode()
        data.extend((len(raw), len(edits), len(wanted)))
        data.extend(raw)
        for first, last, value in edits:
            start = len("".join(text[:first]).encode())
            end = len("".join(text[:last]).encode())
            data.extend((start, end, len(value.encode())))
            data.extend(value.encode())
        data.extend(wanted)
    path = folder / "batch.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


TESTS = {
    "batch": (CORE + ["unicode/grapheme_data", "grapheme", "buffers", "batch"], batch_cases),
    "delta": (GRAPHEME + ["pair", "delta", "validate", "edit"], delta_cases),
    "distance": (GRAPHEME + ["pair", "distance"], distance_cases),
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
