"""Check bytes and status against GNU tr, with pipes for both streams."""
import os
import random
import subprocess
import sys
import tempfile

os.environ["LC_ALL"] = "C"
command = sys.argv[1:]
sample = bytes(range(256))
checks = 0


def check(*args, data=sample):
    global checks
    expected = subprocess.run(["tr", *args], input=data, capture_output=True, timeout=10)
    actual = subprocess.run([*command, *args], input=data, capture_output=True, timeout=10)
    if (actual.returncode, actual.stdout) != (expected.returncode, expected.stdout):
        raise AssertionError((args, expected.returncode, expected.stdout[:300],
                              expected.stderr, actual.returncode, actual.stdout[:300], actual.stderr))
    if expected.returncode and not actual.stderr:
        raise AssertionError(("missing diagnostic", args))
    checks += 1


check("abc", "ABC", data=b"")
check("abc", "zyx", data=sample * 1153 + b"abc")
check("abc", "x")
check("abca", "1234")
check("abca", "123456")
check("-t", "abca", "12")
check("--truncate-set1", "a", "")
check("a", "-")
check("--", "-x", "ab")
check(b"\xff\x81", b"\x82\xf0")
check("", "")
check("", "x")
check("x", "")
check()
check("a")
check("a", "b", "c")
check("-q", "a", "b")
check("a-z", "A-Z", data=sample * 1025 + b"test!")
check("A-Z", "a-z", data=sample[::-1] * 100 + b"OIL")
check("a-zA-Z", "A-Za-z")
check("a-za", "A-Z!")
check("a-b-c", "0123")
check("z-a", "x")
check("x", "z-a")
check("a-", "-a")
check("--", "--0", "!")
check(r"a\-z", r"1-3")
check(r"a\055z", r"1-3")
check(r"\0-\377", r"\377")
check(r"\000-\177", r"\200-\377")
check(r"\000-\377", r"\377\0-\376")
check(r"\141-\172", r"\101-\132")
check(r"\a\b\f\n\r\t\v\\", r"0-7")
check(r"\400\777\17\72", "a-z")
check(r"\q\8\9", "abc")
check("\\", "x")
check("[a-z]", "[A-Z]")
for suffix in range(8):
    check("a-z", "A-Z", data=sample + b"abcdeyz"[:suffix])
    check("A-Z", "a-z", data=sample + b"ABCDEYZ"[:suffix])

# Enumerate every placement of dropped bytes in a word. Distinct
# survivors also detect shuffles that preserve the right output length.
words = bytes(48 + i if mask & (1 << i) else 65 + i
              for mask in range(256) for i in range(8))
for suffix in range(8):
    check("-d", "0-9", data=words + b"9a8b7c6"[:suffix])
check("-d", "0-9", data=(sample + b"0123456789") * 1501)
check("--delete", r"\000-\177", data=sample * 10)
check("-d", r"\177")
check("-d", r"\0-\377", data=sample * 65)
check("-d", r"\0")
check("-d", "0-9", data=b"0" * 262144 + b"kept")
check("-d", r"\0\377a-zb-g")
check("-d", "")
check("-d")
check("-d", "ab", "cd")
check("-cd", "0-9")
check("--delete", "--complement", r"\0\377")
check("-C", "aa", "xyz")
check("-ct", r"\0-\100", "123")
check("-c", r"\0-\377", "")
check("-c", "", "a")
check("-d", "--", "-+")
check("-dt", "aba")

runs = b"\0\0\0aaabbbxxxzzzaa\n\n\t\t\xff\xff\xff"
check("-s", "a-z", data=runs)
check("-s", r"\000-\377", data=runs)
check("-s", "a", "xyz", data=runs)
check("-s", "a-z", "A-Z", data=b"AaaaAAaabbBBbb")
check("-cs", "a", data=runs)
check("--complement", "--squeeze-repeats", "a", "x", data=runs)
check("-st", "a", "", data=runs)
check("-s", "", data=runs)
check("-ds", "", "a", data=runs)
check("-ds", "a", "", data=runs)
check("--squeeze-repeats", "--delete", "a", "b-z", data=runs)
check("-cds", "ab", "a", data=runs)
check("-s")
check("-ds", "a")
check("-s", r"\000", data=b"\0" * 400000 + b"X" + b"\0" * 65536)
check("-ds", "0-9", "a", data=b"a" + b"1" * 400000 + b"aZa")
check("-s", r"\t\n ", " ", data=b" \n\t" * 120000 + b" end ")

