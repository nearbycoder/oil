"""Compare the freestanding matcher with GNU awk under the C locale."""
import itertools
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FLAGS = ("--must-use", "--strict-borrows")
ORACLE = r"""
BEGIN {
    for (i=1;i<ARGC;i+=4) {
        n=ARGV[i+2]+0
        IGNORECASE=ARGV[i+3]+0
        if (match(substr(ARGV[i], n+1), ARGV[i+1], a)) {
            for (j=0;j<=32;j++) if (j in a) {
                start=n + a[j, "start"]-1
                printf "%d=%d,%d ", j, start, start+a[j, "length"]
            }
        }
        print ""
    }
    exit
}"""


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=30,
                          env=dict(os.environ, LC_ALL="C")).stdout


def differences(command, cases):
    args = [item if isinstance(item, bytes) else str(item) for case in cases for item in case]
    ref = run("gawk", "--", ORACLE, *args).splitlines()
    rows = run(*command, *args).splitlines()
    assert len(ref) == len(cases) == len(rows)
    for case, expected, line in zip(cases, ref, rows):
        pending, error, count, *spans = line.decode().split()
        assert error == "0", (case, line)
        assert not spans or len(spans) == int(count) + 1, (case, line)
        actual = {str(i): span for i, span in enumerate(spans) if span != "-"}
        wanted = dict(s.split("=") for s in expected.decode().split())
        if actual != wanted:
            yield case, actual, wanted


def compare(command, cases):
    for mismatch in differences(command, cases):
        raise AssertionError(mismatch)


def malformed(command):
    patterns = [
        "(", "(", "((", "[", "[]", "[z-a]", "[a-b-c]", "[[:nada:]]",
        "[[.ab.]]", "[[=aa=]]", "[a-[:digit:]]", "[\\", "\\",
        "*", "?", "+", "{2}", "x{2,1}", "x{2", "x{2,x}",
        "x{32768}", "x{1,,}", "x{2u}", "(?x)", "a|*", "[[:space:]",
    ]
    for pattern in patterns:
        result = subprocess.run(["gawk", "--", ORACLE, "x", pattern, "0", "0"],
                                capture_output=True, timeout=10,
                                env=dict(os.environ, LC_ALL="C"))
        assert result.returncode == 2, (pattern, result)
    # Failed compiles cannot reuse a previous success or leave capture
    # offsets visible. Repeat a failure and recover in the same process.
    args = [x for p in ["(x)", *patterns, "(x)"] for x in ("x", p, "0", "0")]
    lines = run(*command, *args).splitlines()
    assert lines[0] == lines[-1] == b"0 0 1 0,1 0,1"
    for pattern, line in zip(patterns, lines[1:-1], strict=True):
        assert line == b"0 2 0", (pattern, line)
    return len(patterns)


def shortest(command):
    # GNU awk added shortest matches after POSIX ERE. Older versions
    # compile these patterns with different semantics.
    cases = [
        ("aaab", "a+?", 0, 0), ("aaab", "a*?", 0, 0),
        ("aaab", "a??", 0, 0), ("aaab", "a{1,2}?", 0, 0),
        ("aaab", "a{1,}?", 0, 0), ("aaab", "a{2}?", 0, 0),
        ("aaa", "(a+?)(a+?)", 0, 0), ("aaa", "(a*?)(a*)", 0, 0),
        ("aaab", "(a+?b?)+", 0, 0), ("aaab", "(a*?)b", 0, 0),
        ("aaab", "(a|aa)+?", 0, 0), ("aaab", "(aa|a)+?", 0, 0),
        ("aaab", "a+?|aa", 0, 0), ("aaab", "a+?|a+?", 0, 0),
        ("aaab", "a+?b|aa", 0, 0), ("aaab", "a*?|a+", 0, 0),
        ("aaa", "a*?(a+)", 0, 0), ("aaa", "(a*)??", 0, 0),
        ("xx,name,body", "(.*?),(.*?)", 0, 0),
        ("<a> b <c>", "<.+?>", 0, 0), ("<a> b <c>", "<.+?>", 3, 0),
    ]
    if run("gawk", "--", ORACLE, "aaa", "a+?", "0", "0").strip() == b"0=0,1":
        compare(command, cases)
        return len(cases)
    assert run(*command, "aaa", "a+?", "0", "0").split()[3:] == [b"0,1"]
    return 0


