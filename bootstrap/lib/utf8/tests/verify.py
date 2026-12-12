"""Independently compare Oil output to Python's strict UTF-8 codec."""
from hashlib import sha256
import os
import platform
import random
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SEEDS = HERE.parents[1] / "seeds"


def check_program(folder, name, libraries, executions, source_dir="tests"):
    sources = [HERE / f"{lib}.oil" for lib in libraries]
    sources.append(HERE / source_dir / f"{name}.oil")
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    for target, var in (("x64", "QEMU_X86_64"), ("arm64", "QEMU_AARCH64")):
        if target != host and os.environ.get(var):
            runners[target] = [os.environ[var]]
    images = {}
    for machine, runner in runners.items():
        seed = [*runner, SEEDS / f"oil-linux-{machine}"]
        for target in ("x64", "arm64"):
            out = folder / f"{name}-{machine}-{target}"
            subprocess.run([*seed, "build", *sources, "-o", out,
                            "--target", "linux-" + target], timeout=30, check=True)
            image = out.read_bytes()
            assert images.setdefault(target, image) == image, (machine, target, name)
            if machine == target:
                for args, expected, stdin, status, stderr in executions:
                    got = subprocess.run([*runner, out, *args], input=stdin, capture_output=True, timeout=90)
                    if (got.returncode, got.stderr) != (status, stderr):
                        raise AssertionError((machine, name, got.returncode, got.stderr, status, stderr))
                    if isinstance(expected, str):
                        if sha256(got.stdout).hexdigest() != expected:
                            raise AssertionError((machine, name, "digest mismatch"))
                    elif got.stdout != expected:
                        mismatch = next((i for i, pair in enumerate(zip(got.stdout, expected))
                                         if pair[0] != pair[1]), min(len(expected), len(got.stdout)))
                        raise AssertionError((machine, name, mismatch,
                                              got.stdout[mismatch:mismatch+8], expected[mismatch:mismatch+8]))
                print(f"{name} verified on linux-{machine}")


def inputs():
    yield b""
    for value in range(256):
        yield bytes([value])
        for tail in range(256):
            yield bytes([value, tail])
    # Leading bytes over every possible second byte. Exercise all last
    # positions, valid prefixes, short spans and a second malformed scalar.
    prefix = "Aé雪🙂".encode()
    for leader in (0xc0, 0xc1, 0xc2, 0xdf, 0xe0, 0xe1, 0xed, 0xef,
                   0xf0, 0xf1, 0xf4, 0xf5):
        for value in range(256):
            for i in range(1, 4):
                buf = bytearray([leader, 0x90, 0x80, 0x80])
                buf[i] = value
                yield prefix + buf[:i+1]
                yield prefix + buf + b"\xff"
    # A valid multibyte prefix with every possible individual trailing byte.
    for start in (b"\xc2", b"\xe0\xa0", b"\xed\x9f", b"\xf0\x90\x80", b"\xf4\x8f\xbf"):
        for value in range(256):
            yield prefix + start + bytes([value])
    for size in range(128):
        yield b"x" * size
        yield b"\x00" * size
    rng = random.Random(0x3629)
    for _ in range(12000):
        yield prefix * rng.randrange(4) + rng.randbytes(rng.randrange(24))
        # Noncharacters, marks and a NUL are all valid Unicode scalars.
        yield "".join(chr(rng.choice((0, 32, 769, 0xfffe, 0x10ffff, 0xe000, 0x1f642)))
                      for _ in range(rng.randrange(20))).encode()


def validation_fixture(folder):
    records = bytearray()
    answers = bytearray()
    for raw in inputs():
        assert len(raw) <= 127
        records.append(len(raw))
        records.extend(raw)
        try:
            answers.append(len(raw.decode("utf-8", "strict")))
            answers.append(len(raw))
        except UnicodeDecodeError as error:
            answers.append(128 + error.start)
            partial = error.reason == "unexpected end of data"
            answers.append(error.start if partial else 128 + error.start)
    assert len(records) < 4190190
    path = folder / "validation.bin"
    path.write_bytes(records)
    return [path], answers


