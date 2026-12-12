"""Byte-compare the freestanding regex streams with native jq (including errors)."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
BOOTSTRAP = HERE.parents[1]
DRIVER = r"""
fn jr_arg(entry: u64) -> u64 needs { native } {
    if entry == 0 { 0 } else { j_get(entry, 1) }
}

// A reduced work budget exercises graceful failure without making the
// test bench depend on wall-clock speed. Temporary frames must be freed.
fn jr_guard_test() -> unit needs { native } {
    let mark = cell(4);
    j_set(12240, 0);
    j_set(12249, 1024);
    jr_flags(0, false);
    let root = jr_compile(j_text("(a|aa)+[b]"));
    jr_subject(j_text("aaaaaaaaaaaaaaaaaaaaa"));
    jr_bounds(root);
    let before = cell(4);
    let hit = jr_find(root, 0);
    j_require(!hit && cell(12240) != 0 && cell(4) == before, "regex work bound");
    j_set(4, mark)
}

fn main() -> unit needs { native, stdin, stdout } {
    j_init();
    jr_guard_test();
    j_input(true, 0);
    j_set(8, 2);
    while j_nonspace() != 256 {
        let row = j_read(49152);
        let name = j_get(row, 1);
        let subject = cell(name);
        let pattern = cell(subject);
        let second = cell(pattern);
        let flags = if second == 0 { 0 } else { cell(second) };
        let filter = j_get(jr_arg(name), 1);
        let result = if j_is(filter, "plan_sub") || j_is(filter, "plan_gsub") {
            let call = j_text(if j_is(filter, "plan_gsub") { "gsub" } else { "sub" });
            jr_replacement_plan(call, jr_arg(subject), jr_arg(pattern), jr_arg(second))
        } else {
            jr_filter(filter, jr_arg(subject), jr_arg(pattern), jr_arg(second), jr_arg(flags))
        };
        if result == 0 {
            j_fixed("\"!\"\n")
        } else {
            j_json(result);
            j_emit(10)
        }
    };
    j_flush()
}
"""


def cases():
    basic = [
        ("oil", "oi"), ("oil", "Oil"), ("Oil", "oil", "i"), ("", "^$"),
        ("a\nb", "^b"), ("a\nb", "a$"), ("a\n", "a$"), ("a\nb", "a.b", "m"),
        ("a\nb", "a.b", "s"), ("a\nb", "a.b", "p"), ("a\nb", r"\Aa.b\z", "mp"),
        ("ab", "a # comment\n b", "x"), ("a b", r"a\ b", "x"),
        ("a.b?", r"\.\w\?"), ("a\x00b", "\x00"), ("a\x00b", r"\x00"),
        ("~!\n\t\b", r"\x7e!\n\t[\b]"), ("λ字🪔", "字."), ("àÖ", "ö", "i"),
        ("λβπ", "[Α-Ω]+", "i"), ("a🪔b", "a.b"), ("東京", r"^\w+$"),
        ("one two three", r"\btwo\b"), ("twoletters", r"\Bwo\B"),
        ("12_45abc", r"\D+"), (" 123", r"\S+"), ("!&x", r"\W+"), ("ff zz", r"\h+"),
        ("acb", "[a-z]+"), ("a-z_#", "[^a-z]+"), ("-a]", "[]a-]+"),
        ("x0A1", r"[\dA-C]+"), ("αβγ", "[β-γ]+"), ("x,y;z", "[,;]"),
        ("a \u00a0\tb", r"\s+"), ("a\nb\n", r"\Z"), ("aaab", "a+ab"),
        ("ababab", "(ab)+"), ("abab", "(?:ab)+ab"), ("abab", "(ab){1,2}?"),
        ("abbb", "a(b*)"), ("aabc", "a{2}b?"), ("aaab", "a{2,}"),
        ("aaa", "a{1,2}"), ("baaa", "a+?"), ("baaac", "a+?c"),
        ("a,b,c", "a.*,"), ("a,b,c", "a.*?,"), ("aaa", "a*?a"),
        ("foobar", "foo|foobar"), ("foobar", "foo|foobar", "l"), ("a bbbb", "a|b+", "l"),
        ("ab", "(a|ab)c|ab"), ("ab", "((a)b|a)c|ab"), ("abcd", "(?:abc|a|ab)cd"),
        ("ab", "((ab)|a)b"), ("aba", "(a|b)+"), ("aaa", "(a?)*"),
        ("aba", "((a)|(b))+"), ("ab", "(?<left>a)(b)"), ("ab", "(?'named'ab)"),
        ("ab b", "(?<x>a)?b"), ("a", "(?<x>a)(?<y>b)?"), ("abc", "(?<x>a)(?<x>b)"),
        ("aaa", "(a|aa)*b"), ("1122 abc", r"(?<digits>\d{4})\s+(?<name>\w+)"),
        ("🪔猫a", "(?<lamp>🪔)(?<pet>猫)(.)"), ("a\x00b", "(.)(.)(.)"),
        ("", ""), ("abc", ""), ("ba", "a*"), ("abc", "a*", "n"),
        ("ab", "^|$"), ("bb", "a?|b", "n"), ("", "a+", None),
    ]
    basic += [
        ("cat cat dog", r"(\w+) \1"), ("aabb", r"([ab])\1"), ("ab", r"(a)\1"),
        ("bookkeeper", r"([a-z])\1"), ("oil:oil", r"(?<key>\w+):\k<key>"),
        ("a=A", r"(?<name>[a-z])=\k'name'", "i"), ("猫猫", r"(.)\1"),
        ("abcab", r"(?<a>a)(b)c\1\2"), ("aba", r"(a)(b)\k<1>"),
        ("a--", r"(a)?-\1"), ("abcabcabc", r"(abc)\1+"),
        ("abcabc", r"((abc)|a)\1"), ("abc", r"\G."), ("ab-cd", r"\G\w", "g"),
        ("abab", r"(ab|a)\1"), ("aba", r"(a|ab)\1|aba"),
        ("bad", r"\1"), ("bad", r"(a)\2"), ("bad", r"\k<unknown>"),
    ]
    basic += [
        ("foo bar", "foo(?= bar)"), ("foo", "foo(?= bar)"), ("foo", "foo(?! bar)"),
        ("foobar", "foo(?!bar)"), ("foobar", "(?<=foo)bar"), ("foobar", "(?<!foo)bar"),
        ("bar", "(?<!foo)bar"), ("abcb", "(?<!a)b"), ("abab", "(?<=a)b"),
        ("ababc", "(?<=ab{1})c"), ("abc123", r"(?<=[a-z]{3})\d+"),
        ("a12b", r"(?<=([0-9]{2}))b"), ("🌅猫猫", "(?<=🌅)猫"),
        ("aabc", "a(?=ab|ac)"), ("abc", "a(?!(b)c)"), ("abc", "(?=(ab))a"),
        ("foo:32", r"(?=(?<word>\w+):)\w+"), ("xyz", "(?!x|y)."),
        ("aab", "(?>a+)ab"), ("aab", "(?>a|aa)b"), ("aab", "(?>aa|a)b"),
        ("abc", "a(?=b)c|ab"), ("abc", "a(?!b)c|ab"), ("123abc", r"\d+(?=[a-z])"),
        ("abcd", "(?=(..))"), ("aaa", "(?=(aa))"), ("abc", "(?=.(?<x>.))", "g"),
        ("abc", "(?<=([ab]))", "g"), ("abc", "(?=(?<x>b)?)", "g"),
    ]
    basic += [
        ("oil OIL", "(?i)oil"), ("Oil", "(?i:O)IL"), ("Oil", "(?i:O)il"),
        ("ABab", "(?i)a(?-i:b)"), ("AbC", "(?i)(a)(?-i)(b)(?i:c)"),
        ("ABab", "(?i:ab)|cd"), ("ABC", "(?i:a(?-i:B))C"),
        ("aa", "(?x) a # note\n a"), ("a b", "(?x:a) b"), ("Oil", "(?#hello)O"),
        ("x\nA\na\n", "(?im)^a"), ("x\nA\na\n", "(?m)$"), ("x\nA\na\n", "(?m)^"),
        ("a\nb", "(?s)a.b"), ("a\nb", "(?m)a.b"), ("a\nb", "(?-s)a.b", "m"),
        ("aa", "a++a"), ("aa", "a?+a"), ("aaa", "a{1,2}+a"),
        ("aab", "(a|aa)++a"), ("aab", "(aa|a)++b"), ("aab", "(aa|a)++a|aa"),
    ]
    basic += [
        ("أ١٢ हिन्दी ３４", r"\d+"), ("अंग्रेज़ी Русский 日本語", r"\w+"),
        ("aAßÁK", r"[[:upper:]]+", "i"), ("Aa", r"[[:lower:]]+", "i"),
        ("AΩ猫.☺12", r"[\p{L}\d]+"), ("abc١２", r"[[:alpha:][:digit:]]+"),
        ("Kelvin", "kelvin", "i"), ("Σςσ", "σ+", "i"), ("Ångström", "ångström", "i"),
        ("🪔油A", r"\x{1fa94}"), ("bcA", r"\o{101}"), ("a\x0f", r"\xf"),
        ("abc", r"\p{NotAProperty}"), ("bad", "[[:bogus:]]"), ("abc", r"\x{110000}"),
        ("abc", r"\x{d800}"), ("abc", r"\x{140000}"),
        ("½٢²あß", r"[\w]+"), ("½٢²あß", r"\w+"), ("½٢²あß", r"[\p{Word}]+"),
        ("abc", r"\p{^L}"), ("abc", r"\P{L}"), ("12Ω.3", r"\p{Greek}"),
    ]
    symbols = "Aaά猫.\n \t_!\u00a0ß0²٢５😁₿@<>é♀\u200d"
    for kind in ("alpha", "alnum", "word", "space", "blank", "digit", "xdigit", "lower",
                 "upper", "cntrl", "punct", "print", "graph", "ascii", "^ascii"):
        yield ["scan", symbols, f"[[:{kind}:]]+"]
        yield ["scan", symbols, f"[^[:{kind}:]]+"]
    for prop in ("L", "Lu", "Ll", "Letter", "Lowercase_Letter", "M", "Mn", "N", "Nd", "No",
                 "P", "Pc", "S", "Sc", "Z", "C", "Greek", "ASCII", "Alphabetic", "Word"):
        yield ["scan", symbols, rf"\p{{{prop}}}+"]
        yield ["scan", symbols, rf"\P{{{prop}}}+"]
    for subject, pattern in [
        ("x" * 15000, "^abc"), ("x" * 15000 + "needle", "needle"),
        ("A123_" * 1200, r"^\w+$"), ("aa12" * 800 + "!", r"^\w+$"),
        ("aB3" * 500, "^[[:alnum:]]+$"), ("0" * 2048 + "b", r"^\d+B$"),
        ("aB" * 700, "(?i)^[a-z]+$"), ("a" * 4096, "(?i)^A+$"),
        ("a" * 4096, r"^[^0-9]+$"), (" " * 2048 + "a", r"\s+\S"),
        ("x" * 1500 + "a", r"(?<=x)a"), ("A" * 2048, r"^\p{Lu}+$"),
        ("a" * 8192, "a+b"), ("a" * 8192, ".*xx"), ("ab" * 4096, "(?:ab)*c"),
        ("z" * 18000 + "xy", ".*xy"), ("a" * 25000 + "abc", "a+abc"),
        ("油" * 1000 + "灯", ".*灯"), ("ab", "^b|ab"), ("az", "(?=a)az"),
        ("ab", "abx?"), ("x", "y{0}x"), ("xx", "(x|xy)z?"), ("aX", "a(?i:x)"),
        ("aZ", "a(?i)z"), ("aZ", "(?i:a)Z"), ("Z", "(?:optional)?Z"),
        ("a\x00b", "\x00b"), ("a\x00b", "a\x00"), ("abc", "(?:a|ab)c"),
    ]:
        yield ["test", subject, pattern]
    yield ["test", "a", "(" * 200 + "a" + ")" * 200]
    # Exercise retries where a greedy or lazy capture competes with the
    # following expression. Compare capture offsets and content, not just hits.
    for atom in ("a", "[ab]", "(a)", "(a|ab)", "(ab|a)", "(?:ab|a)", "((a)?b)"):
        for quantifier in ("+", "*", "?", "{1,2}", "+?", "*?", "??"):
            for suffix in ("a", "b", "ab", "$"):
                for subject in ("", "aab", "abab", "ababb", "aaabbb"):
                    yield ["match", subject, atom + quantifier + suffix, "g"]
    for name in ("test", "match", "capture"):
        for pattern in (["ab"], ["ab", "ig"], ["ab", None], ["ab", "g", "i"], ["a", False], []):
            yield [name, "abAB", pattern]
        yield [name, "abAB", ["ab", "i"], None]
    for subject, pattern, flags in [
        ("a, b, c", r",\s*", ""), ("AaBB", "a", "i"), ("a\nb", ".", "m"),
        ("🪔猫🪔", "猫", None), (",,,", ",", ""), ("a1b23", r"(\d+)", "g"),
        ("abc", "", ""), ("", "a", ""), ("only", "z", ""), (None, "a", ""),
        ("abc", "(", ""), ("a", "a", "invalid"),
    ]:
        yield ["split", subject, pattern, flags]
    for name in ("test", "match", "capture", "scan", "splits"):
        for row in basic:
            yield [name, *row]
    for name in ("match", "capture", "scan", "splits"):
        for subject, pattern, flags in [
            ("red=1 blue=22", r"(?<key>[a-z]+)=(?<num>\d+)", "g"),
            ("ab b", "(?<x>a)?b", "g"), ("A A a", "(a)", "ig"),
            ("a\x00b ", ".", "g"), ("a🪔🪔Q", "(.)", "g"), ("αβ🌅", ".", "g"),
            ("a123b45c", r"\d+", "g"), ("a1b2", r"([a-z])(\d)", "g"),
            ("one", "xyz", "g"), ("abc", "", "g"), ("", "", "g"),
            ("a,b,,c,", ",", "g"), ("aaa", "a*", "gn"), (" a ", r"\b", "g"),
        ]:
            yield [name, subject, pattern, flags]
    for name in ("plan_sub", "plan_gsub"):
        for row in basic:
            yield [name, *row]
        for row in (["abc", "(?<word>b)", "g"], ["ab b", "(?<x>a)?b", "g"],
                    ["abc", "(?<x>.)", "g"], [None, "x"], ["", "["], ["abc", "z", "q"]):
            yield [name, *row]
    for name in ("sub", "gsub"):
        for row in basic:
            yield [name, *row[:2], "$1👋\x00", *row[2:]]
        for subject, pattern, replacement, flags in [
            ("ab b", "(?<x>a)?b", r"[\(.x)]", "g"),
            ("apple pear", r"(?<word>\w+)", r"[\(.word)]", ""),
            ("abc abc", "abc", r"[\(.missing)]", ""),
            ("one=1 two=22", r"(?<key>\w+)=(?<val>\d+)", r"\(.val):\(.key)", ""),
            ("aaBBaa", "b+", "", "i"), ("ab", "ab", "$&", ""),
            ("a\nb", ".", "😃", "m"), ("a\\b", r"\\", "\\", ""),
            ("aaa", "a", "xy", "g"), ("aaa", "a", "", "g"),
            ("a b c", " ", "\n", None), ("abc", "z", "\n", None),
            ("", "", "X", "g"), ("abc", "a*", "!", "g"),
            ("猫🪔", "(?<x>.)", r"\(.x)\(.x)", ""),
        ]:
            yield [name, subject, pattern, replacement, flags]
    for name in ("test", "match", "capture", "scan", "splits", "sub", "gsub"):
        for subject, pattern, flag in [
            (None, "x", ""), (1, "x", ""), ([], "x", ""), ({}, "x", ""),
            ("abc", 1, ""), ("abc", None, ""), ("abc", "[", ""), ("abc", "(", ""),
            ("abc", "a)", ""), ("abc", "[z-a]", ""), ("abc", "a\\", ""),
            ("abc", "*", ""), ("abc", "a", "q"), ("abc", "a", 2),
        ]:
            yield [name, subject, pattern, *(["x"] if name in ("sub", "gsub") else []), flag]


def query(row):
    name = row[0]
    if name in ("plan_sub", "plan_gsub"):
        flags = '(($f // "") + "g")' if name == "plan_gsub" else "$f"
        return ('.[1] as $s | .[2] as $p | .[3] as $f | try ('
                f'reduce ($s | match($p;{flags})) as $m '
                '({pos:0, out:[]}; .out += [$s[.pos:$m.offset], '
                '($m.captures | map(select(.name != null)|{key:.name, value:.string}) | from_entries)] '
                '| .pos = ($m.offset + $m.length)) | .out + [$s[.pos:]]) catch "!"')
    parts = ["$p"]
    if name in ("sub", "gsub"):
        # jq interpolation belongs to the replacement filter, not a variable.
        parts.append(json.dumps(row[3]).replace(r"\\(", r"\(") if r"\(" in row[3] else "$a")
        if len(row) == 5:
            parts.append("$b")
    elif len(row) == 4:
        parts.append("$a")
    return f'.[2] as $p | .[3] as $a | .[4] as $b | .[1] | try [{name}({";".join(parts)})] catch "!"'


def run(command, data):
    result = subprocess.run(command, input=data, capture_output=True, timeout=45)
    assert result.returncode == 0 and not result.stderr, (command, result.stderr)
    return result.stdout.splitlines(keepends=True)


def fixtures():
    groups = defaultdict(list)
    for row in cases():
        groups[query(row)].append(json.dumps(row, separators=(",", ":")).encode() + b"\n")
    inputs, expected = [], []
    for program, rows in groups.items():
        output = run(["jq", "-cM", program], b"".join(rows))
        assert len(rows) == len(output), (program, len(rows), len(output))
        inputs.extend(rows)
        expected.extend(output)
    return inputs, expected


def verify_cli(binary):
    data = "alpha89 beta34"
    checks = [
        (data, r'test("^[a-z]+")'), (data, r'test("absent")'),
        (data, r'test(["ALPHA","i"])'), (data, r'match("absent")'),
        (data, r'match("(?<word>\\w+)";"g")'), (data, r'capture("(?<word>[a-z]+)(?<num>\\d+)";"g")'),
        (data, r'[scan("([a-z]+)(\\d+)")]'), (data, r'[splits("\\d+")]'),
        (data, r'split("\\d+";"")'), (data, r'sub("(?<word>\\w+)";"[\\(.word)]")'),
        (data, r'gsub("(?<word>\\w+)";"[\(.word)]")'),
        (data, r'gsub("(?<word>[a-z]+)(?<num>\\d+)";"\(.num)-\(.word)")'),
        (data, r'gsub("(?<key>[a-z]+)"; "\(.key|ascii_upcase)")'),
        (data, r'gsub("(?<word>\\w+)"; .word | ascii_upcase)'),
        (data, r'gsub("(?<word>\\w+)"; .word | gsub("[0-9]";"*"))'),
        (data, r'sub("alpha"; "L","R")'), (data, r'gsub("b";"")'),
        (data, r'gsub("a";"\\")'), (data, r'try match(")") catch "bad"'),
        (data, r'test("(")'), (data, r'test("a";"q")'), (None, r'test("a")'),
        (data, r'[scan("")]'), (data, r'[scan("([[:alpha:]]+)")]'),
        ("β油12 Å3", r'[scan("\\p{L}+")]'), ("a🪔b", r'match("(?<=a)(.)")'),
        (["aa", "bc", "Aa"], r'map(select(test("^a";"i")))'),
        ({"users": ["A1", "B2"]}, r'.users[] | capture("(?<id>\\d+)$")'),
        ("a\x00b", r'gsub("\\x00";"/")'),
    ]
    for subject, program in checks:
        payload = json.dumps(subject, ensure_ascii=False).encode() + b"\n"
        want, got = [subprocess.run([*command, "-ce", program], input=payload,
                                    capture_output=True, timeout=15) for command in (["jq"], binary)]
        assert (got.returncode, got.stdout) == (want.returncode, want.stdout), (
            program, subject, got.returncode, got.stdout, want.returncode, want.stdout, got.stderr)
    print(f"Verified {len(checks)} integrated ojq regex stdout and status comparisons")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", action="store_true", help="also build and check the full ojq CLI")
    options = parser.parse_args()
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    other, emulator = ("arm64", "QEMU_AARCH64") if host == "x64" else ("x64", "QEMU_X86_64")
    targets = [(host, [])]
    if os.environ.get(emulator):
        targets.append((other, [os.environ[emulator]]))
    inputs, expected = fixtures()
    with tempfile.TemporaryDirectory() as directory:
        driver = Path(directory) / "main.oil"
        driver.write_text(DRIVER)
        common = [BOOTSTRAP / "lib/ascii.oil",
                  *(BOOTSTRAP / f"lib/utf8/unicode/{name}.oil" for name in ("category", "classify", "fold_data"))]
        core = ("scan", "read", "output", "query", "builtins", "regex")
        files = [*common, *(HERE / f"{name}.oil" for name in core), driver]
        for arch, runner in targets:
            binary = driver.with_name("regex-" + arch)
            seed = BOOTSTRAP / "seeds" / ("oil-linux-" + arch)
            build = [*runner, seed, "build", "--must-use", "--strict-borrows"]
            subprocess.run([*build, *files, "-o", binary], check=True, timeout=60)
            actual = run([*runner, binary], b"".join(inputs))
            assert len(actual) == len(expected), (len(actual), len(expected))
            for row, got, want in zip(inputs, actual, expected):
                assert got == want, (arch, row[:160], got[:240], want[:240])
            print(f"Verified {len(inputs)} freestanding ojq regex cases on linux-{arch}")
            if options.cli:
                cli = driver.with_name("ojq-" + arch)
                modules = ("scan", "read", "output", "query", "contracts", "builtins", "regex",
                           "stream", "expression", "main")
                sources = [*common, BOOTSTRAP / "tools/oawk/number.oil",
                           *(HERE / f"{name}.oil" for name in modules)]
                subprocess.run([*build, *sources, "-o", cli], check=True, timeout=60)
                verify_cli([*runner, cli])


if __name__ == "__main__":
    main()