def streaming(command):
    # Partial and extendable separators versus complete, unambiguous matches.
    table = [
        ("abc", "bc", 0), ("ab", "bc", 1), ("ab", "abc", 1),
        ("xy", "abc", 0), ("aaaab", "aaabc", 1), ("aaaabc", "aaabc", 0),
        ("a", "a|ab", 1), ("ab", "a|ab", 0), ("a", "a+", 1),
        ("ab", "a+", 0), ("abc", "c$", 1), ("abc", "$", 1),
        ("ab", "ab|abc", 1), ("ab", "a|b+", 0), ("a", "ab|$", 1),
        ("abcd", "abcde|b", 1), ("abcdf", "abcde|b", 0),
        ("", "abc", 0), ("", "", 0), ("", "^$", 1),
        ("abc", "[a-z]+", 1), ("abc!", "[a-z]+", 0), ("!", "[a-z]+", 0),
        (",", "[, ]", 0), (",", "[, ]+", 1), ("xy", ".+", 1),
        ("", "[a-z]+", 0), ("a", "a{1,}", 1), ("x", "[x]", 0),
        ("ER", "^ERROR", 1), ("xER", "^ERROR", 0), ("ERROR", "^ERROR", 0),
        ("ERROR", "^(ERR|ERROR)$", 1), ("xER", "^WARN|ERROR", 1),
        ("xxE", "^WARN|ERROR", 1), ("xxEx", "^WARN|ERROR", 0),
        ("AB", "^AB|ABC", 1), ("xxAB", "^ABC|AB", 0),
        ("xxAB", "ABC|B", 1), ("xxABC", "ABC|B", 0),
        ("xxA", "AB|AC", 1), ("xxAB", "AB|AC", 0), ("xxABC", "AB|ABCD", 1),
        ("xxA", "(AB|AC)", 1), ("xxAD", "(AB|AC)", 0), ("xxAB", "(AB|ABCD)", 1),
        ("xxC", "A?[BC]D", 1), ("xxCD", "A?[BC]D", 0), ("xxAD", "[AC]B", 0),
        ("xx", r"(\y)abc", 1), ("xx", "($)abc", 1), ("xx", "(a?|b)c$", 0),
    ]
    # Exercise the first search and the same pattern after cache reuse.
    args = [x for text, pattern, _ in table for x in (text, pattern, "0", "0") * 2]
    lines = run(*command, *args).splitlines()
    assert lines[::2] == lines[1::2]
    for case, line in zip(table, lines[::2], strict=True):
        assert line.split()[:2] == [str(case[2]).encode(), b"0"], (case, line)


def filtered_starts():
    # Force early misses, competing second bytes, backward edges through
    # empty groups, and a viable start inside a previous partial match.
    patterns = ["^(ab|cd)|de", "(ab|ac|a)", "(aab|abc)", "ab|[ac]d",
                "([ab]?)*cd", "(a|b){0,2}cd", "a{0}bc", "a?bc|ab",
                "([A-C]b|cd)", "[^ab]c", "([a-b]c|ab)d", "(ab|)cd",
                "(a|b).", "(ab|$)", r"(\y)ab", "(a?)*", b"(\xff.|[a-c]b)"]
    texts = [b"", b"!", b"abc", b"cd", b"zzaabc", b"xxAC", b"zABcd", b"xxad",
             b"xxcd", b"zzbc", b"aacde", b"x ab", b"z\xffb", b"." * 300 + b"ABcd"]
    return [(text, pattern, 0, mode)
            for pattern in patterns for mode in [0, 1] for text in texts]


def binary_words():
    return ["".join(w) for n in range(5) for w in itertools.product("ab", repeat=n)]


def repetition_matrix(command):
    atoms = ["a", "b", "[ab]", "[^b]", "[[:alpha:]]", ".", "(a|b)", "(ab|ba)",
             "(a(b)?)", "(a|aa)", "([ab]{2})", "(a|)"]
    quantifiers = ["", "?", "+", "*", "{1,2}", "{2}", "{1,}"]
    words = binary_words()
    count = 0
    for atom in atoms:
        batch = [(word, f"({atom}){q}{right}", 0, 0)
                 for q in quantifiers for right in ["$", "b", "(a?)"] for word in words]
        compare(command, batch)
        count += len(batch)
    return count


def simple_runs():
    words = ["", "a", "AaAa", ",,a,", "x     y", "\n. X.!\t", "0.1+2", "z_3.z"]
    atoms = [".", "[x]", "[^x]", "[, ]", "[[:digit:]]", r"\.", r"\w", r"\S", "a"]
    return [(word, atom + q, offset, fold)
            for word in words for atom in atoms for q in ["", "+", "{1,}"]
            for offset in range(min(len(word) + 1, 3)) for fold in [0, 1]]


CLASSES = "alnum alpha blank cntrl digit graph lower print punct space upper xdigit".split()


def class_members(command):
    # argv can carry all bytes except NUL, which bounds.oil covers.
    for name in CLASSES:
        for ignore in [0, 1]:
            compare(command, [(bytes([c]), f"[[:{name}:]]", 0, ignore)
                              for c in range(1, 256)])
    return len(CLASSES) * 2 * 255