# Put the second byte of a run at each position in a 64-byte block.
# The long unselected runs also exercise overlapping block copies.
boundaries = b"".join(b"r" * (63 + i) + b"\0\0" + b"y" * (63 - i) for i in range(64))
check("-s", r"\0", data=boundaries + b"\0" * 130 + b"end")
check("-s", "ry", "xx", data=boundaries)
check("-s", r"\377", data=boundaries.replace(b"\0", b"\xff"))

# Every possible pattern of eight equal/different adjacent pairs.
# Switching between NUL and 255 also catches accidental signed bytes.
patterns = bytearray(b"\0" * 64)
for mask in range(256):
    for i in range(8):
        patterns.append(patterns[-1] ^ (0 if mask & (1 << i) else 255))
for suffix in (0, 1, 2, 3, 7, 31, 63, 64, 65):
    check("-s", r"\0\377", data=patterns + patterns[:suffix])
check("-s", r"[\0*4][\377*3]", data=patterns)
check("-s", r"\0\377a", data=patterns + b"aaabbb")
check("-cs", r"\001-\376", data=patterns)

for name in ("alnum", "alpha", "blank", "cntrl", "digit", "graph", "lower",
             "print", "punct", "space", "upper", "xdigit"):
    cls = f"[:{name}:]"
    check("-d", cls, data=sample * 3)
    check(cls, r"\000-\377")
    check("-s", cls, data=b"".join(bytes([c]) * 3 for c in sample))
check("[:lower:]", "[:upper:]", data=sample * 21)
check("[:upper:]", "[:lower:]")
check("[:lower:][:upper:]", "[:upper:][:lower:]")
check("[:lower:]", "[:lower:]")
check("a[:lower:]", "X[:upper:]")
check("[:upper:]a", "[:lower:]")
check("-t", "[:upper:]a", "[:lower:]")
check("[:alpha:]", "[:upper:]")
check("a-z", "[:upper:]")
check("a", "x[:upper:]")
check("a", "xx[:upper:]")
check("-ct", "a", "[:upper:]")
check("-c", "a", "[:upper:]x")
check("-c", "a", "[:upper:]")
check("", "[:lower:]")
check("[:digit:]", "[:digit:]")
check("[:lower:]", "A-Z")
check("[:digit:]", "0")
check("-cd", "[:digit:]")
check("-cs", "[:alpha:]", r"\n", data=b"a ,a.13b")
check("-c", "[:alpha:]", "xy")
check("-ct", "[:digit:]", "x")
check("-ds", "[:digit:]", "[:space:]", data=b"a  12 b")
check("-d", "[[:digit:]]")
check("-d", r"[:\144igit:]")
check("-d", r"\[:digit:]")
check("-d", r"[:digit:\]")
check("-d", "[:invalid:]")
check("-d", "[::]")
check("-d", "[:digit:")

for target in ("[x*]", "a[x*]b", "[x*]abcdef", "abc[x*]defghij", "a[x*0]b",
               "a[x*010]b", "a[x*7]b", "[x*+3]y", "[x* 3]y", "[:*2]x",
               "[=*2]x", "[]*2]x", "[**2]x", "[x*9b", "[x*]b[y*]c",
               "[x*08]", "[x*foo]", "[x*-2]", r"[\000*3]x", r"[a\*2]x",
               r"[a*\063]x", r"[a*2\]x", "[x*9999999999999999999999999]"):
    check("0-9", target)
