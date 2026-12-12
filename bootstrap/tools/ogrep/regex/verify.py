"""Compile and run the freestanding matcher on both Linux seeds."""

import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = HERE.parents[2] / "seeds"
ARCH = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
OTHER = "arm64" if ARCH == "x64" else "x64"
EMULATOR = os.environ.get("QEMU_AARCH64" if OTHER == "arm64" else "QEMU_X86_64")
CASES = [
    ("oil", "black oil", "6 3", ""),
    ("oil", "oil and oil", "8 3", "01"),
    ("oil", "OIL", "error 1", ""),
    ("oil", "Olive OIL", "6 3", "001"),
    ("-eabc", "abcd", "0 3", "2"),
    ("", "abc", "3 0", "03"),
    ("", "", "0 0", ""),
    ("abc", "abc", "error 1", "04"),
    ("oil", "a", "error 2", "4"),
    ("ab", "aab", "1 2", ""),
    ("油", "é油", "2 3", ""),
    ("a" * 8193, "", "error 2", ""),
    ("o.l", "one oil", "4 3", ""),
    ("^o.l$", "oil", "0 3", ""),
    ("^o.l$", "soil", "error 1", ""),
    ("^$", "", "0 0", ""),
    ("$", "abc", "3 0", ""),
    (r"^x\.y\$$", "x.y$", "0 4", ""),
    ("oil", "soil oil", "5 3", "0001"),
    ("oil", "soil oil", "error 1", "0002"),
    ("Oil", "oil", "0 3", "0012"),
    ("\\", "x", "error 2", ""),
    ("ab+c", "zabbbc", "1 5", ""),
    ("ab*c", "zacz", "1 2", ""),
    ("colou?r", "color", "0 5", ""),
    ("colou?r", "colour", "0 6", ""),
    ("ab.*c", "xabcycz", "1 5", ""),
    ("ab.*?c", "xabcycz", "1 3", ""),
    ("a+?a", "aaaa", "0 2", ""),
    ("ab??b", "abb", "0 2", ""),
    ("a*a", "aaaa", "0 4", ""),
    ("b*", "abc", "0 0", ""),
    ("a?b?c?", "abc", "0 3", ""),
    ("^ab*$", "abbb", "0 4", ""),
    ("*+", "xx", "error 2", ""),
    ("[a-z]+", "123abc", "3 3", ""),
    ("[A-Z]+", "abcD", "0 4", "001"),
    ("[0-9A-Fa-f]+", "0x12ab", "2 4", "02"),
    ("[^:]+", "::right", "2 5", ""),
    ("[]-]+", "]-]", "0 3", ""),
    (r"[\]\-]+", "--]", "0 3", ""),
    ("[a-z-]+", "a-b", "0 3", ""),
    ("[^a-z]+", "!A1", "0 1", "001"),
    ("[]", "", "error 2", ""),
    ("[", "x", "error 2", ""),
    ("[Z-A]", "Z", "error 2", ""),
    (r"\w+\s+\d+", "item 123", "0 8", ""),
    (r"\D+\d+", "A-123!", "0 5", ""),
    (r"^\S+$", "a b", "error 1", ""),
    (r"[\w.-]+", " /a-b.3", "2 5", ""),
    (r"[\D_]+", "99@_!", "2 3", ""),
    (r"[^\W]+", "-ab1!", "1 3", ""),
    (r"\t\S+", "a\tok", "1 3", ""),
    (r"\a\f\v", "\a\f\v", "0 3", ""),
    (r"\n", "x", "error 2", ""),
    (r"\d", "abc", "error 1", ""),
    (r"\1", "111", "error 2", ""),
    (r"[a-\w]", "z", "error 2", ""),
    ("(cat|dog)s?", "dogs!", "0 4", ""),
    ("(?:abc|xy)+", "0xyabcxy!", "1 7", ""),
    ("a|ab", "ab", "0 1", ""),
    ("ab|a", "ab", "0 2", ""),
    ("a|ab", "ab", "0 2", "0002"),
    ("a|ab", "ab", "0 2", "0001"),
    ("a|ab|abc|b", "abc", "0 1", ""),
    ("a|bc|bcde|de", "bcde", "0 2", ""),
    ("^a|b$", "cb", "1 1", ""),
    ("^(a|b)+c$", "ababc", "0 5", ""),
    ("((a|b)+x|abc)y", "abcy", "0 4", ""),
    ("(ab|a)b", "ab", "0 2", ""),
    ("(a?)*b", "aaaab", "0 5", ""),
    ("(a?)*b", "aaa", "error 1", ""),
    ("(|a)", "ab", "0 0", ""),
    ("(a|)", "xy", "0 0", ""),
    ("()a+", "aa", "0 2", ""),
    ("(a", "a", "error 2", ""),
    ("(a))", "a", "error 2", ""),
    ("(?=a)", "a", "error 2", ""),
    ("a{2}", "baa", "1 2", ""),
    ("a{0}", "abc", "0 0", ""),
    ("a{2,4}", "aabaaaa", "0 2", ""),
    ("a{2,4}a", "aaaa", "0 4", ""),
    ("a{2,4}?", "aaaa", "0 2", ""),
    ("a{0,}", "aaab", "0 3", ""),
    ("a{2,}", "baaaab", "1 4", ""),
    ("a{2,}?", "baaaab", "1 2", ""),
    ("a{ 2, 4 }", "baaab", "1 3", ""),
    (r"\d{4}-[A-Z]{2}", "id 2026-XZ", "3 7", ""),
    ("(ab|c){2,3}z", "xabcabz", "1 6", ""),
    ("(ab?){2,3}", "xaaba", "1 4", ""),
    ("(a{2}b){2}", "aabaab", "0 6", ""),
    ("a{3,2}", "aaa", "error 2", ""),
    ("a{,3}", "aaa", "error 2", ""),
    ("a{999999999999999}", "aaa", "error 2", ""),
    ("a{3", "aaa", "error 2", ""),
    ("(abcd){5000}", "", "error 2", ""),
    ("(" * 2048 + "z" + ")" * 2048, "z", "error 2", ""),
    ("a" * 8100 + "b{200}", "", "error 2", ""),
    ("a{8190}", "", "error 2", ""),
    ("(a{200}){100}", "aaa", "error 2", ""),
    ("(.?){" + "0" * 50 + "2}", "xy", "0 2", ""),
    ("a{0,8191}", "", "error 2", ""),
    ("[a-\\", "a", "error 2", ""),
    ("(a|b)+", "abba", "0 4", ""),
    (r"\boil\b", "soil oil!", "5 3", ""),
    (r"\Boil\B", "soils oil", "1 3", ""),
    (r"\<abc\>", "!abc+", "1 3", ""),
    (r"\b{start}ab\b{end}", "x abc ab-", "6 2", ""),
    (r"\b{start-half}\+\b{end-half}", "a+b +", "4 1", ""),
    (r"\b", "!", "error 1", ""),
    (r"\B", "!", "0 0", ""),
    (r"\A\d+\z", "123", "0 3", ""),
    (r"\Aabc", "abcabc", "error 1", "03"),
    (r"\bfoo", "foobar", "0 3", ""),
    (r"\b{unknown}", "x", "error 2", ""),
    ("^.$", "油", "0 3", ""),
    ("^.$", "🛢", "0 4", ""),
    ("^..$", "é字", "0 5", ""),
    ("é+", "xxééé", "2 6", ""),
    ("[α-ω]+", "λμ!", "0 4", ""),
    ("[^é]+", "é油💧", "2 7", ""),
    ("(?:油|🛢){2}", "--油🛢", "2 7", ""),
    (".", "é油", "2 3", "01"),
    (".", b"\xffa", "1 1", ""),
    ("[^a]", b"\xc0\x80a", "error 1", ""),
    ("..", b"\xed\xa0\x80xz", "3 2", ""),
    (".", b"\xf4\x90\x80\x80", "error 1", ""),
    (".", b"\xe2\x84", "error 1", ""),
    (b"\xff", "x", "error 2", ""),
    (r"\x41+", "aaaAA", "3 2", ""),
    (r"\u6cb9", "油", "0 3", ""),
    (r"\U0001f6e2", "🛢", "0 4", ""),
    (r"\x{1F6E2}+", "🛢🛢", "0 8", ""),
    (r"\u{41}\U{42}", "AB", "0 2", ""),
    (r"[\x41-\x5A]+", "abcXYZ", "3 3", ""),
    (r"[\x{03b1}-\u03c9]+", "xλμ", "1 4", ""),
    (r"\x", "x", "error 2", ""),
    (r"\xA", "x", "error 2", ""),
    (r"\x{10ffff}", "\U0010ffff", "0 4", ""),
    (r"\u{}", "", "error 2", ""),
    (r"\u{110000}", "", "error 2", ""),
    (r"\U0000D800", "", "error 2", ""),
    (r"\u00xy", "", "error 2", ""),
    (r"\x00", "", "error 2", ""),
    (r"\x0a", "", "error 2", ""),
    (r"\x{ffffff00000041}", "A", "error 2", ""),
    (".", "é油", "0 1", "00001"),
    (".", b"\xffa", "0 1", "00001"),
    (r"\xFF+", b"a\xff\xff", "1 2", "00001"),
    (r"[\x80-\xff]+", b"abc\x80\x90", "3 2", "00001"),
    ("[é]", "é", "error 2", "00001"),
    ("é+", "éé", "0 4", "00001"),
    ("[a-z]", "Éa", "2 1", "00001"),
    (r"\u{1F6E2}{2}", "🛢🛢", "0 8", "00001"),
    (r"\x{6CB9}+", "油油", "0 6", "00001"),
    ("[[:alnum:]]+", "¿a7!", "2 2", ""),
    ("[[:alpha:]_]+", "0A_b", "1 3", ""),
    ("[[:ascii:]]+", "é!?a", "2 3", ""),
    ("[[:blank:]]+", "a \tb", "1 2", ""),
    ("[[:cntrl:]]+", "A\x7f\x08", "1 2", ""),
    ("[[:digit:]]+", "4.2", "0 1", ""),
    ("[[:graph:]]+", " !ab", "1 3", ""),
    ("[[:lower:]]+", "Aa", "1 1", ""),
    ("[[:print:]]+", "\t abc ", "1 5", ""),
    ("[[:punct:]]+", "0-()=", "1 4", ""),
    ("[[:space:]]+", "a \t\f", "1 3", ""),
    ("[[:upper:]]+", "aA", "0 2", "001"),
    ("[[:word:]]+", " é_Z9", "3 3", ""),
    ("[[:xdigit:]]+", "x0afB", "1 4", ""),
    ("[[:^space:]]+", " abc ", "1 3", ""),
    ("[^[:digit:]]+", "123é", "3 2", ""),
    ("(?i)hello", "HELLO", "0 5", ""),
    ("(?i)foo(?-i)Bar", "FOOBAR fooBar", "7 6", ""),
    ("(?i:foo)Bar", "FooBar", "0 6", ""),
    ("(?i:foo)Bar", "FooBAR", "error 1", ""),
    ("(?i:a(?-i:b)c){2}", "AbCaBc", "error 1", ""),
    ("(?i:a(?-i:b)c){2}", "AbCabC", "0 6", ""),
    ("(?-i:[a-z]+)", "Aabc", "1 3", "001"),
    ("(?i:[a-z]{3})", "ZZZ", "0 3", ""),
    ("(?i:[[:upper:]])", "x", "0 1", ""),
    ("(?U)a+", "aaa", "0 1", ""),
    ("(?U)a+?", "aaa", "0 3", ""),
    ("(?U)a{2,3}", "aaa", "0 2", ""),
    ("(?U:a+)a+", "aaaa", "0 4", ""),
    ("(?is)a.b", "A\nB", "0 3", ""),
    ("(?ii)a", "a", "error 2", ""),
    ("(?-:a)", "a", "error 2", ""),
    ("(?q)a", "a", "error 2", ""),
    (r"(?P<key>\w+)=(?<number>\d+)", "id=12", "0 5", ""),
    ("(?<name>ab)+", "abab", "0 4", ""),
    ("(?<_k>a)(?<k.1>b)(?<k[2]>c)", "abc", "0 3", ""),
    ("(?<key>a)|(?P<key>b)", "a", "error 2", ""),
    ("(?<1name>a)", "a", "error 2", ""),
    ("(?<a-b>a)", "a", "error 2", ""),
    ("(?P<>a)", "a", "error 2", ""),
    ("(?<=a)b", "ab", "error 2", ""),
    ("(?<missing", "", "error 2", ""),
    (r"\b(?:[^ab]??|\x61{2}\d)*\b", "id=33", "0 0", ""),
    (r"(?:1{0,2}|[a-c]?a)*\b", "aaa", "0 0", ""),
    ("(|a)*", "a", "0 0", ""),
    ("(a|)*", "a", "0 1", ""),
    ("(a??)*", "abc", "0 0", ""),
    ("(a??)*b", "aab", "0 3", ""),
    ("urgent: signal [0-9]+", "xxup urgent: signal 123!", "5 18", ""),
    ("ab+", "a" * 257 + "bbb", "256 4", ""),
    ("ab+c", "aaab", "error 1", ""),
    ("(ab)c+", "0abc", "1 3", ""),
    ("a[0-9]+", "a-a-9a7", "5 2", ""),
    ("[z]|ab", "az", "1 1", ""),
    ("ab?|x", "x", "0 1", ""),
    ("a+b", "aaaab", "0 5", ""),
    ("abc.*", "äabc", "2 3", ""),
    ("(?i)abc", "ABC", "0 3", ""),
    ("^(a|aa)*b$", "a" * 4096, "error 1", ""),
    ("^(a|aa)*b$", "a" * 4096 + "b", "0 4097", ""),
    ("(a?)*x", "a" * 8192, "error 1", ""),
    ("((?:a|)*)*z", "a" * 1024 + "z", "0 1025", ""),
    ("(" * 1024 + "z" + ")" * 1024, "z", "0 1", ""),
    ("a(b+)c", "abbbc", "1 3", "000001"),
    ("a(b+)c", "abbbc", "0 5", "000000"),
    ("a(b)?c", "ac", "error 1", "000001"),
    ("a(b*)c", "ac", "1 0", "000001"),
    ("(x(1))|(y(2))", "y2", "1 1", "000004"),
    ("(x(1))|(y(2))", "y2", "error 1", "000002"),
    ("(a|b)+", "abba", "3 1", "000001"),
    ("(a|ab)c", "abc", "0 2", "000001"),
    ("(a(b)?)+", "aba", "1 1", "000002"),
    ("((?:xy|z){2})(.)", "zzx", "2 1", "000002"),
    ("(?P<key>[^=]+)=(?<num>\\d+)", "oil=123", "4 3", "000002"),
    (r"(?:x(\d+))|(?:y(\d+))", "x42;y99", "5 2", "030002"),
    ("(α|油){2}", "xα油", "3 3", "000001"),
    ("a(b)", "ab", "error 1", "000009"),
]