def cases():
    alphabet = "".join(map(chr, range(1, 128)))
    named = [(alphabet, f"[[:{name}:]]+", 0, 0) for name in CLASSES]
    return named + [
        ("banana", "an", 0, 0), ("banana", "an", 2, 0),
        ("banana", "ba", 1, 0), ("banana", "na", 0, 0),
        ("abc", "abcd", 0, 0), ("", "", 0, 0), ("xyz", "", 3, 0),
        ("a B", "A b", 0, 1), ("a B", "A b", 0, 0),
        ("油ab", "ab", 0, 0), ("x-y", "-", 0, 0),
        ("abc", "^abc$", 0, 0), ("xabc", "^abc", 0, 0),
        ("xabc", "a.c", 0, 0), ("abc", ".$", 0, 0), ("abc", "$", 0, 0),
        ("", "^$", 0, 0), ("a\nb", "a.b", 0, 0), ("a\nb", "a$", 0, 0),
        ("a.b", r"\.", 0, 0), (r"a\b", r"\\", 0, 0), ("a$", r"\$", 0, 0),
        ("aBc", "A.c", 0, 1), ("x^", r"\^$", 0, 0), ("abc", "b.c", 0, 0),
        ("aa", "a|aa", 0, 0), ("abc", "bc|a", 0, 0), ("bbb", "a|bb|b", 0, 0),
        ("aa", "(a|aa)", 0, 0), ("abc", "^(a(b))(c)$", 0, 0),
        ("aaa", "a(b)|a(a)", 0, 0), ("ac", "a(b|)c", 0, 0),
        ("ab", "a()b", 0, 0), ("", "()", 0, 0), ("", "a|", 0, 0),
        ("x)", ")", 0, 0), ("xy", "(.)|(x)(y)", 0, 0), ("b", "(a|(b))", 0, 0),
        ("abbbbc", "ab+c", 0, 0), ("ac", "ab?c", 0, 0), ("bb", "a*", 0, 0),
        ("xabcabcz", "(abc)+", 0, 0), ("aaad", "(a|d)*", 0, 0),
        ("ababba", "(a(b)?)+", 0, 0), ("aac", "a*ab", 0, 0),
        ("abc", "^.*$", 0, 0), ("aaa", "(a?)*", 0, 0),
        ("", "(a?)*", 0, 0), ("aa", "(a*)+", 0, 0), ("b", "a?(b)+", 0, 0),
        ("a", "(ab)?a", 0, 0), ("abab", "(ab|a)+b", 0, 0),
        ("baba", "(a|b)(a|b)*", 0, 0), ("xxy", "x*y", 1, 0),
        ("a" * 3000, "(a|aa)*b", 0, 0), ("aa", "(aa|a)*", 0, 0),
        ("aZZ12c3", "([A-Z]+)([0-9]+)", 0, 0),
        ("-]aa", "[]a-]+", 0, 0), ("cBAZ", "[^a-c]+", 0, 1),
        ("abc-012", "[-a-c]+", 0, 0), ("a [x]", "[[]x[]]", 0, 0),
        ("?/01234", "[--0]+", 0, 0), ("123", "[^0-9]", 0, 0),
        ("\ny", "[^x]", 0, 0), ("aaAAa", "[A]+", 0, 1),
        ("AazZ", "[a-z]+", 0, 0), ("x-]", r"[\-\]]+", 0, 0),
        ("a9_2", "[[:alpha:]_][[:digit:]_]+", 0, 0),
        ("abA", "[[:upper:]]+", 0, 1), ("9 oil", "[^[:space:][:digit:]]+", 0, 0),
        ("k-o", "[[:alpha:]-]+", 0, 0), ("by", "[[=y=]]", 0, 0),
        ("cyz", "[[.x.]-[.z.]]+", 0, 0),
        ("aaa", "a{2}", 0, 0), ("aaa", "a{0}", 0, 0), ("aaa", "a{0,}", 0, 0),
        ("aaab", "(a){1,2}b", 0, 0), ("b", "(a){0,2}b", 0, 0),
        ("ababc", "((a)b){2}c", 0, 0), ("abbb", "(a|b){2,}", 0, 0),
        ("abc123", "([[:digit:]]{2,3})$", 0, 0), ("aaa", "^a{4}$", 0, 0),
        ("xy", "x{0,1}y", 0, 0), ("ab", "a{0001}b", 0, 0),
        ("{,2}", "{,2}", 0, 0), ("abc{t}", "c{t}", 0, 0),
        ("aabbcc", "([a-c]{2}){3}", 0, 0), ("aaaa", "a{2}{2}", 0, 0),
        ("aa", r"\x61+", 0, 0), ("aaa", r"a\x2a", 0, 0),
        ("xyBA", r"\102\x41", 0, 0), ("xA1", r"\x411", 0, 0),
        ("XBC", r"[\x41-\x43]+", 0, 0), ("A", r"\u00000041", 0, 0),
        ("\t \n", r"[\t\n]+", 0, 0), ("x\b", r"\b", 0, 0),
        ("\a\b\t\n\v\f\r", r"\a\b\t\n\v\f\r", 0, 0),
        (r"\n", r"\\n", 0, 0), ("", r"\000", 0, 0), ("x", r"\x", 0, 0),
        ("one_two3;", r"\w+", 0, 0), ("\nXY", r"\W+", 0, 0),
        ("x\r\t\ny", r"\s+", 0, 0), (" x:! ", r"\S+", 0, 0),
        ("here where", r"\yhere\y", 0, 0), ("them the", r"\<the\>", 0, 0),
        ("aB", r"\B.", 0, 0), ("!", r"\B", 0, 0), ("", r"\B", 0, 0),
        ("_", r"\>", 0, 0), ("@a", r"\<", 0, 0), ("a1d", r"\d", 0, 0),
        ("a-w", r"[\w]", 0, 0), ("abc", "\\\x60abc\\'", 0, 0),
        ("1x x1", r"\yx", 0, 0), (" ab_cd ", r"\<(\w+)\>", 0, 0),
        ("aa", "(a|aa)*", 0, 0), ("aaa", "(a|aa)*", 0, 0),
        ("aa", "(a|aa)+", 0, 0), ("aa", "(a|aa)(a?)", 0, 0),
        ("aaa", "(a|aa)(a*)", 0, 0), ("aa", "(a|a+)(a?)", 0, 0),
        ("aba", "(a|ab)*(b?)", 0, 0), ("ab", "((a)|(ab))+", 0, 0),
        ("aaaa", "((a|aa)+)(a*)", 0, 0), ("a", "((a)|a)", 0, 0),
        ("a", "(a|(a))", 0, 0), ("aaa", "(a|aa){1,2}", 0, 0),
        ("", "(a*){0,2}", 0, 0), ("a", "(a*){0,2}", 0, 0),
        ("a", "(a*){1,2}", 0, 0), ("a", "(a*){2}", 0, 0),
        ("a", "(a?){1,2}", 0, 0), ("aa", "(a?){1,3}", 0, 0),
        ("ba", "(b?){1,3}a", 0, 0), ("aa", "((a*)b?){1,2}", 0, 0),
        ("a", "(a|){1,3}", 0, 0), ("aa", "(a|){1,3}", 0, 0),
    ]


