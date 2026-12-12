"""Compare the standalone Oil ABI adapter with fd 10.5.

Run with python3 tools/ofd/test_discovery.py. Set OFD_SANITIZE=1 for ASan and UBSan.
"""

import grp
import os
import pty
import pwd
import random
import resource
import socket
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def verify():
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "discovery"
        flags = ["-O2"]
        if os.environ.get("OFD_SANITIZE"):
            flags = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        subprocess.run(
            [
                "clang", "-std=gnu11", *flags, "-Wall", "-Wextra", "-Werror",
                "-Wno-unused-function", HERE / "test_discovery.c", "-o", binary,
                "-lpcre2-8", "-lm",
            ],
            check=True,
        )
        root = Path(tmp) / "data"
        for name in ("lib/sub", "lib.src", "empty", ".hidden", "other"):
            (root / name).mkdir(parents=True)
        for name in (
            "abc", "AbC", "ABC.txt", "abc.TXT", "abc.txt", "abc[5]", "é.md", "É.md",
            "lib/A.txt", "lib/b.txt", "lib/sub/foo.rs", "other/b.txt", "other/a b",
            "lib/.local", ".hidden/readme", ".env", "-dash",
        ):
            (root / name).touch()
        env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=tmp, NO_COLOR="1", TZ="UTC", LC_ALL="C")
        env.pop("TIME_STYLE", None)
        count = 0

        def check(options=(), *args, cwd=root, lookups=None):
            nonlocal count

            def run(command):
                return subprocess.run(
                    command, cwd=cwd, env=env, capture_output=True, timeout=5, check=False
                )

            # Match ofd's serial default for byte-for-byte comparisons.
            # Under load fd's default workers can stream even short lists.
            workers = [] if any(opt.startswith("threads=") for opt in options) else ["-j1"]
            native = run(["fd", *workers, *["--" + opt for opt in options], "--", *args])
            modes = {(): None, ("--test-unknown",): None}
            if lookups is not None:
                modes[("--test-regular",)], modes[("--test-unknown",)] = lookups
            for mode, expected in modes.items():
                engine = run([binary, *mode, *options, "--", *args])
                if (native.returncode, native.stdout) != (engine.returncode, engine.stdout):
                    raise AssertionError((options, args, native, engine))
                if expected is not None:
                    assert engine.stderr == f"lookups={expected}\n".encode(), engine
                count += 1

        result = subprocess.run(
            [binary, "--test-abi"], cwd=root, env=env, capture_output=True, timeout=5, check=True
        )
        assert result.stdout == b"AbC\n", result
        for flag in ("exec-arg=orphan", "threads=bad", "color=invalid",
                     "hidden=true", "unknown-option"):
            result = subprocess.run(
                [binary, flag, "--"], cwd=root, env=env, capture_output=True, timeout=5
            )
            assert result.returncode == 2 and not result.stdout, result

        check()
        for pattern in (
            "", "abc", "AbC", "É", "é", r"^a.*\.txt$", r"^\p{L}\.md$", r"\D\.txt$",
            "^(abc|foo)", "(?i)ABC", "missing", "[", "lib/sub", "(?=abc)", r"(a)\1",
        ):
            check([], pattern)
        for options in (
            ["case-sensitive"], ["ignore-case"], ["case-sensitive", "ignore-case"],
            ["ignore-case", "case-sensitive"], ["exact"], ["and=TXT"], ["and=txt", "and=^a"],
            ["quiet"], ["has-results"], ["max-results=0"],
        ):
            check(options, "abc")
        check(["fixed-strings"], "abc[")
        check(["exact"], "")
        check(["exact"])
        check(["exact", "and=abc"])
        check(["quiet"], "missing")
        check(["quiet", "max-results=2"])
        check(["hidden"])
        check(["hidden", "no-hidden"])
        check(["prune"], "lib|foo")
        for depth in range(4):
            for key in ("min-depth", "max-depth", "exact-depth"):
                check([f"{key}={depth}"])
        check(["max-depth=1", "exact-depth=2"])
        check(["min-depth=2", "max-depth=1"])
        check(["min-depth=bad"])
        check(["max-depth=+1"])
        check(["max-results=3", "threads=1"])
        check(["max-depth=18446744073709551616"])
        check(["max-results=1"], "foo")
        check([], "", ".")
        check([], "", "lib/", "other")
        check([], "", "./lib")
        check([], "", "lib", "lib")
        check([], "", str(root / "lib"))
        check([], "", "missing", "lib")
        check([], "", "missing")
        check([], "", "abc")
        check(["base-directory=missing"])
        check(["base-directory="])
        check(["ignore-file="])
        check(["base-directory=lib"])
        check(["base-directory=lib"], "", "sub")
        check(["search-path=other", "search-path=lib"])
        check(["search-path=other"], ".", "lib")
        check(["absolute-path"], "", "lib/../other")
        check(["absolute-path", "relative-path"], "", "lib")
        check(["full-path"], r"/lib/.*\.txt$")
        check(["full-path"], r"^/.*/lib$", ".")
        check(["full-path"], r"/lib/sub/", "./lib")
        check(["unknown-option"])
        for name in ("tar.gz", "archive.tar.gz", ".txt", "a.txt.", ".prefix.txt"):
            (root / name).touch()
        (root / "large").write_bytes(b"z" * 1024)
        (root / "kilobyte").write_bytes(b"z" * 1000)
        (root / "large").chmod(0o755)
        (root / "abc").chmod(0o700)
        (root / "lib/subdir.TXT").mkdir()
        (root / "lib/.local").write_bytes(b"123")
        for pattern in (
            "*.txt", "*.TXT", "a?c", "??.md", "[a-c]bc", "[!x]bc", "abc[[]5]",
            "a{bc,def}*", "{*.rs,*.{md,txt}}", r"abc\[5\]", "abc*", "lib/*", "", "[", "{",
        ):
            check(["glob"], pattern)
        for pattern in ("**/lib/*", "**/lib/**", "**/lib/**/foo.rs", "*.txt", "**/*.txt"):
            check(["glob", "full-path"], pattern)
        check(["glob", "regex"], r"\.txt$")
        check(["glob", "and=a*"], "*.txt")
        check(["glob", "case-sensitive"], "*.txt")
        check(["glob", "exact"], "*.txt")
        check(["glob", "fixed-strings"], "*.txt")
        dialect = Path(tmp) / "patterns"
        dialect.mkdir()
        for name in ("A", "B", "Q", "a", "b", "c", "q", "Ab", "ab", "Q.txt", "3", "x1",
                     "É", "é", "文", "δ", "a-文", "δ-文", "a-É", "1-δ", os.fsdecode(b"\xff"),
                     "qa", "QA", "qA", "Qa", "q.", "Q.", "q1", "Q1", "qé", "QÉ"):
            (dialect / name).touch()
        # POSIX classes remain ASCII. The Perl classes use Unicode unless
        # an explicit per-group or whole-pattern opt-out is active.
        for pattern in (
            r"^[[:alnum:]]+$", r"^[[:upper:]]$", r"^[[:lower:]]$", r"^[[:word:]]+$",
            r"^[A-Z&&[^Q]]$", r"^[a-z--[a]]", r"^[abcd~~bc]$", r"[\w&&\D]",
            r"(?-u:\w+)-\p{L}+$", r"(?-u)^\w+$", r"(?-u:^.$)", r"(?-u)^\xFF$",
            r"(?u:^\w+$)", r"(?i-u:a)", r"(?P<NAME>ab)", r"(?U)ab", r"(?R)ab",
            r"\x41", r"\x{00C9}", r"\u{c9}", r"\u00e9", r"\U00000041",
            r"\p{Uppercase_Letter}", r"\p{Lowercase_Letter}", r"\p{Number}",
            r"\p{Decimal_Number}", r"\p{Greek}", r"\P{Letter}", r"\p{Ll}",
            r"\b{start}a", r"a\b{end}", r"\b{start-half}a", r"a\b{end-half}",
            r"\<a", r"a\>", r"\Aab\z",
            r"^q\W", r"^q[\W]", r"^q[[:alnum:]]", r"^q[[:word:]]", r"^q[[:alpha:]]",
            r"^q[[:xdigit:]]", r"^q[[:upper:]]", r"^q[[:lower:]]", r"^q\p{Digit}",
            r"^q\p{Decimal_Number}", r"^q\p{Nd}", r"^q\p{ASCII}",
            r"^q\p{Uppercase}", r"^q\p{Lowercase}", r"^q\p{Lowercase_Letter}",
        ):
            for flags in ([], ["case-sensitive"], ["ignore-case"]):
                check(flags, pattern, cwd=dialect)
        for pattern in (
            r"^Q\Z", r"\h", r"\R", r"\N", r"\K", r"\E", r"\Qabc\E", r"\C", r"\X",
            r"\v", r"\1", r"\0", r"\xF", r"\x{}", r"\u{d800}", r"\x{110000}",
            r"[\b]", r"\b{bad}", r"(?r)a", r"(?-u)\p{Greek}", r"(?>a|b)", r"(*SKIP)",
            r"(?P<word>a)(?P=word)", r"(?<=a)b", r"(?!abc)", r"(?<!foo)bar",
        ):
            check([], pattern, cwd=dialect)
        for name in ("s", "S", "ſ", "K", "k", "K", "_", "!", "0", " ", "\t"):
            (dialect / name).touch()
        for cls in ("alnum", "alpha", "ascii", "blank", "cntrl", "digit", "graph",
                    "lower", "print", "punct", "space", "upper", "word", "xdigit"):
            for flags in (["case-sensitive"], ["ignore-case"]):
                check(flags, f"^[[:{cls}:]]$", cwd=dialect)
                check(flags, f"^[[:^{cls}:]]$", cwd=dialect)
        words = Path(tmp) / "words"
        words.mkdir()
        for name in ("Ⅷ", "½", "²", "①", "a", "é", "k", "K", "_", "0", "\u0301", "\u200d",
                     "\u200c", "\u203f", "文", "x½", "½x", "_1", "a-文", "x-\u200d", "x-½"):
            (words / name).touch()
        for pattern in (
            r"^\w$", r"^\W$", r"^\w+$", r"^[\w]$", r"^[\W]$", r"^[\w&&\D]$",
            r"^\b\w\b$", r"^\B\W\B$", r"\b", r"\B", r"\b{start}", r"\b{end}", r"\<", r"\>",
            r"\b{start-half}", r"\b{end-half}", r"(?-u)^\w$", r"^(?-u:\w)$",
            r"^(?-u:\w)-\w$", r"^(?:(?-u)\w)-\w$", r"^(?-u:\w-(?u:\w))$",
            r"^(?-u:\p{Letter})$", r"^(?-u:\b\w\b)$", r"(?i-u:K)", r"^(?-u:[[:alpha:]])$",
            r"^(?-u:[a-z])$", r"\B{bad}", r"\b{1,2}",
        ):
            for flags in (["case-sensitive"], ["ignore-case"]):
                check(flags, pattern, cwd=words)
        for name in ("δ", "Δ", "ſ", "Ⅻ", "Ǆ", "ǅ", "ǆ", "\u093e", "\u20dd", "\u2028", "€", "«", "»"):
            (words / name).touch()
        for prop in (
            "Greek", "Script=Greek", "sc=Greek", "scx=Greek", "Script_Extensions=Greek",
            "Latin", "Han", "gc=Lu", "gc:Lu", "General_Category=Uppercase_Letter",
            "Uppercase_Letter", "LowercaseLetter", "Titlecase_Letter", "Cased_Letter",
            "Connector_Punctuation", "Initial_Punctuation", "Final_Punctuation",
            "Spacing_Mark", "Nonspacing_Mark", "Enclosing_Mark", "Letter_Number",
            "Line_Separator", "Currency_Symbol", "Format", "Other", "XID_Start",
            "ASCII", "Uppercase", "Lowercase",
        ):
            for flags in (["case-sensitive"], ["ignore-case"]):
                for escape in ("p", "P"):
                    check(flags, "^\\" + escape + "{" + prop + "}$", cwd=words)
        for pattern in ("[A-Z]*", "[!A-Z]*", "[^A-Z]*", "[!A-C]*", "[!A]*", r"\A*"):
            check(["glob"], pattern, cwd=dialect)
        for name in ("a\nb", "a\rb", "a\r\nb", "b\ra", "b\na", "axb", "\n"):
            (dialect / name).touch()
        for pattern in ("^a.b$", "(?-s)^a.b$", "(?R-s)^a.b$", "(?mR)^a$", "(?m)^a$", "^.$"):
            check(["print0"], pattern, cwd=dialect)
        for ext in ("txt", ".TXT", "..txt", "tar.gz", "", "rs", "t*t"):
            check(["extension=" + ext, "hidden", "case-sensitive"])
        check(["extension=txt", "extension=rs", "type=file"])

        os.mkfifo(root / "fifo")
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(root / "socket"))
        for name, dest in (
            ("file-link", "large"), ("dir-link", "lib"), ("broken", "absent"),
            ("lib/loop", ".."), ("self", "self"), ("alias", "lib"),
        ):
            (root / name).symlink_to(dest)
        for kind in (
            "f", "d", "l", "s", "p", "b", "c", "x", "e", "file", "dir", "directory",
            "symlink", "socket", "pipe", "block-device", "char-device", "executable",
            "empty", "invalid",
        ):
            check(["type=" + kind])
        for kinds in ("fl", "fe", "ed", "xd", "ex", "el", "xfl"):
            check(["type=" + k for k in kinds])
        for size in ("0b", "1KiB", "+1k", "-999B", "1kb", "+0b", "5b", "1.5k", "1", "-"):
            check(["size=" + size])
        check(["size=+1b", "size=-1k"])
        check(["size=1ki", "follow"])
        check(["follow", "no-follow"])
        check(["follow", "show-errors"])
        for kind in ("file", "d", "l", "x", "e"):
            check(["follow", "type=" + kind])
        check(["one-file-system"])
        check([], "", "dir-link")
        check(["absolute-path"], "", "dir-link")
        check(["full-path"], "/dir-link/", "dir-link")

        # Long listings sort whole names, align within each requested batch
        # and report the link itself even when traversal follows the target.
        listing = Path(tmp) / "details"
        (listing / "folder").mkdir(parents=True)
        for name in ("-first", "space here", "folder!", "folder/child", "folder.txt",
                     "é", "line\nbreak", ".hidden"):
            (listing / name).touch()
        for i, mode in enumerate((0o4000, 0o2750, 0o6754, 0o1740, 0o1751, 0o000)):
            path = listing / f"mode{i}"
            path.touch()
            path.chmod(mode)
        for n in (0, 1, 1023, 1024, 1025, 9217, 10138, 10240, 10241, 1048575, 1048576,
                  2**30 - 1, 2**30, 2**30 + 1, 2**32 + 1):
            with (listing / f"file {n}").open("wb") as file:
                file.truncate(n)
        for i in range(10):
            os.link(listing / "file 0", listing / f"hard{i}")
        os.mkfifo(listing / "pipe")
        (listing / "link").symlink_to("space here")
        (listing / "dir").symlink_to("folder")
        (listing / "broken").symlink_to("q" * 200)
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(listing / "socket"))
        os.utime(listing / "link", ns=(10**18, 10**18 + 123456789), follow_symlinks=False)
        os.utime(listing / "folder", (10**9, 10**9))
        os.utime(listing / "space here", (4102444800, 4102444800))
        long = ["threads=1", "list-details"]
        for flags in (
            [], ["hidden"], ["type=d"], ["type=l"], ["follow"], ["max-depth=1"],
            ["prune"], ["size=+1ki"], ["strip-cwd-prefix=always"], ["strip-cwd-prefix=auto"],
            ["batch-size=0"], ["batch-size=1"], ["batch-size=7"], ["hyperlink=always"],
            ["path-separator=/"], ["path-separator=:"], ["base-directory=folder"],
            ["absolute-path"], ["absolute-path", "relative-path"], ["print0"], ["format={}"],
            ["max-results=0"], ["max-results=2"], ["quiet"], ["batch-size=invalid"],
        ):
            check([*long, *flags], cwd=listing)
        for path in ("folder", "./folder", str(listing / "folder")):
            check(long, "", path, cwd=listing)
        check(long, "missing", cwd=listing)
        check(["batch-size=1"], cwd=listing)
        env.pop("LS_COLORS", None)
        env.pop("COLUMNS", None)
        env["TERM"] = "dumb"
        check([*long, "color=always"], cwd=listing)
        env["TERM"] = "xterm"
        for colors in (None, "di=31:ln=32:fi=34:*.txt=35:or=33:ex=36:pi=37:mi=95:mh=90",
                       "di=01;34:ln=target:or=31:fi=32:mi=33:*.txt=00", "di=31:fi=32",
                       "di=31:no=35:ln=32:fi=34:or=33", "di=31:fi=3:*.txt=:ln=target:ex="):
            if colors is not None:
                env["LS_COLORS"] = colors
            for flags in ([], ["batch-size=4"], ["follow"], ["hyperlink=always"]):
                check([*long, "color=always", *flags], cwd=listing)
        env["LS_COLORS"] = "di=31:ln=32:fi=34:or=33:mi=35"
        for width in ("32", "64", "160", "240"):
            env["COLUMNS"] = width
            check([*long, "color=always"], cwd=listing)
        env.pop("COLUMNS")
        env.pop("LS_COLORS", None)
        for style in ("locale", "long-iso", "iso", "full-iso", "+%s.%N", "not-a-time-style"):
            env["TIME_STYLE"] = style
            check(long, cwd=listing)
        del env["TIME_STYLE"]

        for name in ("punct #?%&!", "new\nline", "tab\tname", "low-é.md"):
            (root / name).touch()
        fmt = "format={}|{/}|{//}|{.}|{/.}"
        for options in (
            ["print0"], ["print0", "strip-cwd-prefix"], ["strip-cwd-prefix=never"],
            ["strip-cwd-prefix=auto", "print0"], ["strip-cwd-prefix=bad"],
            ["path-separator=::"], ["path-separator="], ["absolute-path", "print0"],
            ["path-separator=::", "print0"], [fmt], [fmt, "print0"], [fmt, "absolute-path"],
            [fmt, "path-separator=::"], [fmt, "strip-cwd-prefix=never"],
            ["format="], ["format=plain"], ["format={{ {} }} {{{}}} {{/}} {unknown}"],
            ["format={/}/{{{.}}}/{//}", "path-separator=!!"],
            ["hyperlink=always"], ["hyperlink=always", fmt, "print0", "path-separator=::"],
            ["hyperlink=never"], ["hyperlink=auto"], ["color=auto"], ["color=never"],
            ["color=invalid"], ["threads=1"], ["threads=0"], ["quiet", fmt],
        ):
            check([*options, "hidden"])
        for directory in (".", "lib", "./lib", str(root / "lib")):
            check([fmt], "", directory)
            check(["print0"], "", directory)
            check(["strip-cwd-prefix=always"], "", directory)
        check(["base-directory=lib", "hyperlink=always"])
        check(["strip-cwd-prefix=always", "search-path=lib"])
        spell = Path(tmp) / "spell"
        for folder in ("-dir", "src", "src/sub"):
            path = spell / folder
            path.mkdir(parents=True)
            (path / "-demo.oil").touch()
        for folder in ("./.", "././", ".//", ".//.", "././.", "-dir", "./-dir", "././-dir",
                       "././src", "src/.", "./src//", "src/./sub", "src/sub/../sub",
                       "src//sub/.", "././src///sub/.", str(spell / "src") + "/."):
            for flags in ([], ["print0"], [fmt], [fmt, "path-separator=::"]):
                check(["threads=1", *flags], "", folder, cwd=spell)
        check(["search-path=-dir"], cwd=spell)
        check(["list-details"], "", "-dir", cwd=spell)
        check(["list-details", "strip-cwd-prefix=always"], cwd=spell)
        for folder in (spell, spell / "src"):
            for name in ("..item", ".a.b", "...", "...item"):
                (folder / name).touch()
        for flags in ([], ["strip-cwd-prefix=never"], ["path-separator=::"], ["absolute-path"]):
            check(["hidden", fmt, *flags], cwd=spell)
        uid, gid = os.getuid(), os.getgid()
        for owner in (
            str(uid), f"{uid}:{gid}", f":{gid}", f"!{uid}", f"{uid}:!{gid}", ":",
            pwd.getpwuid(uid).pw_name + ":" + grp.getgrgid(gid).gr_name,
            "there-is-no-such-ofd-user", "!", "1:2:3",
        ):
            check(["owner=" + owner])
        for i, name in enumerate(("abc", "AbC", "abc.txt")):
            stamp = 10**18 + i - 1
            os.utime(root / name, ns=(stamp, stamp))
        for key in (
            "changed-before", "changed-within", "changed-after", "change-older-than",
            "change-newer-than", "older", "newer",
        ):
            check([key + "=@1000000000"])
        for value in (
            "2001-09-09", "2001-09-09 01:46:40", "2001-09-09T01:46:40Z",
            "2001-09-09 01:47", "1h", "1.5h", "1h30min", "2weeks", "10 days",
            "2024-02-30", "@-1", "wrong",
        ):
            check(["changed-within=" + value])
        check(["changed-before=2010-01-01", "changed-after=@1000000000"])

        # Neighboring nanoseconds must remain distinct even after applying
        # a signed timezone offset, with equality excluded on both sides.
        dated = Path(tmp) / "dates"
        dated.mkdir()
        for n in (-1, 0, 1, 499999999, 500000000, 500000001, 999999999, 1000000000):
            stamp = 10**18 + n
            path = dated / f"event{n}"
            path.touch()
            os.utime(path, ns=(stamp, stamp))
        for value in (
            "@+1000000000", "20010909", "20010909T014640", "2001-09-09 01",
            "2001-09-09t01:46:40z", "2001-09-09T014640.5", "2001-09-09T01:46:40,5Z",
            "2001-09-09 01:46:40.000000001", "2001-09-09T01:46:40.499999999Z",
            "2001-09-09 01:46:40.500000001+00", "2001-09-09T01:46:40.999999999-0000",
            "2001-09-09T07:16:40.5+05:30", "2001-09-08T21:46:40.5-0400",
            "2001-09-09T07:16:42+05:30:02", "2001-09-09T01:46:40Z[UTC]",
            "2001-09-09T01:46:40.5+00:00:00.5", "2001-09-09T01:46:60",
        ):
            for flag in ("changed-within", "changed-before"):
                check([f"{flag}={value}"], cwd=dated)
        for value in (
            "2001-09-09Z", "2001-9-9", "2001-0909", "01-09-09", "2001-09-09 1:46",
            "2001-09-09  01:46:40", "2001-09-09T0146:40", "2001-09-09 01:4640",
            "2001-09-09T24:00:00", "2001-09-09 01:46:61", "2001-09-09 01:46:40.",
            "2001-09-09T01:46:40.0123456789Z", "2001-09-09T01:46:40+26",
            "2001-09-09T01:46:40+00:60", "2001-09-09T01:46:40.123Zgarbage",
            "2001-09-09T01:46:40[]", "9999-12-31", "@9223372036854775808",
        ):
            check(["changed-before=" + value], cwd=dated)
        env["TZ"] = "America/New_York"
        for value in ("2001-09-08T21:46:40.5", "2001-09-09T01:46:40.5Z",
                      "2001-09-09 07:16:40.5+0530"):
            check(["changed-before=" + value], cwd=dated)
        env["TZ"] = "UTC"

        relative = Path(tmp) / "relative"
        relative.mkdir()
        now = int(time.time())
        for hours in (-9600, -3600, -1200, -300, -100, -70, -37, -18, -5, -1, 1, 3, 18, 27, 300):
            path = relative / f"event{hours:+d}"
            path.touch()
            stamp = now + hours * 3600
            os.utime(path, (stamp, stamp))
        for value in (
            "2weeks 3d", "1yr", "1mo", "1mos", "1wk", "1w2days", "1day 1.5hr",
            "1h, 20m", "1.25h", "1.5 h", "1,5hr", "0.000000001us", "1µs", "1µsec",
            "2hrs 30mins 1sec 30millis 23micros 2nsecs", "1s   ", "1h\t30m", "1h\n30m",
            "-4hr", "+1day", "1 day ago", "2d   ago", "12:00:00", "1:02:03.4",
            "3:65:99", "99:00:01", "3days 1:00:00", "P1D", "p1d", "P1Y2M1W", "P1WT1H",
            "PT1H5M", "PT1.5H", "-P1D", "P3W6D", "PT1,5S", "9223372036854775807ns",
        ):
            for flag in ("changed-within", "changed-before"):
                check([f"{flag}={value}"], cwd=relative)
        for value in (
            "1M", "1DAY", "1μs", "1mon", "1e3s", "0.5d", "1.5 days", "1.2h30m",
            "1.0ns", "1.2ns", "1.1234567890h", "1s2m", "1h30h", "1m30m", "1h,20m",
            "1h , 20m", "1h,", " 1s", "1dayago", "+1day ago", "1 day ago ",
            "0:00", "1h 0:00:00", "P", "PT", "P1h", "P1.5D", "P-1D", "PT1S2M",
            "P1D ago", "P1D ", "1000000000000000s", "9223372036854775808ns", "20000y",
        ):
            check(["changed-within=" + value], cwd=relative)

        for pattern in (
            "lib/", "/lib", "**/sub/**", "lib/*", "lib/**/foo.rs", "lib/**", "*.txt",
            "{lib,other}", "*/b.txt", ".*", "[", "!abc", "",
        ):
            check(["exclude=" + pattern, "hidden"])
        check(["exclude=lib", "exclude=*.txt", "ignore-case"])
        check(["exclude=lib/sub", "absolute-path"])
        check(["exclude=/sub"], "", "lib")
        check(["exclude=lib/sub"], "", "lib")
        check(["exclude=lib/sub"], "", "other", "lib")
        check(["exclude=/sub"], "", "other", "lib")
        check(["ignore-contain=foo.rs"])
        check(["ignore-contain=A.txt", "ignore-contain=a b"])
        check(["ignore-contain=abc"])
        check(["ignore-contain=sub", "no-ignore"])

        for name in ("#hash", "!wow", "trailing ", "nested.tmp", "lib/nested.tmp"):
            (root / name).touch()
        (root / ".gitignore").write_text("*.txt\nother/\n!abc.txt\n")
        (root / "lib/.gitignore").write_text("*.rs\n!A.txt\n")
        check()
        check(["no-require-git"])
        check(["no-require-git", "require-git"])
        (root / ".git/info").mkdir(parents=True)
        (root / ".git/info/exclude").write_text("*.gz\nabc.txt\n")
        check()
        check(["no-ignore-vcs"])
        check(["no-ignore-vcs", "ignore-vcs"])
        check(["base-directory=lib", "no-ignore-parent"])
        check(["no-ignore-parent"], "", "lib")
        (root / ".ignore").write_bytes(
            b"# comment\r\n\\#hash\r\n\\!wow\ntrailing\\ \n/nested.tmp\n!other/\n"
            b"abc*\n!abc[[]5]\n!.env\n!.hidden/\n!lib/b.txt\n"
        )
        (root / ".fdignore").write_text(
            "!abc\n!lib/sub/foo.rs\nabc.TXT\n!lib/nested.tmp\nlib/subdir.TXT/\n"
        )
        (root / "lib/.ignore").write_text("*.tmp\n/sub/*\n!b.txt\n")
        (root / "lib/.fdignore").write_text("A.txt\n!subdir.TXT/\n")
        # Only run our engine here. fd 10.5 waits for a FIFO writer.
        fifo = root / "empty/.ignore"
        os.mkfifo(fifo)
        probe = subprocess.run([binary, "quiet", "--", "absent"], cwd=fifo.parent, env=env,
                               timeout=5, capture_output=True, check=False)
        assert probe.returncode == 1 and not probe.stdout, probe
        fifo.unlink()
        (root / "custom").write_text("!abc.TXT\n/large\nlib/sub\n!é.md\n")
        for options in (
            [], ["no-ignore"], ["hidden"], ["unrestricted"], ["unrestricted", "ignore"],
            ["unrestricted", "no-hidden"], ["no-ignore", "ignore"], ["no-ignore-vcs"],
            ["no-ignore", "hidden"], ["exclude=abc"], ["no-ignore", "exclude=*.txt"],
            ["ignore-file=custom"], ["no-ignore", "ignore-file=custom"],
            ["ignore-file=missing"], ["no-ignore-parent"], ["follow"],
        ):
            check(options)
        for options in ([], ["no-ignore-parent"], ["no-ignore-parent", "ignore-parent"]):
            check(options, "", "lib/")
            check(options, cwd=root / "lib")
            check([*options, "base-directory=lib"])
        check(["ignore-file=custom", "no-ignore"], "", "lib")
        (root / "lib/.git").mkdir()
        check()
        check(["base-directory=lib"])
        (Path(tmp) / "fd").mkdir()
        (Path(tmp) / "git").mkdir()
        (Path(tmp) / "fd/ignore").write_text("large\n!abc.TXT\né.md\n")
        (Path(tmp) / "git/ignore").write_text("kilobyte\n!abc.txt\n")
        check()
        check(["no-ignore-vcs"])
        check(["no-ignore"])
        check(["ignore-file=custom"])

        # A forced color request overrides NO_COLOR even on a pipe. Auto
        # hyperlinks track color, while custom templates stay unstyled.
        colored = Path(tmp) / "colored"
        (colored / "sub/nested").mkdir(parents=True)
        for name in ("-dash", "foo", "foo.rs", "foo.RS", "README.md", "Cargo.toml", "doc.pdf",
                     "sub/subfile", "sub/nested/x.tar.gz", "bar.py", "image.jpg", "foo~",
                     os.fsdecode(b"bad\xff.rs"), "a\nb", "exec", "hard", "foo.zip"):
            (colored / name).touch()
        (colored / "exec").chmod(0o755)
        os.link(colored / "hard", colored / "link.rs")
        os.mkfifo(colored / "pipe")
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(colored / "socket"))
        (colored / "alias").symlink_to("sub")
        (colored / "broken").symlink_to("missing")
        (colored / "link").symlink_to("foo")
        env.pop("LS_COLORS", None)
        for colors in (
            None, "", "di=31:ln=32:fi=34:*.rs=35:or=33:ex=36:pi=37:so=95:mh=90",
            "di=00:ln=target:fi=34:ex=:*.rs=0", "fi=31:*.rs=33:*.RS=35",
            "di=0;01;32:ln=05;03;01;36:fi=04;37;42:*.rs=38;5;8:or=7;91:"
            "ex=09;03;02;06;08;04;35;43:pi=38;2;192;164;4",
        ):
            if colors is not None:
                env["LS_COLORS"] = colors
            for extra in ([], ["print0"], ["follow"], ["hyperlink=auto"], ["hyperlink=never"],
                          ["format={}://{/}", "hyperlink=auto"], ["path-separator=::"],
                          ["strip-cwd-prefix=never"], ["absolute-path"]):
                check(["color=always", *extra], cwd=colored)
        for mode in ("never", "auto"):
            check(["color=" + mode, "hyperlink=auto"], cwd=colored)

        # Compare automatic color on a terminal as well as through pipes.
        def terminal(command):
            master, slave = pty.openpty()
            try:
                run = subprocess.run(command, cwd=colored, env=env, stdout=slave,
                                     stderr=subprocess.PIPE, timeout=5, check=True)
                os.set_blocking(master, False)
                return run.returncode, os.read(master, 4096)
            finally:
                os.close(slave)
                os.close(master)

        for no_color in (None, "", "1"):
            if no_color is None:
                env.pop("NO_COLOR", None)
            else:
                env["NO_COLOR"] = no_color
            for options in ([], ["color=auto"], ["color=always"], ["color=never"], ["hyperlink=auto"]):
                native = terminal(["fd", *["--" + opt for opt in options], "--", "^foo$"])
                engine = terminal([binary, *options, "--", "^foo$"])
                assert native == engine, (options, no_color, native, engine)
                count += 1
        env.pop("LS_COLORS", None)

        # Ordinary path output must preserve arbitrary filesystem bytes.
        for name in (b"\xff.rs", b"\xfe", b"a\xff.rs", b"\xffa.rs", b"a\n.rs", "test.é".encode()):
            (root / os.fsdecode(name)).touch()
        for name in (b"\xf0\x90\x80.txt", b"\xed\xa0\x80", b"x\xe1\x80", b"\xc0\x80"):
            (root / os.fsdecode(name)).touch()
        check(["print0"])
        check(["print0", fmt])
        check(["print0", "path-separator=::"])
        check(["print0"], ".")
        check(["print0"], r"\.rs$")
        check(["glob", "print0"], "?.rs")
        check(["extension=rs", "print0"])
        check(["extension=É", "case-sensitive", "print0"])

        # An unknown d_type needs one lookup per entry. With known types,
        # only survivors of the cheap filters should need metadata.
        flat = Path(tmp) / "flat"
        flat.mkdir()
        for i in range(96):
            path = flat / (f"part{i:03}." + ("rs", "RS", "txt", "oil")[i % 4])
            path.write_bytes(b"x" * (i % 3))
            path.chmod(0o755 if i % 5 == 0 else 0o644)
            os.utime(path, (10**9 + i, 10**9 + i))
        files = ["threads=1", "hidden", "no-ignore", "type=f"]
        rust = [*files, "extension=rs"]
        check(files, "", ".", cwd=flat, lookups=(0, 96))
        check(rust, "", ".", cwd=flat, lookups=(0, 96))
        for option in ("size=1b", "type=e", f"owner={uid}:{gid}", "changed-before=@1000000042"):
            check([*rust, option], "", ".", cwd=flat, lookups=(48, 96))
        check([*rust, "type=x"], "", ".", cwd=flat, lookups=(0, 96))
        check([*rust, "size=+1b"], "^part00", ".", cwd=flat, lookups=(6, 96))

        # Match the suffix without requiring the entire name to be ASCII.
        # Invalid bytes immediately preceding the dot and Unicode folds
        # that expand a multi-part suffix must still go through the regex.
        suffixes = Path(tmp) / "suffixes"
        suffixes.mkdir()
        for prefix in ("", "x", ".", "\n", "x\n", "é", "文", "δ",
                       os.fsdecode(b"\xff"), os.fsdecode(b"\xffx"), os.fsdecode(b"x\xfe")):
            for ext in ("s", "ſ", "rs", "rſ", "RS", "k", "K", "k.s", "K.s", "k.ſ", "K.ſ", "a.K.ſ"):
                (suffixes / f"{prefix}.{ext}").touch()
        for ext in ("", ".rs", "rſ", "k", "s", "ſ", "k.s", "a.k.s", "k.ſ", "K.ſ"):
            for extra in ([], ["absolute-path"], ["format={.}"], ["and=x"]):
                check([*files, "print0", "extension=" + ext, *extra], "", ".", cwd=suffixes)
        for extra in (["and="], ["and=", "and=part[1234]", "and="], ["and=", "exact"],
                      ["and=part", "fixed-strings"], ["min-depth=2"], ["min-depth=0"]):
            check([*files, *extra], "", ".", cwd=flat, lookups=(0, 96))

        # Force path and pending-name storage to grow beneath siblings.
        # A followed cycle must stop at the ancestor, but both aliases count.
        tree = Path(tmp) / "nested"
        deep = tree / "src"
        deep.mkdir(parents=True)
        (tree / "other").mkdir()
        (tree / "other/second.RS").touch()
        for i in range(6):
            (deep / "peer.rs").touch()
            deep = deep / (str(i) + "x" * 90)
            deep.mkdir()
        for name in (
            ".rs", "..rs", "a.Rs", "a.rs.bak", "a.rſ", "a.K", "a.r+", "a.r*",
            "a.É", "a.", "a.TAR.GZ", "tar.gz", "a\n.rs", "a\nb.rs", "a.rs\n",
            os.fsdecode(b"a\xff.rs"), os.fsdecode(b"\xffa.rs"),
        ):
            (deep / name).touch()
        (deep / "run.rs").write_bytes(b"abc")
        (deep / "run.rs").chmod(0o755)
        (deep / "dir.rs").mkdir()
        (deep / "dir.rs/child.RS").touch()
        (deep / "link.rs").symlink_to("run.rs")
        (deep / "broken.rs").symlink_to("absent")
        (deep / "back").symlink_to(os.path.relpath(tree / "src", deep))
        for alias in ("copy", "mirror"):
            (tree / alias).symlink_to("src")
        scan = ["threads=1", "hidden", "no-ignore", "print0"]
        for ext in (".RS", "..tar.gz", "r+", "r*", "", "é", "k", "rſ"):
            check([*scan, "case-sensitive", "extension=" + ext], "", "./src", "other/", cwd=tree)
        for options in (
            ["type=f"], ["type=l"], ["type=d", "prune"], ["type=e"], ["type=x"],
            ["size=3b"], ["follow", "size=3b"], ["follow", "type=l"],
            ["follow", "type=f", "one-file-system"], ["follow", "exclude=dir.rs/"],
            ["follow", "type=e", "type=f"], ["absolute-path", "extension=tar.gz"],
            ["hyperlink=always", "format={}|{/}|{//}"], ["max-depth=2", "and=peer"],
        ):
            check([*scan, "extension=rs", *options], "", "src/", "./other", "copy", cwd=tree)
        check([*scan, "follow", "full-path", "extension=rs"], r"/(copy|mirror)/", ".", cwd=tree)
        check([*scan, "search-path=other", "search-path=./mirror", "extension=rs"], cwd=tree)
        check([*scan, "extension=rs"], "", str(tree / "src"), "other", "other", cwd=tree)

        # Cross rule types at three depths. A closer VCS rule cannot
        # override an applicable fd-specific rule from a parent.
        policy = Path(tmp) / "policy"
        inner = policy / "src" / "inner"
        inner.mkdir(parents=True)
        (policy / ".git").mkdir()
        for folder in [policy, inner.parent, inner]:
            for name in ("#note", "!local", "keep.rs", "omit.rs", "keep.txt", "demo.oil"):
                (folder / name).touch()
        (policy / ".fdignore").write_text("\\#note\n*.rs\n!keep.rs\n")
        (policy / ".gitignore").write_text("*.txt\n!omit.rs\n")
        (inner.parent / ".ignore").write_text("\\!local\n!keep.txt\n!omit.rs\n")
        (inner / ".fdignore").write_text("!omit.rs\nkeep.rs\n!\\#note\n")
        (inner / ".gitignore").write_text("!\\!local\nkeep.txt\n")
        for flags in ([], ["no-ignore-vcs"], ["no-ignore-parent"], ["no-ignore"]):
            check(["threads=1", "type=f", *flags], "", ".", cwd=policy)
            check(["threads=1", "type=f", *flags], "", "src/inner", cwd=policy)
            check(["threads=1", "type=f", *flags], cwd=inner)

        # A leading BOM is metadata only on the first line. A bare !
        # includes hidden names and can be overridden by a later rule.
        repo = Path(tmp) / "repo"
        nested = repo / "child"
        (nested / ".git/info").mkdir(parents=True)
        (repo / ".git/info").mkdir(parents=True)
        for directory in (repo, nested):
            for name in ("a.c", "a.o", "a.rs", "a.txt", ".hidden", "!"):
                (directory / name).touch()
        for name in (".ignore", ".fdignore", ".gitignore"):
            rules = repo / name
            for contents in ("\ufeff*.o\n", "\ufeff*.o\n\ufeff*.c\n", "!\n", "*.o\n!  \n",
                             "!\n*.o\n", "!/\n", "\\!\n", "!\n*\n"):
                rules.write_text(contents)
                check(["type=f"], cwd=repo)
            rules.unlink()
        (repo / ".gitignore").write_text("*.o\n")
        (repo / ".git/info/exclude").write_text("*.rs\n")
        for flags in ([], ["no-require-git"], ["no-ignore-vcs"], ["no-ignore-parent"]):
            check(["type=f", *flags], cwd=repo)

        # Reproduce the .git file and shared commondir of a linked
        # checkout with no git invocation or dependency on a real repo.
        (nested / ".git/info").rmdir()
        (nested / ".git").rmdir()
        meta = Path(tmp) / "metadata"
        meta.mkdir()
        shared = Path(tmp) / "shared"
        (shared / "info").mkdir(parents=True)
        (shared / "info/exclude").write_text("*.c\n")
        for gitdir in (str(meta), "../metadata", "../missing"):
            (nested / ".git").write_text(f"gitdir: {gitdir}\n")
            for common in (str(shared), "../shared", "../missing"):
                (meta / "commondir").write_text(common + "\n")
                for flags in ([], ["no-require-git"], ["no-ignore-vcs"], ["no-ignore"]):
                    check(["type=f", *flags], cwd=repo)
        (nested / ".git").write_text(f"gitdir: {meta}\n")
        for base, pattern in ((repo, "*.txt"), (meta, "*.c")):
            (base / "common/info").mkdir(parents=True)
            (base / "common/info/exclude").write_text(pattern + "\n")
        for common in ("common", "./common"):
            (meta / "commondir").write_text(common + "\n")
            check(["type=f"], cwd=repo)

        # A cycle is local to a branch. A repeated explicit root must be
        # searched again even if an earlier root visited exactly that inode.
        check([*scan, "follow", "type=f"], "", "copy", "mirror", "copy", cwd=tree)

        # A large search can be streamed by fd in any order. Verify each
        # name and delimiter across more than two output buffer flushes.
        many = root / "many"
        many.mkdir()
        for i in range(2017):
            (many / str(i)).touch()
        native = subprocess.run(["fd", "-0"], cwd=many, env=env, capture_output=True,
                                timeout=10, check=True)
        engine = subprocess.run([binary, "print0", "--"], cwd=many, env=env,
                                capture_output=True, timeout=10, check=True)
        assert engine.stdout.endswith(b"\0")
        assert sorted(native.stdout.split(b"\0")) == sorted(engine.stdout.split(b"\0"))
        count += 1

        # With one worker we can check exact discovery order, including
        # the first thousand entries when the next match forces streaming.
        for limit in (999, 1000, 1001, 2000, 2001):
            check([*scan, f"max-results={limit}"], cwd=many)
        check(scan, cwd=many)
        env["LS_COLORS"] = "di=1;32:fi=35"
        check([*scan, "color=always"], cwd=many)
        check([*scan, "color=always", "hyperlink=auto"], cwd=many)
        env.pop("LS_COLORS")

        # Shuffle creation order and vary record sizes to cross directory
        # read and output buffer boundaries independently of the result count.
        rng = random.Random(391)
        wide = Path(tmp) / "wide"
        wide.mkdir()
        for i, value in enumerate(rng.sample(range(1200), 1200), 1):
            prefix = rng.choice(("-", "src ", "α", "line\n"))
            name = f"{prefix}{value:04}-" + "a" * rng.randrange(170) + rng.choice((".rs", ".RS"))
            (wide / name).write_bytes(b"x" * (value % 10))
            if i in (999, 1000, 1001):
                check([*scan, "type=f", "extension=rs", "strip-cwd-prefix=always"], cwd=wide)
        (wide / "sub").mkdir()
        (wide / "sub/.kept.rs").touch()
        (wide / "sub/alias.rs").symlink_to(".kept.rs")
        (wide / "empty.rs").mkdir()
        (wide / "missing.rs").symlink_to("absent")
        (wide / ".broken.rs").symlink_to("also-absent")
        (wide / "after.rs").touch()
        for options in (
            [], ["format={}|{/}|{.}"], ["path-separator=::"], ["hyperlink=always"],
            ["hyperlink=always", "format={/}"], ["absolute-path"], ["type=f", "size=+1b"],
            ["follow", "extension=rs"], ["exclude=*1*"], ["max-results=1000"],
        ):
            check([*scan, *options], "", "./wide", "wide/sub/", cwd=Path(tmp))
        check(["threads=1", "no-ignore", "hidden"], cwd=wide)
        check([*scan, "type=f", "extension=rs"], "", "wide", "wide", cwd=Path(tmp))
        # Dangling links are reported during enumeration with -L. This
        # affects both streaming order and which entries reach a limit.
        for extra in ([], ["max-results=1"], ["max-results=2"], ["exclude=missing.rs"],
                      ["min-depth=1"], ["exact-depth=1"], ["type=l"], ["type=f", "size=0b"]):
            check(["threads=1", "print0", "follow", *extra], cwd=wide)
        with open("/dev/full", "wb") as full:
            failed = subprocess.run([binary, *scan, "--"], cwd=wide, env=env, stdout=full,
                                    stderr=subprocess.PIPE, timeout=5)
        assert failed.returncode == 1 and b"stdout write failed" in failed.stderr, failed
        # More subtrees than queue slots. Local rules disagree across
        # siblings and some descend into a new repository.
        jobs = Path(tmp) / "jobs"
        (jobs / ".git").mkdir(parents=True)
        (jobs / ".gitignore").write_text("outer.txt\n")
        (jobs / ".fdignore").write_text("*.skip\n")
        for i in range(32):
            branch = jobs / f"branch{i:02}"
            sub = branch / "sub"
            sub.mkdir(parents=True)
            (branch / ".rendezvous").touch()
            (branch / ".ignore").write_text("left.rs\n" if i % 2 else "right.rs\n")
            if i % 3 == 0:
                (branch / ".git").mkdir()
                (branch / ".gitignore").write_text("inner.txt\n")
            if i % 4 == 0:
                (sub / ".fdignore").write_text("!keep.skip\n!left.rs\n")
            for name in ("left.rs", "right.rs", "keep.skip", "outer.txt", "inner.txt",
                         "two\nlines", os.fsdecode(b"bad\xff")):
                (sub / name).touch()
            for j in range(40):
                (branch / f"file{j:02}.RS").write_bytes(b"x" * (j % 3))

        def low_descriptors():
            _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
            resource.setrlimit(resource.RLIMIT_NOFILE, (7, hard))

        def parallel(cwd, options=(), *args, observe=False, limited=False, limits=()):
            nonlocal count

            def run(program, workers, *extra, limit=None):
                flags = ["print0", f"threads={workers}", *options]
                if limit is not None:
                    flags.append(f"max-results={limit}")
                if program == "fd":
                    flags = ["--" + flag for flag in flags]
                result = subprocess.run(
                    [program, *extra, *flags, "--", *args], cwd=cwd, env=env, timeout=10,
                    capture_output=True, preexec_fn=low_descriptors if limited and program == binary else None,
                )
                assert not result.stdout or result.stdout.endswith(b"\0"), result
                assert b"Sanitizer:" not in result.stderr and b"runtime error:" not in result.stderr, result
                return result.returncode, Counter(result.stdout.split(b"\0")[:-1])

            # Compare multisets, retaining duplicate roots and newlines in names.
            reference = run("fd", 1)
            for workers in (1, 2, 8):
                assert run("fd", workers) == reference, (cwd, options, args, workers)
                for mode in ([], ["--test-unknown"]):
                    probe = [f"--test-workers={workers}"] if observe else []
                    actual = run(binary, workers, *probe, *mode)
                    assert actual == reference, (cwd, options, args, workers, actual, reference)
                    count += 1
                # A racing limit may select different paths. Check the
                # exact size and multiplicity against the complete walk.
                for limit in limits:
                    for program in ("fd", binary):
                        status, paths = run(program, workers, limit=limit)
                        assert status == 0 and sum(paths.values()) == limit, (workers, limit, program)
                        assert not paths - reference[1], (workers, limit, program)
                    count += 1
            if observe:
                assert run(binary, 9999, "--test-workers=8") == reference

        parallel(jobs, observe=True, limits=(1, 17, 999, 1000, 1001))
        parallel(jobs, ["show-errors"], limited=True)
        parallel(jobs, ["no-ignore", "type=f", "extension=rs", "size=+1b"])
        parallel(jobs, ["no-ignore", "hidden", "max-results=0"])
        parallel(jobs, ["type=f", "exact"], "left.rs")
        parallel(jobs, ["prune"], "sub|left")
        parallel(jobs, ["max-depth=2", "min-depth=2", "format={}|{/}|{//}"])
        parallel(jobs, ["absolute-path", "hyperlink=always", "color=always"])
        parallel(jobs, ["quiet"], "left")
        parallel(jobs, ["quiet"], "missing")
        parallel(jobs, ["quiet", "max-results=1"])
        parallel(jobs, [], "[")
        parallel(jobs, [], "", "absent")
        parallel(jobs, [], "", "absent", "branch04", "branch02/", "branch04")
        parallel(tree, ["follow", "type=f", "one-file-system", "hidden"], "", "copy", "mirror", "copy")
        parallel(tree, ["follow", "full-path", "extension=rs"], r"/(copy|mirror)/")
        parallel(tree, ["follow", "exclude=dir.rs/"])
        parallel(wide, ["follow", "hidden", "no-ignore"], limits=(1, 1001))
        parallel(wide, ["format={}|{/}|{.}", "absolute-path"], "", ".", "sub")
        parallel(policy, ["type=f"])
        parallel(policy, ["no-ignore-parent"], "", "src")
        parallel(root, ["ignore-file=custom", "ignore-contain=foo.rs"])
        for workers in (2, 8):
            check([f"threads={workers}", "list-details"], cwd=policy)
            with open("/dev/full", "wb") as full:
                failed = subprocess.run([binary, f"threads={workers}", "--"], cwd=jobs, env=env,
                                        stdout=full, stderr=subprocess.PIPE, timeout=5)
            assert failed.returncode == 1 and failed.stderr.count(b"stdout write failed") == 1, failed
        print(f"{count} fd parity checks passed")


if __name__ == "__main__":
    verify()