def position_fixture(folder):
    raw = bytearray()
    rng = random.Random(364)
    samples = ["", "\x00", "x" * 255, "e\u0301", "家族👨‍👩‍👦", "\u200fשלום",
               "Aé雪🙂", "A\x00é雪🙂", "a" * 253 + "ß", "🌙" * 63 + "雪"]
    alphabet = [chr(i) for i in (1, 127, 128, 255, 768, 2047, 2048, 0xd7ff, 0xe000,
                                 0xfeff, 0xffff, 0x10000, 0x10ffff)]
    for _ in range(200):
        samples.append("".join(rng.choices(alphabet, k=rng.randrange(19))))
    for text in samples:
        encoded = text.encode()
        raw.extend((len(encoded), len(text)))
        raw.extend(encoded)
        for i, char in enumerate(text):
            raw.append(len(text[:i].encode()))
            raw.extend(ord(char).to_bytes(3, "little"))
        raw.append(len(encoded))
    path = folder / "positions.bin"
    path.write_bytes(raw)
    return path, sum(1 + len(text.encode()) for text in samples)


def stream_cases():
    cases = []
    for prefix in (0, 1, 4093, 4094, 4095, 4096, 8191):
        for suffix in ("", "é", "雪", "🙂", "\x00🙂🚲"):
            text = "x" * prefix + suffix
            cases.append(([], f"{len(text)}\n".encode(), text.encode(), 0, b""))
        for suffix in (b"\xc0", b"\xe0\x80", b"\xed\xa0", b"\xf0\x90\x80", b"\xf4\x8f\xbf?"):
            text = b"x" * prefix + suffix
            cases.append(([], b"", text, 2, f"invalid UTF-8 at byte {prefix}\n".encode()))
    text = "a\0雪🙂" * 530000  # Larger than the cell workspace.
    cases.append(([], f"{len(text)}\n".encode(), text.encode(), 0, b""))
    return cases


def label_cases():
    cases = []
    for groups in [[], ["x"], ["e\u0301", "👩🏽‍💻", "z"], ["🇺🇳", "🇩🇪", "🇨🇦"],
                   ["家", "族", "👨‍👩‍👦"], ["👨‍👩‍👦"], ["a"] * 15 + ["e\u0301"], ["x"] * 4096]:
        text = "".join(groups)
        label = "\u3000 " + text + "\u00a0" if len(groups) < 4096 else text
        shown = b""
        for cluster in groups:
            if len(shown + cluster.encode()) > 16:
                break
            shown += cluster.encode()
        def unit(count, noun):
            return f"{count} {noun}" + ("s" if count != 1 else "")
        header = (f"{unit(len(groups), 'cluster')}, {unit(len(text.encode()), 'byte')}, "
                  f"showing {unit(len(shown), 'byte')}\n")
        cases.append(([label], header.encode() + shown + b"\n", b"", 0, b""))
    cases.extend([
        ([b"abc\x80"], b"", b"", 2, b"invalid UTF-8 at byte 3\n"),
        (["x" * 4097], b"", b"", 2, b"label exceeds 4096 bytes 4097\n"),
    ])
    return cases


LABEL = ["codec", "validate", "unicode/classify", "ranges", "unicode/grapheme_data", "grapheme", "caret"]
NAMES = ["alias", "unicode/category_names", "unicode/script_names"]
QUERIES = NAMES + ["unicode/technical", "unicode/category", "unicode/script", "unicode/extensions",
                   "unicode/query_names", "property"]
ALL = LABEL + QUERIES + ["identifier", "index", "word", "edit", "packed", "packed_scan", "repair", "utf16", "positions",
               "unicode/fold_data", "unicode/full_data", "casefold", "transform", "compare", "lines", "buffers", "transcode", "search",
               "pair", "distance", "delta", "batch", "stream"]


def grapheme_cases(folder):
    data = bytearray()
    cases = (HERE / "unicode/grapheme.hex").read_text().splitlines()
    assert len(cases) == 853
    for row in cases + ["", "0d0a 41cc81 00", "f09f87a6f09f87a7 f09f87a8f09f87a9 f09f87aa"]:
        groups = [bytes.fromhex(part) for part in row.split()]
        text = b"".join(groups)
        data.extend((len(text), len(groups)))
        data.extend(text)
        for part in groups:
            data.extend(b"\1" + bytes(len(part) - 1))
    path = folder / "graphemes.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def transform_cases(folder):
    samples = ["", "Fuß FUSS ẞ ß İ I ı ﬃ ς Σ", "雪\0ǅK👩🏽‍💻",
               "a" * 4095 + "İ" * 4000, "".join(chr(i) for i in range(0x380))]
    result = []
    for index, text in enumerate(samples):
        path = folder / f"fold-{index}.bin"
        path.write_bytes(text.encode())
        result.append(([path], text.casefold().encode(), b"", 0, b""))
    return result