def verify(after_tests=None):
    arch = {"aarch64": "arm64", "x86_64": "x64"}[platform.machine()]
    runners = {arch: []}
    if arch == "x64" and os.environ.get("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    if arch == "arm64" and os.environ.get("QEMU_X86_64"):
        runners["x64"] = [os.environ["QEMU_X86_64"]]
    with tempfile.TemporaryDirectory() as temp:
        for host in runners:
            shutil.copy2(ROOT / "seeds" / f"oil-linux-{host}", temp)
        for src in [HERE.parent / "regex.oil", HERE / "driver.oil", HERE / "bounds.oil"]:
            shutil.copy2(src, temp)
        path = Path(temp)
        for host, runner in runners.items():
            seed = path / f"oil-linux-{host}"
            binary = path / host
            run(*runner, seed, "build", *FLAGS, path / "regex.oil", path / "driver.oil", "-o", binary)
            if host != arch:
                cross = path / f"cross-{host}"
                run(path / f"oil-linux-{arch}", "build", *FLAGS, path / "regex.oil",
                    path / "driver.oil", "-o", cross, "--target", f"linux-{host}")
                assert cross.read_bytes() == binary.read_bytes(), "cross-build output differs"
            bounds = path / f"{host}-bounds"
            run(*runner, seed, "build", *FLAGS, path / "regex.oil", path / "bounds.oil", "-o", bounds)
            assert run(*runner, bounds) == b""
            compare([*runner, binary], cases())
            compare([*runner, binary], simple_runs())
            compare([*runner, binary], filtered_starts())
            streaming([*runner, binary])
            count = len(cases()) + len(simple_runs()) + len(filtered_starts()) + shortest([*runner, binary])
            count += class_members([*runner, binary])
            count += repetition_matrix([*runner, binary])
            errors = malformed([*runner, binary])
            print(f"{count} matches and {errors} invalid patterns checked against GNU awk on Linux {host}")
            if after_tests:
                after_tests([*runner, binary])


if __name__ == "__main__":
    verify()
