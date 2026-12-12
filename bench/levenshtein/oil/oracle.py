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


def run(*args, invalid=False):
    p = subprocess.run([*runner, *args], capture_output=True, timeout=60)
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
        # Exercise every possible final lane in a partially filled band.
        for k in range(6):
            pool = b"abcd" if k % 2 else bytes(range(1, 256))
            a = bytes(rng.choices(pool, k=n))
            b = bytes(rng.choices(pool, k=n + k))
            yield (a, b) if k % 2 else (b, a)
    for n in (510, 511, 512, 749, 750, 1009, 1010, 1011, 1024):
        yield b"a" * 19, b"b" * n
    yield b"ab" * 505, b"ba" * 505
    yield b"a" * 1010, b"b" * 1010
    yield bytes(rng.choices(b"abc", k=1003)), bytes(rng.choices(b"abc", k=1009))


def verify(corpus):
    checked = 0
    for a, b in cases():
        ordered([a, b], distance(a, b))
        checked += 1
    words = [b"a", b"b", b"short", b"a", b"012345678", b"987654321", b"x" * 1011]
    values = [distance(a, b) for i, a in enumerate(words) for b in words[i + 1:]]
    ordered(words, min(values))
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
        path.write_bytes(b"x" * 65535 + b"\nx")
        modern(path, 65534)
    print(f"passed {checked} individual pairs, mixed lists and input boundaries")
    if corpus != "-":
        root = Path(corpus)
        old = (root / "input.txt").read_bytes()
        new = root / "levenshtein-words.txt"
        assert hashlib.sha256(old).hexdigest() == "41052e433aec67a35420b3d2ad6d68a84d7527f3c3cd8426cc7fed9cb14efbeb"
        assert hashlib.sha256(new.read_bytes()).hexdigest() == "d56994d755a1c7f7e89a6a35994c58b448ea664e822fb8c81b30d7a7a34967cb"
        ordered(old.split(), 7)
        modern(new, 554324)
        print("passed both pinned corpora")


if __name__ == "__main__":
    corpus_dir, *runner = sys.argv[1:]
    verify(corpus_dir)
