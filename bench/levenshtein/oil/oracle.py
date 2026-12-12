"""Independent full-matrix recurrence checks for the two Oil CLI modes."""

import hashlib
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def distance(a, b):
    rows = [list(range(len(b) + 1))]
    for i, x in enumerate(a, 1):
        old = rows[-1]
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(row[-1] + 1, old[j] + 1, old[j - 1] + (x != y)))
        rows.append(row)
    return rows[-1][-1]


def bit_distance(a, b):
    """Independent Myers bit vectors in Python integers for exhaustive corpus checks."""
    if not a:
        return len(b)
    masks = {}
    for i, byte in enumerate(a):
        masks[byte] = masks.get(byte, 0) | (1 << i)
    positive, negative = -1, 0
    score = len(a)
    high = 1 << (len(a) - 1)
    for byte in b:
        eq = masks.get(byte, 0)
        vertical = eq | negative
        horizontal = (((eq & positive) + positive) ^ positive) | eq
        pos = negative | ~(horizontal | positive)
        neg = positive & horizontal
        score += bool(pos & high) - bool(neg & high)
        pos = (pos << 1) | 1
        neg <<= 1
        positive = neg | ~(vertical | pos)
        negative = vertical & pos
    return score


def run(*args, invalid=False, pairs=False):
    binary = runner[-1] + (".pairs" if pairs else "")
    p = subprocess.run([*runner[:-1], binary, *args], capture_output=True, timeout=60)
    if invalid:
        assert p.returncode == 2 and p.stderr and not p.stdout, p
    else:
        assert p.returncode == 0 and not p.stderr, p
    return p.stdout


def ordered(words, best):
    count = len(words) * (len(words) - 1)
    expected = f"times: {count}\nmin_distance: {best}\n".encode()
    assert run(*words) == expected, (words, best)


def modern(path, total):
    result = run(path)
    assert re.fullmatch(rb"%d [0-9]+\n" % total, result), (result, total)


def cases():
    yield b"", b""
    yield b"", b"abcdef"
    yield b"kitten", b"sitting"
    yield b"abcdefgh", b"abcdefgh"
    yield b"0123456789", b"1234567890"
    yield b"\xff" * 36, b"\xfe" * 36
    rng = random.Random(0xD15A)
    for n in (1, 7, 8, 9, 11, 12, 13, 31, 40, 64, 65, 127):
        # Include partial bytes, the scalar cutoff and unaligned word starts.
        for k in range(6):
            pool = b"abcd" if k % 2 else bytes(range(1, 256))
            a = bytes(rng.choices(pool, k=n))
            b = bytes(rng.choices(pool, k=n + k))
            yield (a, b) if k % 2 else (b, a)
    # Exercise all final lanes, including both buffers and all byte values
    # allowed in argv. Single-bit changes detect discarded character planes.
    for lane in range(32):
        n = 65 + lane
        word = bytes(rng.choices(bytes(range(1, 256)), k=n))
        mask = 1 << (lane % 8)
        edit = word[-1] ^ mask
        if edit == 0:
            word = word[:-1] + b"\xff"
            edit = 255 ^ mask
        yield word, word[:-1] + bytes([edit])
        yield bytes(rng.choices(b"abc", k=8 + lane)), bytes(rng.choices(b"ab", k=n + 32))
    yield bytes(range(1, 256)), bytes(reversed(range(1, 256)))
    yield b"a" * 63, b"b" * 63
    yield b"abcdefg", b"gfedcba" * 300
    for n in (510, 511, 512, 749, 750, 1009, 1010, 1011, 1024):
        yield b"a" * 19, b"b" * n
    yield b"ab" * 505, b"ba" * 505
    yield b"a" * 1010, b"b" * 1010
    yield bytes(rng.choices(b"abc", k=1003)), bytes(rng.choices(b"abc", k=1009))


def compare_pairs(words, args, *, ordered_pairs):
    actual = run(*args, pairs=True).splitlines()
    expected = [(i, j) for i in range(len(words)) for j in range(len(words))
                if i < j or (ordered_pairs and i > j)]
    assert len(actual) == len(expected), (len(actual), len(expected))
    for (i, j), raw in zip(expected, actual):
        target = bit_distance(words[i], words[j])
        assert int(raw) == target, (i, j, raw, target)
    return len(expected)


def verify(corpus):
    checked = 0
    for a, b in cases():
        expected = distance(a, b)
        assert bit_distance(a, b) == expected
        ordered([a, b], expected)
        checked += 1
    words = [b"a", b"b", b"short", b"a", b"012345678", b"987654321", b"x" * 1011]
    values = [distance(a, b) for i, a in enumerate(words) for b in words[i + 1:]]
    ordered(words, min(values))
    ordered([b"x" * 65535, b"x" * 32], 65503)
    run(b"x" * 65536, b"x", invalid=True)
    compare_pairs(words, words, ordered_pairs=True)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "words"
        run(invalid=True)
        run(path, invalid=True)
        for invalid in (b"a\0b", b"x" * 65536, b"a\n" * 2049, b"x" * 1048577):
            path.write_bytes(invalid)
            run(path, invalid=True)
        for data in (b"", b"\n", b"a", b"a\n" * 2048):
            path.write_bytes(data)
            modern(path, 0)
        for ending in (b"", b"\n"):
            path.write_bytes(b"\n\n".join(words) + ending)
            modern(path, sum(values))
            compare_pairs(words, [path], ordered_pairs=False)
        path.write_bytes(b"x" * 65535 + b"\nx")
        modern(path, 65534)
        # The last lane and longest legal input in one unbalanced pair.
        path.write_bytes(b"x" * 65535 + b"\n" + b"x" * 32)
        modern(path, 65503)
        # Repeatedly swap wide and narrow scratch areas. Verify each distance
        # to catch stale state or offsets that aggregate-only tests could miss.
        rng = random.Random(0xD157)
        pool = bytes(x for x in range(1, 256) if x != 10)
        varied = [bytes(rng.choices(pool, k=size))
                  for size in (65, 7, 128, 8, 64, 31, 17, 32, 33, 1, 95, 96, 97, 1024)]
        varied.extend([varied[0], varied[2], varied[7]])
        path.write_bytes(b"\n".join(varied))
        compare_pairs(varied, [path], ordered_pairs=False)
        compare_pairs(varied, varied, ordered_pairs=True)
    print(f"passed {checked} individual pairs, mixed lists and input boundaries")
    if corpus != "-":
        root = Path(corpus)
        old = (root / "input.txt").read_bytes()
        new = root / "levenshtein-words.txt"
        assert hashlib.sha256(old).hexdigest() == "41052e433aec67a35420b3d2ad6d68a84d7527f3c3cd8426cc7fed9cb14efbeb"
        assert hashlib.sha256(new.read_bytes()).hexdigest() == "d56994d755a1c7f7e89a6a35994c58b448ea664e822fb8c81b30d7a7a34967cb"
        ordered(old.split(), 7)
        modern(new, 554324)
        legacy = compare_pairs(old.split(), old.split(), ordered_pairs=True)
        unique = compare_pairs(new.read_bytes().splitlines(), [new], ordered_pairs=False)
        assert (legacy, unique) == (7656, 2556)
        print(f"passed both pinned corpora and all {legacy + unique} individual distances")


if __name__ == "__main__":
    corpus_dir, *runner = sys.argv[1:]
    verify(corpus_dir)