check("[x*3]", "abc")
check("-d", "[x*0]")
check("-s", "[x*]")
check("-ds", "a", "[x*]")
check("-ds", "a", "[x*3]", data=runs)
check("-s", "a", "[x*]y", data=runs)
check("-s", "0-9", "[x*]", data=b"0123x45")
check("-t", "a-z", "A[B*]C")
check("-ct", "[:digit:]", "[x*]")
check("0-9[:lower:]", "[x*][:upper:]")
check("a[:lower:]", "[x*][:upper:]")
check("[:upper:]a", "[:lower:][x*]")
check("-d", "[=x=]")
check("-d", "[=*=]")
check("-d", "[===]")
check("-d", "[=xy=]")
check("-d", "[==]")
check("-d", "[=x]")
check("-d", r"[=\000=]")
check("-s", "[=x=]", data=runs)
check("-ds", "a", "[=x=]", data=runs)
check("[=x=]a-c", "0123")
check("x", "[=a=]")
check("-c", "[=x=]", "ab")
check("-d", "[x*1048576]")

# A regular file can fill the entire aligned input window. Include a
# short tail after two reads, and high bytes adjacent to ASCII matches.
with tempfile.TemporaryFile() as source:
    data = (words + words.lower()) * 64 + b"9a\xff0"
    source.write(data)
    source.seek(0)
    actual = subprocess.run([*command, "-d", "0-9"], stdin=source,
                            capture_output=True, check=True, timeout=10)
    assert actual.stdout == data.translate(None, b"0123456789")
    source.seek(0)
    actual = subprocess.run([*command, "a-z", "A-Z"], stdin=source,
                            capture_output=True, check=True, timeout=10)
    assert actual.stdout == data.upper()

# Make both read boundaries fall inside one run after deleting an
# entire middle block. The last block starts with a duplicate.
with tempfile.TemporaryFile() as source:
    source.write(b"b" * 131071 + b"a" + b"x" * 131072 + b"a" * 131072 + b"caa")
    source.seek(0)
    actual = subprocess.run([*command, "-ds", "x", "ab"], stdin=source,
                            capture_output=True, check=True, timeout=10)
    assert actual.stdout == b"baca"

# Combine independently valid, partially escaped and malformed tokens.
rng = random.Random(20261211)
tokens = ("a", "b", "x", "-", " ", r"\0", r"\400", r"\001", r"\\", r"\377",
          r"\-", r"\8", r"\r", r"\f", r"\0-\377", "0-9", "a-z", "A-Z",
          "[=a=]", "[x*5]", "[x*]", "[a*0]", "[a*01]", "[=*2]", "[=*=]",
          "[:upper:]", "[:lower:]", "[:print:]", "[:digit:]", "[:space:]",
          "[:alnum:]", "[:punct:]", "[:blank:]", "[:cntrl:]", "[:xdigit:]",
          "[:alpha:]", "[:graph:]", "[", "]", "[=", "[:", "[x*", "-", "a-")
for _ in range(int(os.environ.get("OTR_MIXED", "24"))):
    opt = rng.choice(("-s", "-t", "-c", "-ct", "-st", "-dt", "-cdt", "-cs",
                      "-cds", "-ds", "-d", "", "", ""))
    args = ([opt] if opt else []) + ["--", "".join(rng.choices(tokens, k=rng.randrange(1, 7)))]
    if ("d" in opt and "s" in opt) or ("d" not in opt and ("s" not in opt or rng.randrange(2))):
        args.append("".join(rng.choices(tokens, k=rng.randrange(1, 7))))
    check(*args, data=sample + runs)


def rejected(*args):
    result = subprocess.run([*command, *args], input=b"abc", capture_output=True, timeout=10)
    assert result.returncode == 1 and not result.stdout and b"1 MiB" in result.stderr, args


rejected("-d", "[a*1048577]")
rejected("a", "[a*1048576]b")
rejected("-d", r"\000-\377" * 4097)

help_result = subprocess.run([*command, "--help"], capture_output=True, check=True, timeout=10)
assert b"Usage: otr" in help_result.stdout
with open("/dev/full", "wb") as full:
    failure = subprocess.run([*command, "a", "b"], input=b"a", stdout=full,
                             stderr=subprocess.PIPE, timeout=10)
    assert failure.returncode == 1 and failure.stderr
directory = os.open(".", os.O_RDONLY)
try:
    failure = subprocess.run([*command, "a", "b"], stdin=directory, capture_output=True, timeout=10)
    assert failure.returncode == 1 and failure.stderr
finally:
    os.close(directory)
print(f"otr: {checks} GNU tr comparisons, full buffers, limits, help and I/O failures passed")
