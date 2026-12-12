"""Compare real Linux directory walks with fd under a private fixture."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from tempfile import TemporaryDirectory


def write(path, data=b""):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def targets():
    runners = [[sys.argv[1]]]
    if len(sys.argv) > 2:
        runners.append(sys.argv[2:])
    return runners


def compare(cases, unordered=False, ls_colors=None, time_style=None, stream=False):
    runners = targets()
    env = dict(os.environ, LC_ALL="C", TZ="UTC", NO_COLOR="1", HOME=os.getcwd(), XDG_CONFIG_HOME=os.getcwd())
    if time_style is None:
        env.pop("TIME_STYLE", None)
    else:
        env["TIME_STYLE"] = time_style
    if ls_colors is None:
        env.pop("LS_COLORS", None)
    else:
        env["LS_COLORS"] = ls_colors
    for args in cases:
        delimiter = b"\0" if "-0" in args or "-I0" in args or "--print0" in args else b"\n"
        def run(command):
            result = subprocess.run([*command, *args], capture_output=True, env=env,
                                    timeout=15, stdin=subprocess.DEVNULL)
            if stream:
                assert not result.stderr and (not result.stdout or result.stdout.endswith(delimiter))
            output = sorted(result.stdout.split(delimiter)) if unordered or stream else result.stdout
            return result.returncode, output

        expected = run(["fd"])
        for runner in runners:
            got = run([*runner, "--stream"] if stream else runner)
            if got != expected:
                raise AssertionError((runner, args, got[0], expected[0],
                                      got[1][-210:], expected[1][-210:]))
    print(f"Verified {len(cases)} fd comparisons on {len(runners)} Linux target(s)")


def interface():
    write("src/code")
    Path("src/back").symlink_to("..")
    for runner in targets():
        for flag in ["--help", "-h", "--version", "-V"]:
            info = subprocess.run([*runner, flag], check=True, capture_output=True, timeout=15)
            assert b"ofd" in info.stdout and not info.stderr
            if flag in ["--help", "-h"]:
                assert all(word in info.stdout for word in [
                    b"--show-errors", b"--format", b"--owner", b"--list-details", b"--batch-size", b"--stream",
                ])
        loop = subprocess.run([*runner, "-IL", "--show-errors"], check=True,
                              capture_output=True, timeout=15)
        assert b"cycle" in loop.stderr and b"src/back" in loop.stderr
        expanded = subprocess.run([*runner, "-I", "-E", "{a,b}" * 20],
                                  capture_output=True, timeout=15)
        assert expanded.returncode == 2 and b"ignore" in expanded.stderr
    compare([["--show-errors"], ["-IL", "--show-errors"], ["-L", "--show-errors", "-tf"]])


def write_failures():
    write("a/first")
    write("b/second")
    Path("loop").mkdir()
    Path("loop/back").symlink_to(".")
    for runner in targets():
        def check(args, status, out=b"", err=b"", closed=None):
            result = subprocess.run([*runner, "-I", *args], capture_output=True, timeout=15,
                                    preexec_fn=None if closed is None else lambda: os.close(closed))
            assert (result.returncode, result.stdout, result.stderr) == (status, out, err), result

        for args in (["--help"], ["--version"], ["", "a"], ["-l", "", "a"],
                     ["--stream", "-0", "", "a", "missing"]):
            check(args, 2, closed=1)
        # Closing an unused descriptor must not turn a search into a write error.
        check(["--stream", "-q", "", "a"], 0, closed=1)
        check(["--stream", "absent", "a"], 0, closed=1)
        check(["", "a"], 0, b"a/first\n", closed=2)

        def diagnostic(args, status, message, out=b"", flushed=b""):
            check(args, status, out, message)
            check(args, 2, flushed, closed=2)

        missing = b"ofd: invalid search root\n"
        diagnostic(["-Cmissing"], 1, b"ofd: invalid base directory\n")
        diagnostic(["-a", "", "missing"], 1, missing)
        diagnostic(["-q", "", "missing", "a"], 0, missing)
        diagnostic(["-L", "--show-errors", "", "loop"], 0, b"ofd skipped symlink cycle at loop/back\n")
        # Both rewritten paths fail the metadata lookup. Report only the first.
        diagnostic(["-l", "--path-separator=::", "", "a", "b"], 1,
                   b"ofd: cannot access detailed listing path\n")
        roots = ["", "a", "b", "missing", "a"]
        diagnostic(roots, 0, missing, b"a/first\na/first\nb/second\n")
        # A failed diagnostic leaves the first complete record visible and
        # stops before the buffered second record or the last root can appear.
        stream = ["--stream", "-0", *roots]
        diagnostic(stream, 0, missing,
                   b"a/first\0b/second\0a/first\0", flushed=b"a/first\0")

        # Inherit Python's ignored SIGPIPE so the write returns EPIPE.
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as broken:
            command = [*runner, "-I", *stream]
            result = subprocess.run(command, stdout=broken, stderr=subprocess.PIPE,
                                    restore_signals=False, timeout=15)
            assert (result.returncode, result.stderr) == (2, b""), result
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=broken,
                                    restore_signals=False, timeout=15)
            assert (result.returncode, result.stdout) == (2, b"a/first\0"), result

        # Force getcwd to fail without relying on directory permissions.
        parent = Path.cwd()
        Path("gone").mkdir()
        os.chdir("gone")
        try:
            (parent / "gone").rmdir()
            diagnostic(["-a"], 1, b"ofd: cannot read working directory\n")
        finally:
            os.chdir(parent)


def regular():
    write("c/aaa.rs", b"abc")
    write("c/bb.RS")
    write("c/.rs")
    write("c/d/one.tar.GZ", b"def")
    write("c/d/Two.Rs", b"more")
    write("c/.hidden/Rs.tar.gz")
    write("z.md")
    write("c.a")
    write("c-z")
    write("a!/file")
    write("-flag")
    write("-path/entry")
    write("c/line\nbreak")
    write("odd-\udcfe")
    write("partial-\udce1\udc80")
    write("broken-\udcf0\udc80\udc80")
    write("unicode-Ω🙂")
    write("a file")
    write(".file.rs")
    write(".extra/next")
    write("x/alpha")
    write("x/[x2].rs")
    write("x/-leading")
    Path("x/alpha").chmod(0o755)
    Path("empty.rs").mkdir()
    Path("alias").symlink_to("c")
    Path("missing").symlink_to("gone")
    Path("link.rs").symlink_to("c/aaa.rs")
    Path("c/d/loop").symlink_to("../..")
    os.mkfifo("pipe")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind("socket")
        cases = [
            [], ["-H"], ["-u"], ["-HI"], ["-I", "", "."], ["--no-ignore", "", "c/"],
            ["-j", "1", "-H", "-I", "-t", "f", "", "."],
            ["--threads=1", "-H", "-I", "-t", "f", "-e", "rs", "", "."],
            ["-HI", "-0"], ["-0", "--strip-cwd-prefix"], ["--strip-cwd-prefix=never"],
            ["--print0", "", "c", "x"], ["--path-separator=::", "", "."],
            ["-HI", "--no-hidden"], ["-e", "rs"], ["-HIe.rs"], ["-HIe", "..rs"],
            ["-H", "--extension=.tar.gz"], ["-e", "RS", "-emd"], ["-s", "-e", "rs"],
            ["-I", "", "alias"], ["-I", "", "x", "c", "x"], ["-I", "", "c", "gone"],
            ["-I", "", "gone"], ["-I", "", "z.md"], ["-I0", "", "x"],
            ["-L"], ["-L", "-tf"], ["-Lt", "l"], ["-L", "-td"], ["-L", "-te"],
            ["-d1"], ["--exact-depth", "2"], ["--min-depth=2", "--max-depth=2"],
            ["--min-depth=2", "-d", "1"], ["-d0"], ["--prune", "c"], ["-L", "--no-follow"],
            ["-q", "none"], ["--has-results", "aaa"], ["-q", "hidden"], ["-qH", "hidden"],
            ["--exact", "aaa.rs"], ["-F", "[x2]"], ["-F", "--", "-leading"],
            ["-g", "a*.?s"], ["--glob", "*.rs"], ["-g", "??.??"], ["-gs", "*.rs"],
            ["^a"], [r"\.rs$"], ["^a.*s$"], [".*"], ["^$"], ["Rs"], ["-i", "Rs"],
            ["-i", "-s", "aaa.RS"], ["-s", "-i", "AAA.RS"], ["-j0"], ["-t", "xyz"],
            ["--max-depth=bad"], ["--extension"], ["--strip-cwd-prefix", "", "c"],
        ]
        for name in ["file", "directory", "empty", "executable", "pipe", "socket",
                     "block-device", "char-device", "symlink"]:
            cases.append(["--type", name])
        cases.extend([["-tf", "-td"], ["-tf", "-te"], ["-td", "-te"],
                      ["-tf", "-tl"], ["-t", "executable", "-td"]])
        compare(cases)


def matching():
    for name in ["lib07.rs", "src/MOD42.RS", "src/mod7.rs", "src/lib03.js", "libTest2",
                 "libtest", "main.rs", "tests/main-test.rs", "src/MAIN-test.rs", "one1",
                 "TWO22", "three3", "log-2026.gz", "log-123.gz", "drop-2026.gz",
                 "part-1a.csv", "part-2b.tsv", "part-4c.csv", "part-3d.md", "README.MD",
                 "Readme.MD", "readme.md", "run-01.log", "run-003.log", "run-02.LOG",
                 "[ci]-dev+", "dev+build", "Z", "a", "ab", "abb", "aba", "ba", "BBB",
                 "123", "a-1", "a_1", ".hidden", "a" * 240]:
        write(name)
    compare([
        [r"^(lib|mod)[0-9]{2}\.rs$"], ["-s", r"^main(-test)?\.rs$"],
        ["^log-", "--and", "[0-9]{4}", "--and", r"\.gz$"],
        ["--and", "^log-"], ["-F", "dev+", "--and", "[ci]"], ["^lib", "--and=Test"],
        ["-g", "part-[1-3]?.{csv,tsv}"], ["-g", "*.log", "--and", "run-??.*"],
        ["-g", "[!A-Z]*"], ["-g", "[A-Z]*"], ["-g", "[!AB]*"], ["-gs", "[!A-Z]*"],
        ["-s", r"^(?i:readme)\.MD$"], ["-g", "--regex", r"^(one|two)\d+$"],
        [r"^\w+-\d+$"], [r"^\D+\d+$"], [r"^\S+$"], [r"^\s+$"],
        ["^(a|b|ab){1,3}$"], ["^(?:ab|b){0,2}$"], ["^a{0}b+$"], ["^a{2,}$"],
        ["^(a?)*$"], ["^(a*|b?)+$"], ["^(a|aa)*b$"], ["^((ab)?|ba)+$"],
        ["^a[^0-9]+$"], ["^a[-_]1$"], ["^[a-zA-Z]{1,3}$"],
        ["[z-a]"], ["["], ["("], ["a)"], ["*abc"], [r"\h"], ["a{3,2}"],
        ["-g", ".hidden"], ["--exact", ".hidden"], [r"^\."], ["-H", r"^\."],
        [r"^\.{2,}"], [r"^\.*\w"], [r"^\.(a*|b?)"], [r"^\.foo|bar"],
        ["-g", "--exact", "a"], ["-F", "-g", "a"], ["-F", "--regex", "^a"],
    ])


def literal_basenames():
    for name in ["a", "aaa", "aab", "aaab", "aAaAB", "aaab.txt", "aaab.TXT",
                 "aab.txt.bak", "aabXtxt", "aab$", "^aab", "aab*", "[aab]",
                 "aab\n", "aab\t.txt", "aab\udcff", "\udcffaab", "ſk", "SK", "sk",
                 "ſk.rs", "ok.rſ", "ok.RS", "ok.rs", ".rs", "deep/aab", "deep/other",
                 "a" * 252 + "aab"]:
        write(name)
    compare([
        ["aab"], ["-s", "aab"], ["-i", "AAB"], ["^aab"], ["aab$"], ["^aab$"],
        [r"\.txt$"], [r"^aab\$"], [r"\^aab$"], [r"aab\*"], [r"aab\x2etxt$"],
        ["-F", "[aab]"], ["-F", "^aab"], ["-F", "aab$"], ["--exact", "aab*"],
        ["-g", "*aab*"], ["-g", "*aab"], ["-g", "aab*"], ["-g", "aab"],
        ["-g", r"aab\*"], ["-g", "*a?b*"], ["-H", "-g", "*.rs"], ["-g", "*.RS"],
        ["-F", "sk"], ["--exact", "sk"], ["^sk"], ["sk$"], ["-g", "sk"],
        ["-F", "a" * 252 + "aab"], ["-F", "a" * 253 + "aab"],
        ["-0", "aab"], ["-q", "aab"], ["-q", "missing"], ["-e", "txt", "aab"],
        ["-F", "aab", "--and", "txt"], ["-E", "deep", "aab"], ["-p", "deep"],
    ])


def literal_words():
    # Exercise all word widths and the first bytewise width. The backtick
    # differs from @ by the same bit as lowercase and uppercase letters.
    cases = []
    for size in range(1, 10):
        text = "ab@7c_de9"[:size]
        for name in [text, text.upper(), "p" + text, text + "q", "p" + text + "q",
                     text.replace("@", "`"), "\udcff" + text]:
            write(name)
        cases.extend([["--exact", text], ["-g", "*" + text], ["-sg", text + "*"],
                      ["-iF", text.upper()]])
    write("short/a")
    write("short/ſK")
    write("short/sk")
    compare(cases + [
        ["-HI", "-tf", "-g", "*a", "short"], ["-g", "*sk"], ["-i", "SK$"],
        ["-s", "ab@7c_de$"], ["-0", "-g", "*ab@7c_de"], ["-g", "*ab@7c_de*"],
    ])


def cached_patterns():
    # Reuse the same transitions with different previous word and newline
    # contexts, invalid bytes, multiple roots and an active ignore file.
    for name in ["foo", "foo.bar", "afoo", "a-foo", "1foo", "_foo", "foo1", "foo-",
                 "x\rfoo", "x\nfoo", "x\r\nfoo", "foo\r\nbar", "foo\nbar", "foo\rbar",
                 "foo\udcff", "\udcfffoo", "ſample", "sample", "src/foo", "src/bar",
                 "src/log-01.rs", "src/log-02.txt", "src/log-03.RS", "skip/foo"]:
        write(name)
    write("skip/.ignore", b"foo\n")
    for size in [1, 79, 80, 81, 127, 128, 129, 240]:
        write("a" * size)
    compare([[pattern] for pattern in [
        r"\bfoo\b", r"\Bfoo", r"foo\B", r"\Afoo\z", r"(?m)^foo$", r"(?mR)^foo$",
        r"(?mR)^bar", r"^(?:foo|bar|qux)$", r"^(a?)*$", r"(?i)^(sa|fo).+",
        # More distinct states or queued PCs than the bounded cache holds.
        r"^a{128}$", r"a{80}$", r"^a{128}x?$|foo",
    ]])
    compare([
        ["--search-path=src", "--search-path=skip", r"(foo|log-\d+)"],
        ["-g", "log-0[1-3].{rs,txt}"], ["-I", "-e", "rs", r"^log-0[13]"],
        ["-0", "-tf", r"(?m)^(foo|bar)$"], ["-q", "^(ab|c)+$"],
    ])


def unicode_names():
    for name in ["Δλ.rs", "ΛΣ.rs", "src/λx.rs", "λλλ.rs", "测试.rs", "café.txt", "CafÉ.TXT",
                 "mod.rs", "mod.RS", "MOD.rs", "module.rſ", "module.rS", "foo.K", "foo.K",
                 "app-Élan", "abc-δ", "δ-app", "é-doc", "usr_01-例", "É", "é", "Ω", "中",
                 "٣", "🙂", "ab", "ſ", "K", "ß", "a\udcfe", "\udcfe", "\udcfeab"]:
        write(name)
    compare([
        ["-s", r"^\p{Greek}{2}\.rs$"], ["-i", r"^CAFÉ\.txt$"], ["-s", "^mod", "-e", ".RS"],
        ["-s", r"^(?-u:\w+)-\p{L}+$"], ["-s", r"^\p{Letter}$"], [r"^\pL$"],
        [r"^\P{L}$"], [r"^\p{Nd}$"], [r"^\d$"], [r"^\D$"], [r"^\w$"], [r"^\W$"],
        [r"^\s$"], [r"^\S$"], ["^.$"], ["^..$"], ["."], ["é"], ["É"], ["^k$"],
        ["^S$"], ["^s$"], ["-F", "é"], ["-g", "?"], ["-g", "??"], ["-g", "é"],
        ["-e", "k"], ["-e", "K"], ["-e", "rſ"], ["-e", "rs"],
        [r"^\p{BadProperty}$"], [r"\p{Greek"], [r"\p{}"],
    ])


def regex_escapes():
    for name in ["A", "a", "B", "b", "z", "Z", "AA", "aA", "Ä", "ä", "λ", "Λ",
                 "β", "δ", "🙂", "🙂🙂", "١", "0", "5", "\U0010ffff", "\udcff",
                 "a\nb", "a\tb", "a b", "line\r\n", ".dot", "file.rs", "fileXrs",
                 "a+b", r"\x41", "\\", "[", "]", "-", "^", "&", "|", "(", "{", "*",
                 "\a", "\t", "\n", "\v", "\f", "\r", "\x1b", "\x7f"]:
        write(name)
    compare([[pattern] for pattern in [
        r"^\x41$", r"^\x61$", r"^\x7A$", r"^\u00C4$", r"^\u00E4$",
        r"^\U0001F642{2}$", r"^\x{1f642}+$", r"^\u{03BB}$", r"^\U{3bb}$",
        r"^\x{00000000000000000041}$", r"^\x{10ffff}$", r"^\x00$", r"^\xFF$",
        r"^a\x2bb$", r"file\x2ers$", r"^\\x41$", r"^\x5c$", r"^\x2e", r"^[\x2e]",
        r"^a[\t\n ]b$", r"^\a$", r"^\v$", r"^\f$", r"line\r\n$", r"^[\a-\r]$",
        r"^[\x41-\x5A]$", r"^[a-\x7a]$", r"^[\u03b1-δ]$", r"^[\x00-\x1f\x7f]$",
        r"^[\x2d\x5d\x5e\x5b\x5c]$", r"^[\]\[\-\^\\]$", r"^[\x61-\x7a&&[^\x62]]$",
        r"^[\p{Greek}\d_]$", r"^[\P{Letter}]$", r"^[\pL\p{Nd}]$",
        r"^[\p{Greek}&&[^\u03bb]]$", r"^(?-u:[\d])$", r"^(?-u:[\w])$",
        r"\x", r"\x2", r"\xGG", r"\u123", r"\U00110000", r"\uD800",
        r"\x{}", r"\x{110000}", r"\x{10000000000000041}", r"\u{DC00}", r"\U{42",
        r"[\x7a-a]", r"[\d-\x41]", r"[\x41-\w]", r"[\x]", r"[\b]", r"[\q]",
        r"[\p{BadProperty}]", r"(?-u:[\pL])", r"(?-u:\pL)",
    ]])
    compare([
        ["-i", r"^\x41$"], ["-s", r"^\u{3BB}$"], ["-H", r"^\x2edot$"],
        [r"^\x61", "--and", r"\x41$"], ["-F", r"\x41"], ["--exact", r"\x41"],
        ["-g", r"\\x41"],
    ])


def boundaries():
    for name in ["foo", "FOO", "x-foo-bar", "foo_", "foo2", "FOO1", "Foo.Bar",
                 "éfoo", "éFOO", "fooé", "🙂foo", "e\u0301foo", "中", "٣",
                 "foo\udcfe", "\udcfefoo", "\udcfe", "a\nfoo\n", "src/foo.rs"]:
        write(name)
    compare([[pattern] for pattern in [
        r"\Afoo\z", r"\bfoo\b", r"\Bfoo", r"foo\B", r"\<foo\>",
        r"\b{start}foo", r"foo\b{end}", r"\b{start-half}foo", r"foo\b{end-half}",
        r"\b{2}foo", r"(\b|\B)*foo", r"^\B", r"\B$", r"^\b", r"\b$",
        r"(?-u:\b)foo", r"foo(?-u:\B)", r"(?-u:^\B)", r"\b{other}", r"\Z",
    ]])
    compare([["-p", r"\bsrc\b", "--and", r"foo\.rs\z"], ["-s", r"\bfoo\b"]])


def regex_modes():
    for name in ["foo", "Foo", "FOO", "FooBar", "FOObar", "fooBAR", "foobar",
                 "x\nfoo", "foo\rbar", "foo\r\nbar", "x\rfoo", "x\nFOO\ny",
                 "Foo\nBAR", "éfoo", "fooé", "aaab", "abb", "xaab"]:
        write(name)
    compare([[pattern] for pattern in [
        "(?i)^FOO$", "(?-i)^foo$", "(?i:FOO)(?-i:bar)", "(?i)foo(?-i)bar",
        "^(?i:Foo(?-i:B)ar)$", "(?i-m:foo)bar", "(?mi)^foo$", "(?m)^foo",
        "(?mR)^foo$", "(?Rm)^bar", "(?R)foo.bar", "(?sR)foo.*bar",
        "foo.bar", "(?-s)foo.bar", "(?R-s)foo.bar", "(?s:foo.bar)", "(?m-s:^foo$)",
        r"(?m)\Afoo\z", r"(?-u:\b)(?u:foo)", "(?-i:foo)bar",
        "(?U)foo.*", "^a+?b$", "^a??bb$", "a{1,2}?b", "(?:fo)+?o",
        "(?ii)foo", "(?i-i)foo", "(?s-:foo)", "(?-)foo", "(?)foo", "(?t)foo",
    ]])
    compare([["-s", "(?i)foo"], ["-i", "(?-i)foo"], ["(?i)foo", "--and", "(?-i)bar"]])


def dot_names():
    for name in [".foo.", "a.", ".hidden", "...", "..x", "dir/.hidden.", "dir/.foo",
                 ".folder./item", ".folder./.file.", ".folder./.file", ".skip/file"]:
        write(name)
    compare([
        [], ["-I"], ["-H"], ["-td"], ["-tf"], ["-E", "*.tmp"], ["-0", r"foo|item|file"],
        [r"\A\."], [r"\A[.]"], [r"\A\.+"], ["-H", r"\A\."], ["-p", r"\A\."],
    ])


def classes():
    for name in ["abc", "abc123", "123", "café", "δ", "文", "٣", "a_b", "Q", "A",
                 "M", "m", "4", "a", " ", "tab\t", "line\nbreak", "punct-uation", "%$!",
                 "underscore_", "MIXED", "lower", "a1b", "abcDEF012", "βΩ", "汉字"]:
        write(name)
    for name in ["K", "k", "S", "s", "ſ", "K", "Ax", "aX", "1X", "SX", "ſx", "Kx"]:
        write(name)
    compare([[f"^[[:{kind}:]]x$"] for kind in [
        "alpha", "alnum", "ascii", "word", "upper", "lower", "graph", "xdigit", "^alpha", "^punct",
    ]])
    compare([
        ["^[^[:alpha:]]x$"], ["^[^[:punct:]]x$"], ["^[[:alpha:][:punct:]]x$"],
        ["-i", r"^[[:alpha:]]$"], ["-i", r"^[[:^alpha:]]$"], ["-i", r"^[[:ascii:]]$"],
        ["-i", r"^[[:lower:]]$"], ["-i", r"^[[:upper:]]$"], ["-i", r"^[[:word:]]$"],
        ["-i", r"(?-u:^[[:alpha:]]$)"], ["-i", r"(?-u:^[[:^alpha:]]$)"],
    ])
    compare([["-s", f"^[[:{kind}:]]+$"] for kind in [
        "alnum", "alpha", "ascii", "blank", "cntrl", "digit", "graph", "lower",
        "print", "punct", "space", "upper", "word", "xdigit", "^digit",
    ]])
    compare([
        ["^[A-Z&&[^Q]]$"], ["-i", "^[a-z&&[^q]]+$"], ["^[a-z&&[a-c]]+$"],
        ["-s", "^[[:alpha:]_[:digit:]]+$"], [r"^[\d_]+$"], [r"^[\w-]+$"],
        ["^[[:digit:]$"], ["^[a-z&&[^abc]$"],
    ])


def formatting():
    for name in ["app/deep/x.tar.gz", "app/new\nline", "app/.env.local", "-dir/item",
                 "app/..item", "..item", "trailing.", "no-extension", ".env", "...item",
                 "file{1}.txt", "odd-\udcfe", "other/item", "-flag", "empty/folder/entry"]:
        write(name)
    all_fields = "{}|{/}|{//}|{.}|{/.}"
    compare([
        ["-Htf", "--format=" + all_fields], ["--format", all_fields],
        ["--format", "{{}} {{/}} {{{/}}} {unknown} {/.}"],
        ["--path-separator=::", "--format={//}/{/} [{}] {.}"],
        ["--format={/}", "-tf", "-0"], ["--format", all_fields, "-0"],
        ["--format=", "-tf"], ["-q", "--format=found {}", "-etxt"],
        ["--format", all_fields, "", "app"], ["--format", all_fields, "", "."],
        ["--format={}", "--format={/}"], ["--format", "λ {}/{{}} !"],
    ])


def details():
    for size in [0, 999, 1000, 1023, 1024, 1025, 1126, 1127, 9123, 10239,
                 10240, 10241, 1048575, 1048576, 1048577, 1073741823]:
        with open(f"size-{size:010}", "wb") as f:
            f.truncate(size)
    for name in ["-flag", "a file", "a\nb", "a\tb", "raw-\udcfe", "δ", "src/a", "src/a.rs",
                 "src-a", "src/deep/x.rs", "src/target name", "program", "mode"]:
        write(name, b"abc")
    Path("program").chmod(0o4751)
    Path("mode").chmod(0o2644)
    Path("src/deep").chmod(0o1777)
    for i in range(11):
        os.link("program", f"copy-{i}")
    os.mkfifo("pipe")
    Path("alias").symlink_to("src")
    Path("shortcut").symlink_to("src/target name")
    Path("broken").symlink_to("no such file")
    os.utime("mode", ns=(0, 123456789))
    os.utime("program", (4102444800, 4102444800))
    recent = time.time_ns() - 86400 * 1000000000
    os.utime("src/a", ns=(recent, recent))
    # Check the GNU ls contract independently of fd's command construction.
    paths = [os.path.join(root, name) for root, dirs, files in os.walk(".") for name in dirs + files]
    env = dict(os.environ, LC_ALL="C", TZ="UTC", NO_COLOR="1", TIME_STYLE="long-iso")
    expected = subprocess.check_output(["ls", "-l", "-h", "-d", "--color=never", *paths], env=env)
    assert subprocess.check_output(["fd", "-j1", "-Il", "-cnever"], env=env) == expected
    for style in ["iso", "long-iso", "full-iso"]:
        compare([["-j1", "-Il", "-cnever"]], time_style=style)
    compare([
        ["-l"], ["--list-details", "-tf"], ["-ltl"], ["-ltd"], ["-lL"], ["-lL", "-td", "alias"],
        ["-l", "-C", "src"], ["-l", "--search-path=src"], ["-l", "", "src", "alias"],
        ["-l", "-e", "rs"], ["-l", "--strip-cwd-prefix"], ["-l", "--strip-cwd-prefix=auto"],
        ["-l", "--path-separator=::"], ["-l", "unmatched"], ["-l", "--batch-size=0"],
        ["-j1", "-l", "--batch-size=1", "size-"], ["-j1", "-l", "--batch-size", "3"],
        ["-j1", "--batch-size=7", "--list-details"], ["--batch-size=3"], ["-l", "--batch-size=bad"],
        ["-la"], ["-l0"], ["-lq"], ["-l1"], ["-l", "--max-results=0"], ["-l", "--format={}"],
        ["-j1", "-1"], ["-j1", "-tf", "--max-results=5"], ["-j1", "--max-results=8", "-e", "rs"],
    ])


def colors():
    for name in ["src/README.md", "src/mod.RS", "src/cli/run.py", "file", "file.oil",
                 "config.toml", "icon.jpg", "paper.pdf", "obj.o", "a.tar.gz", "LICENSE",
                 "-flag", "odd-\udcfe", "-dir/file.txt", "other/script"]:
        write(name)
    Path("src/cli/run.py").chmod(0o755)
    Path("other/script").chmod(0o755)
    Path("other").chmod(0o1777)
    Path("alias").symlink_to("src")
    Path("invalid").symlink_to("missing")
    os.mkfifo("fifo")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind("sock")
        compare([
            ["-calways"], ["-c", "always", "-0"], ["-L", "--color=always"],
            ["--color=always", "--format={/}"], ["--color=always", "--path-separator=::"],
            ["-calways", "-Csrc"], ["-calways", "-a"], ["-calways", "-tf", "-ers"],
            ["--hyperlink=auto", "-calways"], ["-calways", "--hyperlink=never"],
            ["-calways", "--hyperlink", "--format={}"], ["-calways", "-cnever"],
            ["-cauto"], ["-cnever"], ["-cbad"], ["-calways", "-q"],
        ])


def custom_colors():
    for name in ["src/a.rs", "src/a.RS", "src/a.Rs", "src/run.rs", "plain",
                 "tmp/script", "pkg.tar.gz", "bad-\udcfe", "docs/README.md"]:
        write(name)
    Path("src/run.rs").chmod(0o755)
    Path("tmp/script").chmod(0o755)
    Path("tmp").chmod(0o1777)
    Path("docs").chmod(0o777)
    os.link("plain", "duplicate")
    Path("link").symlink_to("plain")
    Path("broken").symlink_to("absent")
    os.mkfifo("fifo")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind("sock")
        for spec in [
            "", "di=31:fi=32:ln=33:or=34:ex=35:pi=36:so=37:tw=40;36:mh=1;37",
            "di=00:fi=01;35:ln=32:*.rs=38;5;196:*.md=0", "no=31:fi=00:di=00:ln=00",
            "fi=32:ex=0:*.rs=33:*.rs=0", "fi=33:*.rs=35:*.RS=32:ex=",
            "fi=38;5;200;48;2;1;2;3:di=90:*.rs=31;0;4:or=91:ln=0",
            "di=1;22;31:fi=1;31;39;3;4;23:ex=7;8;9;5;3;4;6;2;1;93;104",
            "di=999:fi=invalid:*.md=2;31;44;4:ln=target:or=00",
            "*.gz=33:*.tar.gz=38;2;99;34;0:ow=4;34:tw=4;35:fi=0",
        ]:
            compare([["-calways"], ["-calways", "-L", "-0"]], ls_colors=spec)


def path_modes():
    write("real/src/core/main.rs")
    write("real/src/lib.rs")
    write("real/src/test-run.rs")
    write("real/src/core/test-more.rs")
    write("real/src/core/apples.md")
    write("real/api/v1/event.json")
    write("real/cli/v2/help.json")
    write("real/api/v3/drop.json")
    write("real/sub/file")
    write("real/sub/λ café#1?.md")
    write("real/sub/percent%!'$()")
    Path("alias").symlink_to("real")
    Path("abs").symlink_to(Path("real").resolve())
    Path("chain").symlink_to("alias/src/../sub")
    Path("real/sub/back").symlink_to("../..")
    Path("missing").symlink_to("gone")
    Path("loop").symlink_to("loop")
    compare([
        ["-a"], ["-atf", "", "alias/"], ["-a", "", "abs/src/./core/.."],
        ["-a", "", "chain"], ["-a", "", "loop"], ["-a", "", "missing"],
        ["-a", "--relative-path"], ["-C", "alias", "-a"], ["-Cchain", "-a"],
        ["-a", "-0"], ["-Laptf", "/alias/"], ["-ptf", "/alias/", "alias"],
        ["-aptf", "/real/", "alias"], ["-C", "alias", "-p", "/real/"],
        ["--full-path", r"/(api|cli)/v[12]/[^/]+\.json$"],
        ["-pg", "**/src/**/test-*.rs"], ["-pg", "**/src/**/{lib,main}.rs", "real"],
        ["--hyperlink=always", "--format={/}", "-tf"], ["--hyperlink=always", "-0"],
        ["--hyperlink=always", "--path-separator=::"], ["-C", "alias", "--hyperlink=always"],
        ["--hyperlink=never"], ["--hyperlink=auto"], ["--hyperlink=bad"],
    ])


def roots():
    write(".ignore", b"/app/generated/\n")
    write("app/generated/item")
    write("app/nested/generated/item")
    write("app/left/one")
    write("app/right/two")
    write("app/-option")
    write("app/-sub/file")
    write("app/file")
    write("app/rules", b"one\n")
    write("left/outside")
    compare([
        ["-Capp"], ["-Capp", "-0"], ["-Capp", "--no-ignore-parent"],
        ["-Capp", "--no-ignore-parent", "--ignore-parent", "-tf"],
        ["--base-directory", "app", "-d", "1"], ["-Capp", "--ignore-file=rules"],
        ["-Capp", "--search-path=left", "--search-path=./right", "-tf"],
        ["-Capp", "", "left", "right"], ["-Capp", "--search-path=."],
        ["-Capp", "", "left", str(Path("left").resolve())], ["-Capp", "-C."],
        ["--search-path", "app", "file"], ["--search-path=./app"], ["", "././"],
        ["-td", "--exact-depth", "2", "--search-path", "app", "--search-path", "left"],
        ["--search-path=app", "--strip-cwd-prefix"], ["--search-path=app", "", "left"],
        ["--search-path="], ["", ""], ["-C", ""], ["-Capp/file"], ["-Cmissing"],
    ])


def dates():
    for i, ns in enumerate([0, 1_000_000_000, 1_000_000_001, 1_500_000_000,
                            2_000_000_000, 86_400_000_000_000]):
        name = f"f{i}"
        write(name)
        os.utime(name, ns=(ns, ns))
    Path("link").symlink_to("f1")
    Path("broken").symlink_to("missing")
    compare([
        ["-tf", "--newer=@0", "--older=2099-01-01T00:00:00+04:30"],
        ["--changed-before", "2023-02-29"], ["--changed-before", "2024-02-29"],
        ["--changed-within=@0"], ["-L", "--newer=@0"], ["--older=@1"],
        ["--newer=@1", "--newer=@0"], ["--older=@1", "--older=@2"],
        ["--change-newer-than", "@+1"], ["--change-older-than", "1970-01-02"],
        ["--changed-after", "1970-01-01 00:00:01"], ["--older=1970-01-01 00:00"],
        ["--newer=1970-01-01T00:00:01Z"], ["--newer=1970-01-01T01:00:01+01:00"],
        ["--newer=1970-01-01T00:00:01.000000001Z"], ["--older=1970-01-01T00:00:01.500Z"],
        ["--newer=@-1"], ["--newer=@1.5"], ["--newer=@"], ["--older=1970-01-02T03:04:60Z"],
    ])


def durations():
    now = time.time_ns()
    for age in [30, 190, 1300, 4300, 7700, 41000, 100000, 720000, 4000000, 36000000]:
        mtime = now - age * 1_000_000_000
        name = f"f{age}"
        write(name)
        os.utime(name, ns=(mtime, mtime))
    compare([["--newer=" + span] for span in [
        "1m", "1hour", "1 hour 30 minutes", "2h30m4s", "120mins", "1.5hours",
        "1d", "1week", "1mo", "1 year", "100ms", "2ns", "1us", "1s", "0s", "-1h",
        "+1h", "1d ago", "1.5days", "1h1h", "1m2h", "1.5h5m", "1M", "1", "now", "1day agoago",
    ]])
    compare([["--older", "1d"], ["--older=1h", "--newer=2h"], ["--changed-within", "2wk"],
             ["--changed-within", "-1h"], ["--changed-before=3years"]])


def owners():
    write("dir/file")
    Path("link").symlink_to("dir/file")
    Path("broken").symlink_to("missing")
    uid = os.getuid()
    gid = os.getgid()
    other_uid, other_gid = uid ^ 1, gid ^ 1
    compare([
        ["--owner", str(uid)], [f"-o:{gid}"], ["-o", f"{uid}:{gid}"],
        [f"-o!{uid}"], [f"-o:!{gid}"], [f"-o!{other_uid}:!{other_gid}"],
        [f"-o{other_uid}", f"--owner={uid}"], ["--owner=:"], ["--owner="],
        [f"--owner=+{uid}:+{gid}"], ["-o", f"{uid}:"], ["-L", f"-o{uid}"],
        ["-oroot"], ["-o:root"], ["-o!root:root"], ["-o!"], ["-o1:2:3"],
        ["--owner=4294967296"], ["--owner=:!"], ["-o", "ofd-missing-user-832952"],
    ])


def sizes():
    for name, size in [("empty", 0), ("one", 1), ("below", 999), ("decimal", 1000),
                       ("binary", 1024), ("more", 1025), ("data/sparse", 1 << 32)]:
        write(name)
        with open(name, "wb") as f:
            f.truncate(size)
    os.link("binary", "hardlink")
    os.mkfifo("fifo")
    Path("link").symlink_to("one")
    Path("absent").symlink_to("missing")
    Path("alias").symlink_to("data")
    Path("data/cycle").symlink_to("..")
    compare([
        ["-S+0b"], ["-S0b"], ["-S1B"], ["-S3b"], ["-S-1KiB"], ["-S+1k", "--size", "-1KiB"],
        ["--size=4GiB"], ["-S1KI"], ["-S+1M"], ["-S-1TB"], ["-S1g", "-S2GiB"],
        ["-Ltf", "-S1b"], ["-tlS3b"], ["-tdS+0b"],
        ["--one-file-system", "-Ltf"], ["--one-file-system"], ["-S"], ["-S1"], ["-S1.2g"],
        ["--size=1z"], ["--size=1bB"], ["--size=1kii"], ["--size=1i"], ["--size=kb"],
        ["--max-results=2", "-q"], ["-q", "--max-results=0"], ["-q1"], ["-q", "--max-results=2", "-1"],
        ["--exact-depth=2", "--min-depth=1"], ["-d1", "--exact-depth=1"],
        ["--exact-depth=2", "--exact-depth=1"],
    ])


def ignores():
    write(".git/info/exclude", b"private/\n")
    write(".gitignore", b"*.o\n!keep.o\n")
    write(".ignore", b"\xef\xbb\xbf*.log\r\n/root.txt\n!.private/\n# comment\n\\#ignored\n")
    write(".fdignore", b"!allowed.log\nkeep.o\nsub/**/build/\ntemp-[0-3]?\n")
    write("src/.ignore", b"!keep.log\n")
    write("rules", b"*.tmp\n/drop.txt\n")
    for name in ["src/keep.log", "src/drop.log", "src/allowed.log", "src/drop.txt",
                 "root.txt", "drop.txt", ".private/file", ".private/.secret", "hidden.o",
                 "keep.o", "private/secret", "sub/build/a", "sub/deeper/build/b",
                 "sub/root.txt", "sub/.skip", "#ignored", "temp-1a", "temp-4a",
                 "vendor/one", "vendor/two", "data.tmp", "nested/hidden.o"]:
        write(name)
    Path("nested/.git").mkdir()
    compare([
        [], ["-tf"], ["-tf", "-H"], ["--no-ignore-vcs"], ["-u"], ["-I", "--ignore"],
        ["--no-ignore-vcs", "--ignore-vcs"], ["-uE", "vendor", "--exclude", "*.tmp"],
        ["-E", "src/*.log"], ["-E", "s*/**/build/"], ["--ignore-file=rules"],
        ["-I", "--ignore-file", "rules"], ["-H", "--ignore-contain=.skip"],
        ["--ignore-contain", "missing", "--ignore-contain", ".skip"], ["", "src"],
        ["--no-ignore-parent", "", "src"], ["--no-ignore-parent", "--ignore-parent", "", "src"],
        ["-I", "-E*.log", "-E!allowed.log"], ["--no-require-git"],
    ])


def ignore_alternatives():
    for name in ["src/main.rs", "src/main.o", "src/deep/pkg.tmp", "test/test.o",
                 "test/test.rs", "test/b.log", "lib/main.o", "lib/a.log", "a,b",
                 "foo", "foo.rs", "foo.tmp", "foo.{rs,tmp}", "}", "{", "]q", "[q"]:
        write(name)
    compare([["-tf", "-E", glob] for glob in [
        "*.{o,tmp}", "{src,test}", "{src,test}/**/*.{o,tmp}",
        "*.{rs,{tmp,o}}", "{src,{test,lib}}/*.{rs,o}", "foo{,.rs}",
        r"foo.\{rs,tmp\}", r"{a\,b,foo}", "[{]", "[]]q", "[[]q",
        "{foo", "foo}", "[z-a]", "[", "foo\\", "{}", "/", "",
    ]])
    write(".ignore", b"*.{tmp,{log,o}}\n!{test,lib}/*.o\n")
    write("rules", b"{src,lib}/**/*.{rs,tmp}\n")
    write("test/.fdignore", b"!*.{log,rs}\n")
    compare([[], ["-E", "{test,lib}/"], ["--ignore-file=rules"], ["-I", "--ignore-file=rules"]])


def ancestor_ignores():
    write("repo/.git/info/exclude", b"secret\n")
    write("repo/.gitignore", b"*.o\n")
    write("repo/.ignore", b"/src/nested/pkg.lock\n")
    write("repo/.fdignore", b"/src/*.tmp\n")
    write("repo/src/.gitignore", b"*.local\n")
    for name in ["src/secret", "src/main.o", "src/a.tmp", "src/data.local",
                 "src/nested/pkg.lock", "src/nested/show.tmp", "other/show.tmp"]:
        write("repo/" + name)
    Path("alias").symlink_to("repo/src")
    src = str(Path("repo/src").resolve())
    compare([
        ["", src], ["-a", "", "repo/src"], ["--search-path=" + src],
        ["--no-ignore-parent", "", src], ["--no-ignore-vcs", "", src],
        ["", "alias"], ["-C", "alias"], ["-C", "repo", "", "src"],
        ["-a", "", "alias", "repo/other"], ["", src, "repo/other"],
        ["-C", src, "-0"], ["-C", src, "--no-ignore-parent"],
    ])
    os.chdir("repo/src")
    compare([[], ["-a"], ["--no-ignore-parent"], ["", "."], ["", "../src"]])


def global_ignores():
    write("fd/ignore", b"*.tmp\n")
    write("git/ignore", b"*.o\n")
    write("repo/.git/info/exclude", b"!keep.o\n")
    write("repo/.ignore", b"!keep.tmp\n")
    write("custom", b"!local.tmp\n")
    for path in ["repo/f.o", "repo/f.tmp", "repo/keep.o", "repo/keep.tmp", "repo/a.keep",
                 "outside.o", "outside.tmp", "local.tmp", "other/src.o"]:
        write(path)
    compare([
        ["-tf"], ["-H"], ["--no-ignore-vcs"], ["-I"], ["--no-ignore-parent"],
        ["--no-require-git"], ["-C", "repo"], ["-E", "keep.o"], ["--ignore-file=custom"],
        ["-tf", "", "repo", "other"], ["--no-ignore", "--ignore"],
    ])


def worktrees():
    write("repo/.git", b"gitdir: .metadata/worktrees/dev\n")
    write(".metadata/worktrees/dev/commondir", b"../..\n")
    write(".metadata/info/exclude", b"*.o\n")
    write("repo/.gitignore", b"*.tmp\n")
    for name in ["repo/obj.o", "repo/draft.tmp", "repo/main.c", "outside.o"]:
        write(name)
    compare([["-tf"], ["-Htf"], ["--no-ignore-vcs"], ["-I"], ["--no-require-git"]])
    write("repo/.git", b"gitdir: " + os.fsencode(Path(".metadata/worktrees/dev").resolve()) + b"\n")
    write(".metadata/worktrees/dev/commondir", os.fsencode(Path(".metadata").resolve()) + b"\n")
    compare([["-tf"], ["-C", "repo", "-tf"]])


def ordering():
    for i in reversed(range(999)):
        write(f"key-{i:05}")
    compare([["-j1"]])
    write("one-more")
    compare([["-j1"]])
    write("stream")
    compare([["-j1"]], unordered=True)
    compare([["-j1", "-Il"], ["-j1", "-Il", "--batch-size=300"]])
    for i in range(20):
        write(f"-more/child-{i:04}")
        write(f"-leaf-{i:04}")
    compare([["-j1", "--print0"], ["-j1"], ["-j1", "--format", "{/}"], ["-j1", "-calways"],
             ["-j1", "--path-separator=::"]],
            unordered=True)


def streaming():
    # One match per explicit root fixes discovery order on any filesystem.
    # A later invalid root writes to the same pipe before the final flush.
    # This checks *when* the first complete record arrives without a timer.
    write("z/part000.rs")
    write("a/part000.md")
    write("m/part000.txt")
    roots = ["part000.", "z", "missing", "m", "a", "missing"]
    error = b"ofd: invalid search root\n"
    for runner in targets():
        def merged(*args):
            return subprocess.check_output([*runner, "-I", "-tf", "-F", *args, *roots],
                                           stderr=subprocess.STDOUT, timeout=15)

        assert merged("-0") == error * 2 + b"a/part000.md\0m/part000.txt\0z/part000.rs\0"
        assert merged("--stream", "-0") == b"z/part000.rs\0" + error * 2 + b"m/part000.txt\0a/part000.md\0"
        assert merged("--format=<{/}>", "--stream") == (
            b"<part000.rs>\n" + error * 2 + b"<part000.txt>\n<part000.md>\n")
        assert merged("--stream", "--max-results=2") == b"z/part000.rs\n" + error + b"m/part000.txt\n"
        for args in (["--stream", "-l"], ["--list-details", "--stream"], ["--stream=always"]):
            bad = subprocess.run([*runner, *args], capture_output=True, timeout=15)
            assert bad.returncode == 2 and not bad.stdout and bad.stderr

    write("a/odd-\udcff\n")
    write("-dash")
    compare([
        ["-I", "-0"], ["-I", "-0", "-tf", "", "z", "a", "z"],
        ["-I", "-td"], ["-I", "-tf", "-0", "-S0b"], ["-I", "-0", "--path-separator=::"],
        ["-I", "-0", "--format={/}"], ["-I", "-0", "-calways"], ["-I", "-0", "--hyperlink=always"],
        ["-I", "-q", "part000"], ["-I", "-q", "absent"], ["-I", "absent"],
        ["-j1", "-I", "-0", "-1"], ["-j1", "-I", "-0", "--max-results=3"],
    ], stream=True)


def batches():
    for n in [1, 2, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129, 255]:
        write("names/" + "x" * n)
    for i in range(1200):
        write(f"files/plain-{i}.RS")
    write("files/.hidden.rs")
    write("files/other.md")
    write("files/-dash.md")
    for i in range(150):
        write("files/" + "x" * 228 + f"-{i}.rs")
    write("files/extension.rſ")
    write("files/extension.K")
    write("special/.ignore", b"*.RS\n")
    write("special/drop.RS")
    write("special/keep.md")
    Path("alias").symlink_to("files")
    compare([
        [], ["-Htf"], ["-I0"], ["-I", "-e", "rs"], ["-e", "rs", "-emd"],
        ["--min-depth=2", "-tf"], ["-Ltf", "-e", "rs"], ["-tf", "-0", "", "files"],
        ["-e", "RS"], ["-e", "rſ"], ["-e", "K"], ["-e", "k"], ["-e", ".RS", "-0"],
        ["--format={/}", "-tf"], ["--path-separator=::", "-tf"],
    ], unordered=True)


def many_stats():
    # These paths would consume over 8 MiB of snapshot storage if each
    # metadata request allocated an immutable path in the bootstrap arena.
    folder = Path(*["deep-" + str(i) + "-" + "a" * 212 for i in range(14)])
    folder.mkdir(parents=True)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for i in range(3000):
            os.close(os.open(str(i), os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=directory))
    finally:
        os.close(directory)
    write(folder / "match", b"x")
    compare([["-Itf", "-S1b"], ["-Itf", "--newer=@0", "match"]])


def benchmark():
    # The same cardinalities, filenames and arguments as bench/run.py.
    for i in range(128):
        for j in range(128):
            suffix = ("rs", "md", "oil", "txt")[(i + j) % 4]
            write(f"pkg{i:03}/part{j:03}.{suffix}", b"x" * ((11 * j + i) % 128))
    flags = ["-j", "1", "-H", "-I", "-t", "f"]
    compare([[*flags, "-0", "-F", "part000.", "."], [*flags, "-0", "", "."]], stream=True)
    compare([
        [*flags, "", "."], [*flags, "-e", "rs", "", "."],
        [*flags, "-g", "*.rs", "."], [*flags, r"\.rs$", "."],
        [*flags, "-0", "-F", "art01", "."], [*flags, "^part01", "."],
        [*flags, r"part[0-9]+\.rs$", "."], [*flags, r"^part\d{3}\.(rs|oil)$", "."],
        [*flags, "-0", r"p.*(01|13|07).*\.(rs|md)$", "."],
    ], unordered=True)


if __name__ == "__main__":
    for check in [
        interface, write_failures, regular, matching, literal_basenames, literal_words, cached_patterns,
        unicode_names, regex_escapes, boundaries, regex_modes, dot_names, classes,
        formatting, details, colors, custom_colors, path_modes,
        roots, dates, durations, owners, sizes, ignores, ignore_alternatives,
        ancestor_ignores, global_ignores, worktrees,
        ordering, streaming, batches, many_stats, benchmark,
    ]:
        with TemporaryDirectory() as temp:
            origin = Path.cwd()
            try:
                os.chdir(temp)
                check()
            finally:
                os.chdir(origin)
