"""Compare search.h with ripgrep on the same bytes and options."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sample = b"a.b\nAB ab\nfooab!\r\nab\n\n12345\nno final LF"
cases = [
    (["regexp=a.b"], sample),
    (["regexp=a.b", "fixed-strings"], sample),
    (["regexp=ab", "ignore-case", "word-regexp"], sample),
    (["regexp=ab", "smart-case"], sample),
    (["regexp=Ab", "smart-case"], sample),
    (["regexp=ab", "line-regexp"], sample),
    (["regexp=ab", "invert-match"], sample),
    (["regexp=ab", "regexp=123"], sample),
    (["regexp=ab", "pcre2", "regexp=(?<=foo)ab"], sample),
    (["regexp=\\p{L}+"], "油\n22\n".encode()),
    (["regexp="], sample),
    (["regexp=XYZ"], sample),
    (["regexp=ab"], b""),
    (["regexp=ab"], b"q" * 200_000 + b"abc"),
    (["regexp=["], sample),
    (["regexp=a", "line-number", "byte-offset", "with-filename"], sample),
    (["regexp=a", "line-number", "invert-match", "max-count=2"], sample),
    (["regexp=a", "count", "max-count=2"], sample),
    (["regexp=a", "count-matches", "max-count=2"], sample),
    (["regexp=does-not-exist", "count", "include-zero"], sample),
    (["regexp=does-not-exist", "count"], sample),
    (["regexp=a", "quiet"], sample),
    (["regexp=a", "files-with-matches", "null"], sample),
    (["regexp=does-not-exist", "files-without-match"], sample),
    (["regexp=a", "count", "null", "with-filename"], sample),
    (["regexp=a", "null-data", "line-number"], b"a\0b\0ca\nac"),
    (["regexp=!$", "crlf"], sample),
    (["regexp=ab", "max-count=0"], sample),
    (["regexp=a$", "null-data"], b"a\n\0b\0a\0"),
    (["regexp=a(b)?", "replace=<$1>"], b"ab a\n"),
    (["regexp=a", "text", "line-number"], b"a\x00a\n"),
    (["regexp=ab", "quiet"], b"nothing"),
    (["regexp=ab", "passthru"], b"nothing"),
    (["regexp=ab", "max-count=-1"], sample),
    (["regexp=", "count-matches"], sample),
    (["regexp=ab", "only-matching", "column", "byte-offset"], sample),
    (["regexp=(a)(b)", "only-matching", "replace=$2$1"], b"abc abc\nab"),
    (["regexp=(?P<key>ab)", "replace=${key}:$$:$0"], b"abc abc\nab"),
    (["regexp=ab", "replace="], b"abc abc\nab"),
    (["regexp=ab", "vimgrep"], b"ab ab\nxy\n"),
    (["regexp=ab", "vimgrep", "only-matching"], b"ab ab\nxy\n"),
    (["regexp=ab", "only-matching", "count"], b"ab ab\nxy\n"),
    (["regexp=ab", "only-matching", "invert-match"], sample),
    (["regexp=ab", "column", "no-line-number"], sample),
    (["regexp=ab", "with-filename", "heading", "line-number"], sample),
    (["regexp=ab", "only-matching", "crlf"], sample),
    (["regexp=", "only-matching", "byte-offset"], sample),
    (["regexp=", "line-number", "replace=-"], b"ab\nxyz"),
    (["regexp=$", "line-number", "replace=-"], b"ab\nxyz"),
]


for pattern, flags in [
    ("[a-z&&[^aeiou]]+", []),
    (r"(?<=id=)\d+", []),
    (r"(?<=id=)\d+", ["engine=auto"]),
    (r"(?<=id=)\d+", ["pcre2", "engine=default"]),
    (r"(?<=id=)\d+", ["fixed-strings"]),
    (r"(?=name)", ["engine=pcre2"]),
    (r"(id)\1", []),
    (r"(?P<ID>name)\D", ["smart-case"]),
    (r"item\D", ["smart-case"]),
    ("Été", ["smart-case"]),
    ("été", ["smart-case"]),
    ("[A-Z]bc", ["smart-case"]),
    (r"\n", []),
]:
    cases.append(
        (
            ["regexp=" + pattern, *flags],
            "why\nid=42\nNAME!\nitem1\nItem?\nÉté\nÉTÉ\nété\nabc\nAbc\nidid\n".encode(),
        )
    )

for data in [
    b"\0a\nb\n", b"a\nb\nx\0", b"a\nb\n\0", b"pre\na\nb\0\n", b"x\0\na\nb\n",
    b"a\nb\n" + b"x" * 65531 + b"\0", b"a\nb\n" + b"x" * 65532 + b"\0",
    b"a\nb\n" + b"x\n" * 35000 + b"\0a\nb\n", b"x\n" * 35000 + b"\0\na\nb\n",
]:
    for flags in [
        [], ["column", "only-matching"], ["null", "with-filename"],
        ["line-number", "context=1"], ["count"], ["text"],
    ]:
        cases.append(([r"regexp=a\nb", "multiline", *flags], data))

for prefix in [
    "e\u0301".encode(), "☝️".encode(), "🇺🇸🇮🇪".encode(), "👩🏽‍💻".encode(), "1️⃣".encode(),
    "가각".encode(), b"\x84\x85", b"\xe2\x84", b"\xff\x00\xe4\x82\x80",
]:
    for width in [1, 2]:
        for flags in [[], ["column"], ["replace=XX"], ["no-unicode"]]:
            cases.append((
                ["regexp=x", "text", f"max-columns={width}", "max-columns-preview", *flags],
                prefix + b"xx\n",
            ))

for pattern, replacement in [
    ("ab", "X"), ("a(b)?", "<$0>$1"), ("ab", ""), ("^", " start"), ("$", "A\nB"),
    ("", "X"), ("b", "A\nB"), (r"\b", " q "), (r"\w+", "$9"),
]:
    for flags in [
        ["vimgrep"], ["vimgrep", "crlf"], ["vimgrep", "byte-offset"],
        ["trim", "column"], ["trim", "only-matching"], ["max-columns=5"],
        ["max-columns=5", "max-columns-preview"], ["max-columns=2", "only-matching"],
    ]:
        data = b"  abc abcd\nxyab ab\nxx\nab\nab\r\nab"
        cases.append((["regexp=" + pattern, "replace=" + replacement, *flags], data))

for expr in ["[ab]", "[a-z]+", "[a-f0-9_-]+", "[^z]", "[a-z[:space:]]", r"[\sA]"]:
    for flag in ["count", "count-matches", "line-number"]:
        cases.append((["regexp=" + expr, "multiline", flag], b"aa bb\nA B\nf3_e-\n"))

words = "a\u200d b\u200c c\u0301 ab² ½ अ१२३ 文字 😀 ¡ É W Σ ßß ⅠⅡ คื\n".encode()
for pattern in [
    r"\w+", r"\W+", r"\b\w+\b", r"\b.", r"\B.", r"\b{start}.", r".\b{end}",
    r"\b{start-half}.", r".\b{end-half}", r"\<.", r".\>", r"\b{bad}", r"[\w]+",
    r"[\W]+", r"[^\W]+", r"[^\w]+", r"[\b]+", r"[\w:]+", r"\p{L}",
]:
    for mode in [[], ["no-unicode"], ["engine=auto"], ["pcre2"]]:
        cases.append((["regexp=" + pattern, "only-matching", "byte-offset", *mode], words))

for pattern in ["σ", "ß", "i", "K", "ſ", "ǅ", "é", "𐐀", "油"]:
    data = "\n".join(
        (pattern, pattern.upper(), pattern.lower(), pattern.casefold(),
         pattern + "\u0301", pattern + "\u200d", pattern + "²")
    ).encode()
    for flags in [["word-regexp", "ignore-case"], ["fixed-strings", "smart-case"]]:
        cases.append((["regexp=" + pattern, *flags], data))

for pattern in [
    r"\x{00C9}", r"\u00c9", r"\xE9", r"\x{E9}+", r"\u00E9+", r"\u00C9+",
    r"\p{Lu}", r"\p{Lu}a", r"\p{Lu}é", r"\p{Lu}é*", r"(?P<ID>a)", r"\pLé",
    "Ⅰ", "ⅰ", "[é]", "é+", r"[\x{e9}]", r"\U0000004f", r"\u004f", r"\x4F",
    r"\u{1f6e2}", r"\p{Lowercase}", r"\p{Uppercase}", r"\p{Lu}\d",
]:
    data = "aAa AÉaééÉÉaA Ⅰⅰ oO 🛢🛢\nA1a1aA2A2éÉ1𐐀\n".encode() + b"\xe9\n"
    for mode in [[], ["no-unicode"], ["pcre2"]]:
        cases.append((["regexp=" + pattern, "smart-case", "only-matching", *mode], data))

for name in "alnum alpha ascii blank cntrl digit graph lower print punct space upper word xdigit".split():
    data = "aA1᠖KſßΣςǅéÉåµÁ٩א⅓𐐀ﬀİı\n".encode() + bytes(range(1, 128)) + b"\n"
    for expr in [f"[[:{name}:]]+", f"[[:^{name}:]]+"]:
        for flags in [["smart-case"], ["ignore-case"]]:
            cases.append((["regexp=" + expr, "only-matching", *flags], data))

for name in [
    "Letter", "Decimal_Number", "gc=Lu", "General_Category=Uppercase_Letter", "digit",
    "Cased_Letter", "Mark", "Space_Separator", "Punctuation", "Format", "Number",
    "Unassigned", "Other_Letter", "ASCII", "Latin", "Greek", "sc=Greek",
    "Script_Extensions=Latin", "Bidi_Control", "NotAProperty",
]:
    data = "aA1᠖KſßΣςǅéÉåµÁ٩א⅓𐐀ﬀİı！\u0301\u0300\u200d, ١¼\n".encode()
    for expr in [rf"\p{{{name}}}+", rf"\P{{{name}}}+", rf"[\p{{{name}}}_]+"]:
        cases.append((["regexp=" + expr, "only-matching", "byte-offset"], data))

for pattern in [
    r"r\x0As", r"r\x{a}s", r"a\x00b", r"a\x{0}b", r"[\x00]", r"[\n]",
    r"\r", r"[\nX]", r"[^\n]", r"\0", r"\R", r"x(*SKIP)(*FAIL)|y", r"(?>x)y",
]:
    for flags in [[], ["text"], ["pcre2"], ["engine=auto"]]:
        data = b"a\0b\n" if "0" in pattern and not pattern.startswith("r") else b"r\ns\nxy\n"
        cases.append((["regexp=" + pattern, *flags], data))

for pattern in [
    r"\u6cb9", r"\u{6cb9}", r"\U0001f6e2", r"\U{1f6e2}", r"\u{dfff}",
    r"\u000a", r"\u0000", r"\u{}", r"\u", r"\u{110000}", r"\xA", r"\v",
]:
    cases.append((["regexp=" + pattern, "only-matching", "text"], "油🛢\v\n".encode()))

for flags in [
    [],
    ["encoding=auto"],
    ["encoding=none"],
    ["encoding=utf8"],
    ["encoding=latin1", "no-encoding"],
    ["encoding=unknown"],
]:
    cases.append(
        (["regexp=^start", "line-number", "byte-offset", *flags], b"\xef\xbb\xbfstart\nstart\n")
    )
for encoding, bom in [("utf-16le", b"\xff\xfe"), ("utf-16be", b"\xfe\xff")]:
    data = "one\n🛢油123\nnext\né\n".encode(encoding)
    for opts, source in [
        ([], bom + data),
        (["encoding=" + encoding], data),
        (["encoding=latin1"], bom + data),
    ]:
        for flags in [
            ["regexp=油", "column", "byte-offset", "only-matching"],
            ["regexp=油", "context=1", "json"],
            [r"regexp=油\d+\nnext", "multiline", "line-number", "byte-offset"],
            ["regexp=é", "count"],
        ]:
            cases.append(([*flags, *opts], source))
for encoding, data in [
    ("utf-16be", b"\xd8\x00\x00"),
    ("utf-16be", b"\xdc\x00\x00"),
    ("utf-16be", b"\xd8\x00\xd8\x00\xdc\x00"),
    ("UTF-16", b"\x00\xd8A\x00\x00\xdc"),
    ("UTF-8", b"\xc0\x80\xf0\x9f\x80\xff\xe0\x80\x80a\n"),
    ("auto", b"\xef\xbb\xbfhi\xff\n"),
    ("auto", b"\xef\xbb"),
    ("auto", b"\xff"),
    ("ISO-8859-1", bytes(range(256))),
    ("windows-1252", bytes(range(256))),
    ("x-user-defined", bytes(range(256))),
]:
    cases.append((["regexp=.", "text", "byte-offset", "encoding=" + encoding], data))

for separator in [r"\x1f", r"\0", r"\t", " | ", "", r"\xZZ", r"\r", r"\n", r"\\"]:
    cases.append(
        (
            [
                "regexp=ab",
                "with-filename",
                "line-number",
                "context=1",
                "column",
                "field-match-separator=" + separator,
                "field-context-separator=" + separator,
            ],
            b"x\nab\ny\n",
        )
    )

for flags in [
    ["trim", "column", "byte-offset", "context=1"],
    ["max-columns=4", "context=1"],
    ["max-columns=4", "max-columns-preview", "column"],
    ["max-columns=4", "max-columns-preview"],
    ["max-count=1", "after-context=2"],
]:
    cases.append(
        (
            ["regexp=x", "line-number", *flags],
            "   before\n  x \nx  xxxxx\n    after\nx油油油油\n".encode(),
        )
    )

cases.append((["regexp=x", "binary", "count"], b"x\x00x\nzzz\nx\n"))
for patterns in [
    [r"x(\d+)", r"y(\d+)"],
    [r"x(?P<first>\d+)", r"y(?P<last>\d+)"],
    [r"(x)(\d+)(foo)?", "z", r"y(\d+)"],
    [r"x(?P<first>\d+)", r"y(?P<first>\d+)"],
]:
    for flags in [[], ["only-matching"], ["json"], ["engine=pcre2"]]:
        cases.append(
            (
                ["regexp=" + p for p in patterns]
                + ["replace=<$0:$1:$2:$3:$4:$first:$last>", *flags],
                b"x42;y99;z;x12foo\n",
            )
        )
for flags in [
    [],
    ["count"],
    ["count-matches"],
    ["only-matching", "byte-offset", "column"],
    ["quiet"],
]:
    cases.append(
        (
            [r"regexp=first\n\nend", "line-number", "multiline", *flags],
            b"before\n   first\n\nend tail\n\nsecond first\n\nend",
        )
    )
cases.append((["regexp=one.*end", "multiline", "multiline-dotall"], b"one\ntwo\nend"))
cases.append(([r"regexp=a\nb", "multiline", "line-number"], b"a\nba\nb\n"))
cases.append(([r"regexp=foo", "multiline"], b""))
spanning = [
    # Adjacent hits and a gap large enough for a context separator.
    (r"a\nb", b"start\na\nb\n  a\nb\nx\ny\nz\na\nb\nend"),
    # Two matches share one physical record.
    (r"a\nb", b"x\na\nba\nb\ny\nz\na\nb\n"),
    # A capture containing a terminator, plus multiple hits on one line.
    (r"(a\nb)|xx", b"before\na\nb\nxx xx\n\n\n\na\nb\n"),
    (r"\n", b"a\nb\nc\nx\ny\nz"),
    (r"\s+", b"aaa  a\n    b\n\na\nb\n"),
    (r"^$", b"\nb\n\nxx\n\n"),
]
for pattern, data in spanning:
    for flags in [
        ["before-context=1", "after-context=2", "column", "byte-offset"],
        ["context=1", "context-separator=...", "field-context-separator=|"],
        ["only-matching", "context=1", "byte-offset", "column"],
        ["vimgrep"],
        ["invert-match", "context=1", "column"],
        ["invert-match", "max-count=1"],
        ["max-count=1", "context=2"],
        ["max-count=1", "passthru"],
        ["max-count=2", "count"],
        ["count-matches"],
    ]:
        cases.append((["regexp=" + pattern, "multiline", "line-number", *flags], data))
for extra in [[], ["column"], ["only-matching"], ["invert-match", "column"]]:
    cases.append(
        ([r"regexp=a\r?\nb", "multiline", "crlf", "line-number", "context=1", *extra],
         b"x\na\nb\ny\na\r\nb\r\nz\n")
    )
    cases.append(
        ([r"regexp=a\nb", "multiline", "null-data", "line-number", "context=1", *extra],
         b"x\0a\nb\0a\nb\nq\0r\0z\0a\nb")
    )
for pattern, data in [
    (r"([A-Z]+)\n([0-9]+)", b"id=CAT\n34;\nid=DOG\n52;\n"),
    (r"(?P<id>a)\n(b)", b"p\n  a\nb tail\nx a\nb suffix\nzzz\nf\nxx a\nb end"),
    (r"(a)\n(b)", b"x\na\nba\nb\nend"),
    (r"\n", b"one\ntwo\nthree\n"),
]:
    for replacement in ["$2:$1", "$0+$0", "", "$id/$$"]:
        for flags in [
            ["line-number", "context=1"], ["vimgrep"], ["column", "byte-offset", "only-matching"]
        ]:
            cases.append((["multiline", "regexp=" + pattern, "replace=" + replacement, *flags], data))
for flags in [
    ["multiline", "stop-on-nonmatch"],
    ["stop-on-nonmatch", "multiline"],
    ["multiline", "line-regexp"],
]:
    cases.append(([r"regexp=a\nb", "line-number", *flags], b"pre\na\nb\nax\nb\na\nb\n"))
for pattern in ["needle", r"n\w+", "n.*e", "(needle|pin)"]:
    for flags in [
        ["line-number", "byte-offset", "column", "only-matching"],
        ["context=1", "invert-match"],
        ["replace=<$0>", "max-count=1"],
        ["json", "max-count=1"],
        ["count"],
    ]:
        cases.append(
            (["regexp=" + pattern, "multiline", *flags], b"0\n  needle needle\nneedle\npin\n")
        )

for context in [
    ["context=1"],
    ["context=3"],
    ["before-context=3"],
    ["after-context=1"],
    ["passthru"],
    ["context=1", "context-separator=xx"],
    ["context=1", "no-context-separator"],
    ["passthru", "max-count=1"],
    ["after-context=2", "max-count=1"],
    ["stop-on-nonmatch"],
    ["context=1", "only-matching"],
    ["context=1", "column", "byte-offset", "with-filename"],
]:
    cases.append((["regexp=ab", "line-number", *context], b"0\nab\n2\n3\n4\n5\nab\nab\n8\n"))

for mode in [[], ["binary"], ["text"], ["count"], ["files-with-matches"], ["quiet"]]:
    cases.append((["regexp=ab", *mode], b"x\n\x00ab\nab\n"))


def events(output):
    # Preserve every counter, byte offset and event. Only wall clocks vary.
    rows = [json.loads(line) for line in output.splitlines()]
    for row in rows:
        data = row["data"]
        times = []
        if row["type"] == "summary":
            times.append(data.pop("elapsed_total"))
        if "stats" in data:
            times.append(data["stats"].pop("elapsed"))
        for clock in times:
            assert clock["secs"] >= 0 and 0 <= clock["nanos"] < 1_000_000_000
            seconds = clock["secs"] + clock["nanos"] / 1_000_000_000
            assert clock["human"].endswith("s")
            assert abs(float(clock["human"][:-1]) - seconds) <= 0.000001
    return rows


def verify():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "search"
        subprocess.run(
            ["clang", "-std=gnu11", "-O2", HERE / "test_search.c", "-o", path, "-lpcre2-8"],
            check=True,
        )

        def check(opts, data, paths=()):
            def run(cmd):
                return subprocess.run(cmd, input=data, capture_output=True, timeout=10, check=False)

            native = run(
                [
                    "rg",
                    "--no-config",
                    "-j1",
                    "--color=never",
                    *["--" + x for x in opts],
                    "--",
                    *paths,
                ]
            )
            engine = run([path, *opts, "--", *paths])
            if "json" in opts:
                if engine.returncode != native.returncode or events(engine.stdout) != events(
                    native.stdout
                ):
                    raise AssertionError((opts, paths, engine, native))
                return
            if (engine.returncode, engine.stdout) != (native.returncode, native.stdout):
                raise AssertionError(
                    (
                        opts,
                        paths,
                        engine.returncode,
                        engine.stdout[:120],
                        native.returncode,
                        native.stdout[:120],
                        engine.stderr[:120],
                        native.stderr[:120],
                    )
                )

        for options, data in cases:
            check(options, data)

        # The writer stays open. Waiting for the whole input here would
        # deadlock pipelines where the producer is waiting for our reply.
        def pipe(command):
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
                p.stdin.write(b"early result\n")
                p.stdin.flush()
                try:
                    return p.wait(timeout=5), p.stdout.read()
                finally:
                    p.kill()

        for opts in [
            ["multiline", "fixed-strings", "regexp=early", "quiet"],
            ["multiline", "regexp=early.+", "max-count=1"],
            ["multiline", "regexp=[a-z]+", "max-count=1"],
            ["encoding=latin1", "regexp=early", "max-count=1"],
        ]:
            native = ["rg", "--no-config", *["--" + x for x in opts]]
            assert pipe([path, *opts, "--"]) == pipe(native)
        patterns = Path(tmp) / "patterns"
        patterns.write_bytes(b"ab\r\n123\n")
        check(["file=" + str(patterns)], sample)
        check(["regexp=ab"], b"", [patterns])
        for flags in [["heading"], ["context-separator=::"], ["no-context-separator"]]:
            check(["regexp=ab", "with-filename", "context=1", *flags], b"", [patterns, patterns])
        check(["regexp=ab"], b"", [Path(tmp) / "missing"])
        # Exercise the regular-file fixed matcher, including a split match,
        # a line longer than the starting block and a final unterminated line.
        regular = Path(tmp) / "records"
        fixed_checks = 0

        def fixed(pattern, *flags):
            nonlocal fixed_checks
            check(["fixed-strings", "regexp=" + pattern, *flags], b"", [regular])
            fixed_checks += 1

        for data in [
            b"\xef\xbb\xbfneedle\nneedle\n",
            b"\xff\xfe" + "before\n🛢 needle\n".encode("utf-16le"),
            b"\xfe\xff" + ("油" * 16384 + "needle").encode("utf-16be"),
            b"a\n" * 32766 + b"  needle here\nonly nee\nneedle",
            b"other\n" + b"z" * 230000 + b"needle\nend\n",
            b"a" * 65536,
            b"not here\n" * 32000 + b"needle",
            b"needlen\x00needle\n",
            b"neeeee needle\n" * 15555,
            b"",
        ]:
            regular.write_bytes(data)
            for flags in [["count"], ["line-number"], ["text", "line-number", "with-filename"]]:
                fixed("needle", *flags)

        # Split the literal at every internal byte. The retained row has a
        # false prefix and two hits, followed by a short, incomplete prefix.
        for split in range(1, len(b"needle")):
            before = b"before\nne! "
            regular.write_bytes(
                b"\n" * (65536 - len(before) - split)
                + before
                + b"needle needle\nnext\n2\n3\n4\n5\nneedle\nnee"
            )
            for flags in [
                ["count"],
                ["line-number"],
                ["line-number", "context=1"],
                ["line-number", "field-match-separator= => "],
            ]:
                fixed("needle", *flags)

        # The two leading bytes can straddle a vector load. Later newlines
        # in the same vector must not contribute to the current line number.
        for offset in (0, 1, 31, 32, 63, 64, 127):
            regular.write_bytes(b"\n" * offset + "é\n".encode() * 40)
            fixed("é", "line-number")

        # Adjacent rows can be shorter than their decimal prefixes. Cover
        # a hit at the very first byte, an exact block and short final rows.
        for tail in [b"", b"a", b"ab", b"ab\n", b"a\nb", b"ab\r\n ab"]:
            regular.write_bytes(b"ab\n" * 21845 + b"\n" + tail)
            for flags in [[], ["count"], ["line-number"]]:
                fixed("ab", *flags)

        # Exercise every vector alignment and the end of the read block.
        # Count a matching row only once even if it contains overlapping
        # matches or spans multiple vectors before reaching its delimiter.
        for pattern in ["aa", "aaa", "abcd", "油", "🛢"]:
            literal = pattern.encode()
            rows = b"".join(
                (b"!" * i + literal * 4 + b"\n\n" + literal[:-1] + b"\n").ljust(128, b"\n")
                for i in range(64)
            )
            for split in range(1, len(literal)):
                regular.write_bytes(
                    rows.ljust(65536 - split, b"\n") + literal + b"!" * 80000 + b"\n" + literal
                )
                fixed(pattern, "count")
            for prefix in [62, 63, 64]:
                regular.write_bytes(b"!" * prefix + literal)
                fixed(pattern, "count")

        regular.write_bytes(b"  needle long\nneedle\n  needle")
        for flags in [["trim"], ["max-columns=8"], ["max-columns=8", "max-columns-preview"]]:
            fixed("needle", "line-number", *flags)

        json_cases = [
            (["multiline", "regexp=[ab]"], b"ba\x00b\n"),
            (["regexp=$", "quiet"], b"abc"),
            (["regexp=$"], b"abc"),
            (["regexp=ab", "quiet", "invert-match"], b"ab ab\nx\ny\n"),
            (["regexp=ab", "stop-on-nonmatch", "context=1"], b"before\nab\nafter\nab"),
            (["regexp=ab", "max-count=1", "context=3"], b"abc\nno\nx\n"),
            (["regexp=ab", "max-count=1", "passthru"], b"abc\nab\nx\n"),
            (["regexp=ab", "max-count=0"], sample),
            (["regexp=ab", "context=1"], b"before\nab ab\nmiddle\nx\ny\nz\nnext\nab"),
            (["regexp=ab", "context=1", "invert-match"], b"before\nab ab\nnext\nab"),
            (["regexp=ab", "before-context=2", "crlf"], b"x\r\ny\r\nab\r\n"),
            (["regexp=ab", "after-context=2", "max-count=1"], b"ab\nab\nx\ny\n"),
            (["regexp=ab", "after-context=1", "max-count=1"], b"ab\nx\ny\n"),
            (["regexp=ab", "passthru"], b"missing\n"),
            (["regexp=ab", "context=1"], b"\0ab\nnext\n"),
            (["regexp=ab"], b"abc\0ab\0"),
            (["regexp=ab"], b"xx\0ab\nab\0xyz\n"),
            (["regexp=(a)(b)", "replace=$2$1!"], b"abc abc\n"),
            (["regexp=ab", "replace=", "only-matching"], b"ab ab\n"),
            (["regexp=(?P<key>ab)", "replace=${key}:$$:$0", "context=1"], b"hi\nabc abc\nend"),
            (["regexp=ab", "replace=foo", "context=1", "invert-match"], b"hi\nab ab\nend\n"),
            (["regexp=["], sample),
            (["regexp=ab"], b"before\nab ab\nthird\nab"),
            (["regexp=ab", "no-line-number"], b"ab\n"),
            (["regexp=ab", "max-count=1"], b"ab\nab\n"),
            (["regexp=ab", "quiet"], b"ab\nab ab\n"),
            (["regexp=ab", "invert-match"], sample),
            (["regexp=ab"], b"none\n"),
            (["regexp=ab"], b""),
            (["regexp=ab", "text"], b'ab"\\\0\x01\b\t\v\f\r\n'),
            (["regexp=ab", "null-data"], b"none\x00ab\x00"),
            (["regexp=ab$", "crlf"], b"ab\r\n"),
            (["regexp="], b"abc\nabc"),
            (["regexp=ab", "regexp=foo", "only-matching"], sample),
            (["regexp=ab"], "油ab☃🛢️ab\n".encode()),
            (["regexp=ab"], b"\xffab\n\xf0\x90ab\n\xed\xa0\x80ab\n\xf4\x90\x80\x80ab\n"),
            (["regexp=.", "no-unicode"], b"\xffab\n"),
        ]
        for pattern, data in spanning:
            for flags in [
                [],
                ["context=1"],
                ["quiet"],
                ["invert-match", "context=1"],
                ["no-line-number"],
                ["replace=<$1:$0>", "passthru"],
            ]:
                json_cases.append((["multiline", "regexp=" + pattern, *flags], data))
        for data in [
            b"\xffa\nb\xff\nnext",
            b"first\0a\nb\n\0",
            b"start\na\nb\nxx\nmore",
            "éa\nb\n終\n".encode(),
            b"",
        ]:
            for flags in [[], ["max-count=1", "context=1"], ["only-matching"]]:
                json_cases.append(([r"regexp=a\nb|xx", "multiline", *flags], data))
        json_cases.extend([
            ([r"regexp=a\r?\nb", "multiline", "crlf", "context=1"], b"x\r\na\r\nb\r\nz\r\n"),
            ([r"regexp=a\nb", "multiline", "null-data"], b"x\0a\nb\0a\nb\0"),
            ([r"regexp=(?<lhs>a)\n(b)", "multiline", "replace=$2:$lhs"], b"a\nb\na\nb\n"),
        ])
        for opts, data in json_cases:
            check([*opts, "json"], data)
        # A new match can start on the final selected record and span
        # past its boundary. Never serialize a submatch beyond the event.
        # rg 16 aborts on this input, so check the invariant directly.
        result = subprocess.run(
            [path, "json", "multiline", r"regexp=a\nb", "max-count=1", "--"],
            input=b"a\nba\nb\n", capture_output=True, timeout=5, check=True,
        )
        row = events(result.stdout)[1]["data"]
        assert row["lines"] == {"text": "a\nba\n"}
        assert row["submatches"] == [{"match": {"text": "a\nb"}, "start": 0, "end": 3}]
        raw_name = Path(tmp) / os.fsdecode(b"not-utf-8-\xff")
        raw_name.write_bytes(b"ab ab\n")
        check(["regexp=ab", "json"], b"", [patterns, raw_name])
        check(["regexp=ab", "json"], b"", [Path(tmp) / "missing"])
        print(f"{len(cases) + 12 + len(json_cases) + fixed_checks} search parity checks passed")


if __name__ == "__main__":
    verify()