def compare_cases(folder):
    rng = random.Random(179)
    data = bytearray()
    pairs = [("", ""), ("", "a"), ("A", "a\0"), ("é", "e\u0301"), ("İ", "i\u0307"),
             ("Straße", "STRASSE"), ("ς", "σ"), ("I", "ı"), ("ß", "s"), ("ﬃ", "ff"),
             ("a" * 250 + "ẞ", "A" * 250 + "ss")]
    for _ in range(1500):
        text = "".join(rng.choices("ABCẞßΩKΣςİ𐐨雪\0ﬃﬄſ", k=rng.randrange(30)))
        pairs.extend(((text, text.casefold()), (text, text.upper()), (text, text.casefold()[:-1])))
    for a, b in pairs:
        left, right = a.encode(), b.encode()
        data.extend((len(left), len(right), a.casefold() == b.casefold()))
        data.extend(left + right)
    path = folder / "compare.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def range_cases(folder):
    rng = random.Random(387)
    data = bytearray()
    spaces = "".join(chr(i) for i in [*range(9, 14), 32, 133, 160, 5760,
                                       *range(8192, 8203), 8232, 8233, 8239, 8287, 12288])
    # Python's default strip also considers U+001C..U+001F whitespace.
    marks = "\u001c\u001d\u001e\u001f\u200b\ufeff\x00"
    texts = ["", spaces, spaces + marks + spaces, " " * 255, " \0 ", "\t é \t雪 \t"]
    for c in spaces:
        texts += [c + "x" + c, c, c + marks + c]
    for _ in range(1000):
        texts.append("".join(rng.choices(spaces + marks + "🙂Aß", k=rng.randrange(64))))
    for text in texts:
        raw = text.encode()
        first = len(raw) - len(text.lstrip(spaces).encode())
        data.extend((len(raw), first, first + len(text.strip(spaces).encode())))
        data.extend(raw)
    path = folder / "ranges.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def name_cases(folder):
    data = bytearray()

    def key(name):
        k = 0
        for c in name:
            k = (k * 37 + ord(c)) & 65535
        return k

    for kind, group in enumerate(["category", "script"]):
        rows = (HERE / "unicode" / f"{group}.aliases").read_text().splitlines()
        seen = set()
        examples = [("", 0), ("  _-", 0), ("name", 0), ("雪", 0)]
        for row in rows:
            short, *aliases = row.split()
            code = int.from_bytes(short.encode(), "big")
            for name in [short] + aliases:
                lower = name.lower().replace("_", "")
                seen.add(lower)
                for spelling in (name, lower, name.swapcase(), "-\t" + lower.upper() + "_ ",
                                 " ".join(lower), "_" * (128 - len(lower)) + lower):
                    examples.append((spelling, code))
                examples.extend([(name + "!", 0), ("_" * (129 - len(lower)) + lower, 0)])
        # Deliberately collide with a real alias under the dispatch hash.
        hashes = {key(name) for name in seen}
        collision = next(probe for n in range(65536) if key(probe := f"no{n}") in hashes)
        examples.append((collision, 0))
        for spelling, expected in examples:
            raw = spelling.encode()
            data.extend((len(raw), kind))
            data.extend(expected.to_bytes(4, "big"))
            data.extend(raw)
    path = folder / "names.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def identifier_cases(folder):
    # Python follows XID_Start + XID_Continue for these stable samples
    # with one language-specific addition, an initial underscore.
    rng = random.Random(138)
    data = bytearray()
    samples = ["", "π_a", "_x", "9xx", "℘", "Σ\u0301", "é", "e\u0301",
               "a"*255, "雪_8.0", "a\0b", "𐐨𐐨", "x＿y", "☎", "a·b"]
    for _ in range(1500):
        samples.append("".join(rng.choices("abΩ℘𐐨雪\u0301ä९_ä\t🙂.\0²", k=rng.randrange(48))))
    for text in samples:
        raw = text.encode()
        end = 0
        if not text.startswith("_"):
            while end < len(text) and text[:end+1].isidentifier():
                end += 1
        data.extend((len(raw), len(text[:end].encode())))
        data.extend(raw)
    path = folder / "identifiers.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def find_cases(folder):
    valid = folder / "text.bin"
    text = "Aπ\0雪アーa\u0301🙂!"
    valid.write_bytes(text.encode())
    damaged = folder / "damaged.bin"
    damaged.write_bytes(b"A\xc2")
    large = folder / "large.bin"
    large.write_bytes(b"x" * (4194304 - 2) + "π".encode())
    oversize = folder / "oversize.bin"
    oversize.write_bytes(b"x" * 4194305)
    special = folder / "unassigned.bin"
    special.write_bytes("a\u0378".encode())
    cases = [
        (["gc", "Cs", special], b"", b"", 1, b""),
        (["sc", "Unknown", special], b"1\n", b"", 0, b""),
        (["scx", "Zzzz", special], b"1\n", b"", 0, b""),
        (["gc"], b"", b"", 2, b"expected KIND VALUE FILE, got arguments 1\n"),
        (["gc", "Lu", folder / "absent.bin"], b"", b"", 2, b"file read error 2\n"),
        (["gc", "Lu", damaged], b"", b"", 2, b"invalid UTF-8 at byte 1\n"),
        (["gc", "soup", valid], b"", b"", 2, b"invalid property argument 2\n"),
        (["invalid", "Lu", valid], b"", b"", 2, b"invalid property argument 1\n"),
        (["sc", "Greek", large], b"4194302\n", b"", 0, b""),
        (["sc", "Greek", oversize], b"", b"", 2, b"file read error 27\n"),
    ]
    for kind, value, selected in (
        ("", "M", "\u0301"), ("sc", "Hani", "雪"), ("scx", "Kana", "アー"),
        ("", "Greek", "π"), ("gc", "Control", "\0"), ("", "Emoji", "🙂"),
        ("XID_Start", "false", "\0\u0301🙂!"), ("", "Lu", "A"), ("sc", "Tibetan", ""),
    ):
        offsets = [len(text[:i].encode()) for i, c in enumerate(text) if c in selected]
        expected = "".join(f"{offset}\n" for offset in offsets).encode()
        cases.append(([kind, value, valid], expected, b"", 0 if offsets else 1, b""))
    return cases


