"""Compare search.h with ripgrep on the same bytes and options."""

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
                ["rg", "--no-config", "--color=never", *["--" + x for x in opts], "--", *paths]
            )
            engine = run([path, *opts, "--", *paths])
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
        print(f"{len(cases) + 3} search parity checks passed")


if __name__ == "__main__":
    verify()