def runner(arch):
    if arch == ARCH:
        return []
    if not EMULATOR:
        raise SystemExit(f"Set QEMU_AARCH64 or QEMU_X86_64 to execute {arch}")
    return [EMULATOR]


def run(*cmd):
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=30).stdout


def build(root, compiler, target):
    binary = root / f"{compiler}-to-{target}"
    run(*runner(compiler), SEEDS / f"oil-linux-{compiler}", "build",
        HERE.parent / "regex.oil", HERE / "probe.oil", "-o", binary, "--target", f"linux-{target}")
    return binary


def verify():
    with tempfile.TemporaryDirectory() as tmp:
        for arch in (ARCH, OTHER):
            binary = build(Path(tmp), ARCH, arch)
            other = build(Path(tmp), OTHER, arch)
            assert binary.read_bytes() == other.read_bytes(), f"{arch} seed output differs"
            for i in range(0, len(CASES), 100):
                batch = CASES[i:i+100]
                args = [arg for pattern, text, _, options in batch for arg in (pattern, text, options)]
                lines = run(*runner(arch), binary, *args).decode().splitlines()
                assert len(lines) == len(batch), (arch, lines[:4])
                for case, actual in zip(batch, lines):
                    assert case[2] == actual, (arch, str(case)[:180], actual)
            print(f"{arch}: {len(CASES)} matches, identical compiler output")


if __name__ == "__main__":
    if "--oracle" in sys.argv[1:]:
        from oracle import generate

        CASES.extend(generate(int(os.environ.get("REGEX_PATTERNS", "125")),
                              int(os.environ.get("REGEX_SEED", "731"))))
    verify()
