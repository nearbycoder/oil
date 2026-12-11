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
        patterns = Path(tmp) / "patterns"
        patterns.write_bytes(b"ab\r\n123\n")
        check(["file=" + str(patterns)], sample)
        check(["regexp=ab"], b"", [patterns])
        check(["regexp=ab"], b"", [Path(tmp) / "missing"])
        json_cases = [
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
        for opts, data in json_cases:
            check([*opts, "json"], data)
        raw_name = Path(tmp) / os.fsdecode(b"not-utf-8-\xff")
        raw_name.write_bytes(b"ab ab\n")
        check(["regexp=ab", "json"], b"", [patterns, raw_name])
        check(["regexp=ab", "json"], b"", [Path(tmp) / "missing"])
        print(f"{len(cases) + 5 + len(json_cases)} search parity checks passed")


if __name__ == "__main__":
    verify()