def rg_cases(folder, oracle):
    """Optional native comparison on stable code points shared by both versions."""
    text = ("AaΣπь雪アーひ𐐨€£\x02\t_0٠¹Ⅳ⛄🙂![]()—“”\u200c\u200d\u200e\u0301\u20dd"
            "\u093e\u0903\u2028\u2029\u0378\ue000\u02b0\u01c5\uffff")
    path = folder / "native.txt"
    path.write_bytes(text.encode())
    # rg 16 omits the surrogate category and the Unknown script. The
    # checked-in UCD includes both. Exercise those in find_cases instead.
    categories = [row.split()[0] for row in (HERE / "unicode/category.aliases").read_text().splitlines()]
    categories.remove("Cs")
    cases = []
    for kind, values in (
        ("gc", categories),
        ("sc", "Greek Latin Cyrillic Hebrew Hiragana Katakana Common Inherited Han".split()),
        ("scx", "Grek Latn Cyrl Hebr Hira Kana Zyyy Zinh Hani".split()),
        ("", ("Alphabetic Uppercase Lowercase White_Space XID_Start XID_Continue Default_Ignorable_Code_Point "
              "Math Pattern_Syntax Pattern_White_Space Join_Control Emoji Extended_Pictographic").split()),
    ):
        for value in values:
            query = f"{kind}={value}" if kind else value
            native = subprocess.run([oracle, "--no-config", "--color", "never", "--only-matching",
                                     "--byte-offset", r"\p{" + query + "}"],
                                    input=text.encode(), capture_output=True, timeout=10)
            if native.returncode not in (0, 1) or native.stderr:
                raise AssertionError((query, native.returncode, native.stderr))
            expected = bytearray()
            for line in native.stdout.split(b"\n"):
                if line:
                    offset, _, match = line.partition(b":")
                    assert offset.isdigit() and len(match.decode()) == 1, (query, line)
                    expected.extend(offset + b"\n")
            cases.append(([kind, value, path], expected, b"", native.returncode, b""))
    return cases


def word_cases(folder):
    rng = random.Random(2402)
    data = bytearray()
    # Hand-labeled representatives include marks, connector punctuation,
    # join controls, supplementary letters, numbers and pictographs.
    word = "abcentΣ雪𐐨۹8_\u203f\u0301\u20dd\u200c\u200d"
    other = "!?\r\n \0😀🍎'²"
    texts = ["", word, other, "can't", "e\u0301", "👩\u200d💻", "a" * 255, " " * 255]
    for _ in range(250):
        texts.append("".join(rng.choices(word + other, k=rng.randrange(24))))
    for text in texts:
        raw = text.encode()
        table = bytearray([255]) * ((len(raw) + 1) * 3)
        for i in range(len(text) + 1):
            pos = len(text[:i].encode())
            first = last = i
            left = i > 0 and text[i - 1] in word
            right = i < len(text) and text[i] in word
            if right:
                while first and text[first - 1] in word:
                    first -= 1
                while last < len(text) and text[last] in word:
                    last += 1
            table[pos*3:pos*3+3] = bytes((left != right, len(text[:first].encode()), len(text[:last].encode())))
        data.append(len(raw))
        data.extend(raw + table)
    path = folder / "words.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def utf16_cases(folder):
    data = bytearray()
    rng = random.Random(888)
    samples = ["", "\0", "𐐨𐐨雪", "A🐈🥷🏽e\u0301", "a" * 250 + "🙂"]
    for _ in range(250):
        samples.append("".join(rng.choices("a雪🥷𐐨ßç⛄\u0301\x00", k=rng.randrange(31))))
    for text in samples:
        raw = text.encode()
        units = len(text.encode("utf-16-le")) // 2
        offsets = bytearray([255]) * (units + 1)
        for i in range(len(text) + 1):
            offsets[len(text[:i].encode("utf-16-le")) // 2] = len(text[:i].encode())
        data.extend((len(raw), units))
        data.extend(raw)
        data.extend(offsets)
    path = folder / "utf16.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def position_cases(folder):
    data = bytearray()
    rng = random.Random(844)
    samples = ["", "a\r\nb\nc\rd", "\r\r\n\n", "😀\r\n𐐨", "雪e\u0301\0", "a\u2028b"]
    for _ in range(96):
        samples.append("".join(rng.choices("a雪𐐨ß\r\n\t\0", k=rng.randrange(30))))
    for text in samples:
        raw = text.encode()
        data.append(len(raw))
        data.extend(raw)
        table = bytearray([255, 255]) * (len(raw) + 1)
        for i in range(len(text) + 1):
            if i and text[i-1:i+1] == "\r\n":
                continue
            rows = text[:i].replace("\r\n", "\n").replace("\r", "\n").split("\n")
            offset = len(text[:i].encode()) * 2
            table[offset] = len(rows) - 1
            table[offset + 1] = len(rows[-1].encode("utf-16-le")) // 2
        data.extend(table)
    path = folder / "lines.bin"
    path.write_bytes(data)
    return [([path], b"", b"", 0, b"")]


def main():
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        scalars = "".join(chr(c) for c in range(0x110000) if not 0xd800 <= c <= 0xdfff)
        check_program(folder, "codec", ["codec"], [([], scalars.encode(), b"", 0, b"")])
        print(f"Compared all {len(scalars):,} scalar encodings and round trips")
        sample = folder / "sample.bin"
        sample.write_bytes(("a雪🙂\0" * 1000).encode())
        broken = folder / "broken.bin"
        broken.write_bytes(b"text\xff")
        check_program(folder, "measure", ["codec", "validate"], [
            ([sample], b"4000\n" * 4, b"", 0, b""),
            ([broken], b"", b"", 2, b"invalid UTF-8 at byte 4\n"),
        ])
        args, answers = validation_fixture(folder)
        packed = ["codec", "validate", "packed", "packed_scan"]
        check_program(folder, "validation", packed, [(args, answers, b"", 0, b"")])
        repaired = b"".join(raw.decode(errors="replace").encode() for raw in inputs())
        check_program(folder, "repair", ["codec", "repair"], [(args, repaired, b"", 0, b"")])
        print(f"Checked scalar counts and first errors in {len(answers) // 2:,} spans")
        path, positions = position_fixture(folder)
        check_program(folder, "index", ["codec", "validate", "index"], [([path], b"", b"", 0, b"")])
        print(f"Checked conversion and navigation at {positions:,} byte positions")
        check_program(folder, "count", ["codec", "validate"], stream_cases(), "examples")
        cursors = [
            (["Aé雪🙂"], b"0 0 65\n1 1 233\n2 3 38634\n3 6 128578\n4 10 end\n", b"", 0, b""),
            ([""], b"0 0 end\n", b"", 0, b""),
            ([b"hi\xed\xa0"], b"", b"", 2, b"invalid UTF-8 at byte 2\n"),
            (["x" * 4097], b"", b"", 2, b"label exceeds 4096 bytes 4097\n"),
        ]
        check_program(folder, "cursor", ["codec", "validate"], cursors, "examples")
        check_program(folder, "label", LABEL, label_cases(), "examples")
        (folder / "all").mkdir()
        check_program(folder / "all", "label", ALL, label_cases(), "examples")
        check_program(folder, "grapheme", ["codec", "unicode/grapheme_data", "grapheme", "caret"],
                      grapheme_cases(folder))
        fold = (HERE / "unicode/fold.sha256").read_text().strip()
        check_program(folder, "fold", ["unicode/fold_data"], [([], fold, b"", 0, b"")])
        check_program(folder, "identifier", ["codec", "validate", "unicode/technical", "identifier"],
                      identifier_cases(folder))
        searches = find_cases(folder)
        if oracle := os.environ.get("UTF8_RG"):
            native = rg_cases(folder, oracle)
            searches.extend(native)
        check_program(folder, "find", ["codec", "validate", "unicode/classify"] + QUERIES,
                      searches, "examples")
        if oracle:
            print(f"Matched ripgrep offsets and exit statuses on {len(native)} Unicode queries")
        check_program(folder, "names", NAMES, name_cases(folder))
        check_program(folder, "property", ["unicode/classify"] + QUERIES, [([], b"", b"", 0, b"")])
        extensions = (HERE / "unicode/extensions.sha256").read_text().strip()
        check_program(folder, "extensions", ["unicode/script", "unicode/extensions"], [([], extensions, b"", 0, b"")])
        script = (HERE / "unicode/script.sha256").read_text().strip()
        check_program(folder, "script", ["unicode/script"], [([], script, b"", 0, b"")])
        category = (HERE / "unicode/category.sha256").read_text().strip()
        check_program(folder, "category", ["unicode/category"], [([], category, b"", 0, b"")])
        technical = (HERE / "unicode/technical.sha256").read_text().strip()
        check_program(folder, "technical", ["unicode/technical"], [([], technical, b"", 0, b"")])
        classes = (HERE / "unicode/classify.sha256").read_text().strip()
        check_program(folder, "classes", ["unicode/classify"], [([], classes, b"", 0, b"")])
        full = (HERE / "unicode/full.sha256").read_text().strip()
        folding = ["codec", "unicode/fold_data", "unicode/full_data", "casefold"]
        check_program(folder, "full", folding, [([], full, b"", 0, b"")])
        check_program(folder, "transform", folding + ["validate", "transform"], transform_cases(folder))
        check_program(folder, "compare", folding + ["validate", "compare"], compare_cases(folder))
        check_program(folder, "ranges", ["codec", "validate", "unicode/classify", "ranges"],
                      range_cases(folder))
        check_program(folder, "word", ["codec", "validate", "index", "unicode/classify", "ranges", "word"],
                      word_cases(folder))
        check_program(folder, "utf16", ["codec", "validate", "utf16"], utf16_cases(folder))
        check_program(folder, "packed", packed, [([], b"", b"", 0, b"")])
        check_program(folder, "positions", ["codec", "validate", "utf16", "positions"], position_cases(folder))
        check_program(folder, "edit", ["codec", "validate", "unicode/grapheme_data", "grapheme", "edit"],
                      grapheme_cases(folder))
        digest = (HERE / "unicode/grapheme.sha256").read_text().strip()
        check_program(folder, "properties", ["unicode/grapheme_data"], [([], digest, b"", 0, b"")])


if __name__ == "__main__":
    main()
