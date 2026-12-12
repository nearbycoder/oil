"""Compare the standalone Oil filesystem walker against GNU du in isolated trees."""
import datetime
import json
import os
import resource
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


CHECKS = 0


def one_spare_descriptor():
    resource.setrlimit(resource.RLIMIT_NOFILE, (4, 4))


def compare(root, *args, stdin=b"", env=None, reset=None, limited=False):
    global CHECKS
    CHECKS += 1
    options = dict(input=stdin, capture_output=True, timeout=20, cwd=root,
                   env={k: v for k, v in os.environ.items() if k in ("PATH", "LD_LIBRARY_PATH")}
                   | {"LC_ALL": "C", "TZ": "UTC"} | (env or {}))
    if options["env"].get("TZ") is None:
        options["env"].pop("TZ", None)
    if reset:
        reset()
    expected = subprocess.run(["du", *args], **options)
    if reset:
        reset()
    if limited:
        options["preexec_fn"] = one_spare_descriptor
    actual = subprocess.run([*sys.argv[1:], *args], **options)
    assert actual.returncode == expected.returncode and actual.stdout == expected.stdout, (
        args, actual.returncode, expected.returncode, actual.stderr[:150], expected.stderr[:150],
        actual.stdout[:500], expected.stdout[:500])
    if expected.returncode or b"warning:" in expected.stderr:
        assert actual.stderr, args


def paths(root):
    empty = root / "empty"
    empty.mkdir()
    (root / "shortcut").symlink_to("empty")
    for policy in ("-P", "-H", "-L", "-Ll"):
        compare(root, policy, "empty///")
        compare(root, policy, "-0", "shortcut/")
        compare(root, policy, "--files0-from=-", stdin=b"./empty/\0")
        compare(empty, policy, "./")
    (empty / "leaf").touch()
    compare(root, "-L", "empty/")
    compare(root, "-L", "--exclude=leaf", "shortcut///")
    (empty / "leaf").unlink()
    (root / "shortcut").unlink()
    empty.rmdir()
    folder = root / "data"
    sub = folder / "sub"
    sub.mkdir(parents=True)
    (sub / "nested").mkdir()
    (folder / "e").touch()
    (sub / "nested" / "regular").write_bytes(b"x" * 4231)
    (folder / "shared").write_bytes(b"h" * 117)
    (sub / "alias").hardlink_to(folder / "shared")
    (sub / "text").symlink_to("../shared")
    (sub / "loop").symlink_to("..")
    (root / "entry").symlink_to("data")
    (root / "bad").symlink_to("missing")
    (root / "second").symlink_to("entry")
    (root / "sibling").hardlink_to(folder / "shared")
    (root / "-c").write_bytes(b"new")
    (root / "weird\n\t油").write_bytes(b"\n")
    (root / "non-utf8-\udcff").write_bytes(b"\0")
    os.mkfifo(sub / "fifo")
    with (sub / "sparse").open("wb") as output:
        output.truncate(2**34 + 17)

    for opts in [(), ("-skl", "."), ("-sbl", "."), ("-s",), ("-a0b",),
                 ("-b", "--", "-c", "weird\n\t油"), ("--bytes", "--all", "data"),
                 ("--summarize", "--total", "entry", "bad", "missing", "sibling"),
                 ("-c", "data", "-b", "sibling"), ("-kml", "."), ("--all", "--summarize"),
                 ("-s", "data/", "entry/"), ("--count-links", "--inodes", "-ac"),
                 ("-ab", "second///"), ("-L", "-ac", "bad", "sibling"), ("--", ""),
                 ("-x", "--all", "-A", "data"), ("--one-file-system", "-Scb", "data"),
                 ("-amc", "."), ("--unknown",), ("-q",), ("-b", "data", "--", "-c")]:
        compare(root, *opts)

    for policy in ([], ["-D"], ["-H"], ["-L"], ["-Ll"], ["-LP"],
                   ["--dereference-args"], ["--dereference", "--no-dereference"]):
        for flags in (["-abc"], ["--inodes", "-a0c"], ["-skc"], ["-Sc", "-b"]):
            compare(root, *policy, *flags, "entry", "data", "sibling", "bad", "second/")
            compare(root, *policy, *flags, "data")


def scales(root):
    values = [0, 1, 999, 1000, 1001, 1023, 1024, 1025, 9999, 10001, 10137, 10138,
              10240, 10241, 999001, 1047552, 1047553, 1048576, 10**9 + 1, 2**40 + 1]
    names = [str(v) for v in values]
    for value, name in zip(values, names):
        with (root / name).open("wb") as output:
            output.truncate(value)
    for size in ("1", "0x40", "010", "7", "3000", "K", "kB", "KB", "KiB", "M", "MB",
                 "MiB", "2KiB", "5MB", "GiB", "TiB", "PiB", "EiB", "human-readable", "si"):
        compare(root, "-bc", "-B" + size, *names)
        compare(root, "--apparent-size", "--block-size=" + size, *names)
    for threshold in ("0", "1K", "-1KB", "10138", "-1024", "10K", "2MiB", "1G"):
        compare(root, "-bkc", "-t", threshold, *names)
        compare(root, "-bh", "--threshold=" + threshold, *names)
    for flags in (["-bh"], ["-cb", "--si"], ["-b", "--human-readable"],
                  ["-bk", "-B", "7"], ["--inodes", "-BMB"], ["-b", "-B", "0"], ["-B"],
                  ["-b", "-t-0"], ["-b", "-B0x"], ["--block-size="], ["-B1Mi"],
                  ["-B1e"], ["-B18446744073709551616"], ["-B18446744073709551615K"],
                  ["-t9223372036854775808"], ["-t-9223372036854775809"]):
        compare(root, *flags, *names)
    for depth in ("0", "1", "2", "3", "4", "-1", "0x2", "99999999999999999999"):
        compare(root, "-abc", "--max-depth=" + depth, "data")
        compare(root, "-bLd" + depth, "data")
        compare(root, "-s", "-d", depth, "data")


def large_units(root):
    with (root / "large-unit").open("wb") as f:
        f.truncate(2**31 + 123)
    for suffix in ("E", "EB", "ZiB", "Y", "RB", "QiB"):
        # Zero can survive every multiplication. A positive threshold
        # must still fit in the signed range after scaling.
        for value in ("0", "+0", "-0", "1", "-1"):
            compare(root, "-bc", "--threshold=" + value + suffix, "large-unit")
        compare(root, "-A", "-B" + suffix, "large-unit")
    for size in ("15E", "16E", "18EB", "19EB", "Z", "3ZB", "YiB", "0Z", "y", "2R", "1Q"):
        compare(root, "-A", "-B" + size, "large-unit")
        for variable in ("DU_BLOCK_SIZE", "BLOCK_SIZE", "BLOCKSIZE"):
            compare(root, "-A", "large-unit", env={variable: size})
    compare(root, "-Ak", "large-unit", env={"DU_BLOCK_SIZE": "Y"})


def options(root):
    for opt in ("-B", "-d", "-t"):
        for value in ("h", "hu", "s", "'s", "'h", "'4", "   8", "+8", "-0", "-00",
                      "+K", " K", "0b10", "0B100", "0b2", "-0b1", "  +3", "+0xF", "  -2",
                      "  -0", "0x", "0b", "1K", "08", "0KB", " 1KB"):
            compare(root, "-b", opt, value, "sibling")
    required = {"block-size": "1", "max-depth": "1", "threshold": "-1K", "exclude": "*.tmp",
                "exclude-from": "ignore", "files0-from": "list"}
    switches = ("all", "summarize", "apparent-size", "bytes", "count-links", "dereference",
                "dereference-args", "no-dereference", "separate-dirs", "total", "null",
                "one-file-system", "inodes", "human-readable", "si")
    for name in [*required, *switches]:
        for n in range(1, len(name) + 1):
            option = "--" + name[:n]
            if name in required:
                option += "=" + required[name]
            compare(root, option, *([] if name == "files0-from" else ["sibling"]))
    for name in switches:
        compare(root, "--" + name + "=1", "data")
    for key in ("DU_BLOCK_SIZE", "BLOCK_SIZE", "BLOCKSIZE"):
        for value in ("", "1", "2K", "KiB", "kB", "7", "human", "si", "000", "bad",
                      "3B", "8K-invalid", "18446744073709551616"):
            compare(root, "-A", "sibling", env={key: value})
    for env in ({"DU_BLOCK_SIZE": "3", "BLOCK_SIZE": "5", "BLOCKSIZE": "2"},
                {"BLOCK_SIZE": "13", "BLOCKSIZE": "2"}, {"POSIXLY_CORRECT": ""},
                {"POSIXLY_CORRECT": "1", "DU_BLOCK_SIZE": "7"},
                {"DU_BLOCK_SIZE": "", "BLOCK_SIZE": "9", "POSIXLY_CORRECT": "1"}):
        for args in [("-A", "sibling"), ("-A", "sibling", "-c"), ("-b", "sibling"),
                     ("-k", "sibling"), ("-A", "-B4", "sibling"), ("-A", "--inodes", "data")]:
            compare(root, *args, env=env)


def lists(root):
    (root / "literal?").touch()
    (root / "literal*").touch()
    (root / "part9.log").touch()
    (root / "partx.log").touch()
    (root / "ignore").write_bytes(b"sub  \n\n*.log\r\nsibling")
    for pattern in ("*.log", "part?.log", "part[0-9].log", "part[!0-9].log",
                    "part[^x].log", "literal\\?", "literal\\*", "data/*/alias",
                    "*/sub", "d*/*/nest*", "sub/loop", "shared", "no-match"):
        compare(root, "-bac", "--exclude=" + pattern, ".")
    samples = ["part" + char for char in "9xFZ+ ]-\t\x01\x7f\udcff"]
    for name in [*samples, "key\\", "*\\"]:
        (root / name).touch()
    for name in "alpha alnum digit lower upper blank cntrl graph print punct space xdigit".split():
        compare(root, "-bc", f"--exclude=part[[:{name}:]]", *samples)
        compare(root, "-bc", f"--exclude=part[![:{name}:]F]", *samples)
    for pattern in [r"part[\]]", r"part[\-]", "part[!]-]", "part[[:digit:]A-Z]"]:
        compare(root, "-bc", "--exclude=" + pattern, *samples)
    for pattern in ["key\\", "\\*\\", "*\\", "/*", "/sub"]:
        compare(root, "-abc", "--exclude=" + pattern, "data//sub", "key\\", "*\\")
    compare(root, "-bc", "-X-", "key\\", "*\\", stdin=b"key\\\n\\*\\\n")
    compare(root, "-ab", "-Xignore", "--exclude", "literal*", ".")
    compare(root, "-ab", "--exclude-from=-", ".", stdin=b"sub\r\n\n*.log")
    compare(root, "-bc", "--exclude-from", "missing", ".")
    compare(root, "-bc", "--files0-from=missing")
    compare(root, "-bc", "--files0-from=-", "data")
    compare(root, "-bc", "--files0-from=data")
    # Read errors after a successful open still produce the grand total.
    # Missing list files fail before producing any output.
    for data in (b"", b"entry\0-\0sibling", b"data\0\0entry", b"data\0entry\0data\0",
                 b"missing\0sibling", b"sibling\0" * 513 + b"entry"):
        (root / "list").write_bytes(data)
        compare(root, "-bc", "--files0-from", "list")
        compare(root, "-ab", "--exclude=loop", "--files0-from=-", stdin=data)

    # Split a long valid name across packed input reads and process a
    # list larger than the entire old one-cell-per-byte list workspace.
    long_name = b"./" * 2000 + b"sibling"
    for data in (b"sibling\0" * 16383 + long_name + b"\0entry", (long_name + b"\0") * 300):
        (root / "list").write_bytes(data)
        compare(root, "-bc", "--files0-from=list")
        compare(root, "-bc", "--files0-from=-", stdin=data)

    # Repeated roots and descendants may exceed the entire immutable
    # string arena in aggregate. These are streamed from workspace cells.
    compare(root, "-bc", "--files0-from=-", stdin=(long_name + b"\0") * 2200)


def collating_symbols(root):
    samples = ["sym" + c for c in "aAbBcCdD-1= .]\\\udcff"]
    for i, name in enumerate(samples):
        (root / name).write_bytes(b"x" * (i + 1))
    for pattern in ["[[.a.]]", "[[=a=]]", "[![.b.]]", "[[.a.]-c]", "[a-[.c.]]",
                    "[[.a.]-[.c.]]", "[[=a=]-c]", "[[.a.]-]", "[[.].]]", r"[[.\.]]",
                    "[[.A.][:digit:]]", "[[=b=]C]", "[[.\udcff.]]", "[[=\udcff=]]"]:
        compare(root, "-bc", "--exclude=sym" + pattern, *samples)
    directory = root / "symX"
    directory.mkdir()
    (directory / "nested").hardlink_to(root / "syma")
    compare(root, "-abc", "-X-", "symX", *samples, stdin=b"sym[[=X=]]\nsym[[.b.]-[.d.]]")


def pattern_records(root):
    folder = root / "tree"
    folder.mkdir()
    (folder / "leaf").write_bytes(b"abc")
    (folder / "leaf ").write_bytes(b"defg")
    (root / "extra").write_bytes(b"xyz")
    paths = ["missing/", "extra", "tree///", "tree"]
    compare(root, "-abc", "--exclude=", *paths)
    compare(root, "-abc", "--exclude", "", "--exclude=leaf", *paths)
    # Only LF advances to another pattern. A NUL terminates the current
    # pattern after whitespace is removed from the end of the entire line.
    for data in [b"\n \r\n", b"\0\n", b"leaf\0extra\n", b"leaf \0\n",
                 b"tree/\0extra\nleaf\0\nextra", b"le*\0extra", b"\0\nleaf\0\n"]:
        (root / "patterns").write_bytes(data)
        compare(root, "-abc", "-Xpatterns", *paths)
        compare(root, "-abc", "--exclude-from=-", *paths, stdin=data)


def suffix_patterns(root):
    folder = root / "suffix"
    (folder / "sub").mkdir(parents=True)
    (folder / "skip.tmp").mkdir()
    (folder / "skip.tmp" / "nested").write_bytes(b"pruned")
    (folder / "alias").symlink_to("sub")
    for name in (".tmp", "x.tmp", "x.tmpx", "x*", "x?", "x[", "x\\", "x\udcff", "aaaa"):
        (folder / "sub" / name).write_bytes(b"x")
    (folder / "keep").hardlink_to(folder / "sub" / "x.tmp")
    # Check a star spanning slashes, empty prefixes, escaped suffixes and
    # patterns that must stay on the general glob path.
    for pattern in ("*.tmp", "*ub/.tmp", "*aaa", r"*\*", r"*\?", r"*\[", r"*\\",
                    "*\udcff", "*", "*\\", "**.tmp", "*[ax]", "*?.tmp"):
        compare(root, "-a0bc", "--exclude=" + pattern, "suffix")
    compare(folder / "sub", "-abc", "--exclude=*.tmp", ".tmp", "x.tmpx")
    compare(folder, "-aLbc", "--exclude=*//alias/.tmp", ".//alias///")
    compare(folder, "-skl", "--exclude=*/", "sub///")
    # Keep header lengths intact across multiple kinds of patterns.
    compare(folder, "-abc", "--exclude=*.tmp", "--exclude=keep", "--exclude=x?", ".")
    compare(folder, "-abc", "-X-", ".", stdin=b"*\\?\n*.tmp\0ignored\nx*\nkeep")


def glob_retries(root):
    folder = root / "glob"
    nested = folder / "abc" / "sub"
    nested.mkdir(parents=True)
    for name in ("aaab.rs", "aab.rb", "aax.rs", "x*.rs", "x?.rs", "x\udcff.rs",
                 "z" * 64 + "aaab.rs", "z" * 127 + "aax.rs"):
        (nested / name).write_bytes(b"payload")
    (folder / "linked").hardlink_to(nested / "aaab.rs")
    # A failed literal can overlap the next candidate. A second star
    # replaces the retry point, including when followed by a nonliteral.
    for pattern in ("*aab.r?", "*aa*z*", "**aab.rs", "a*b*r?", "*a*[bx].rs",
                    "*a*?.rs", r"*x*\*.r?", r"*x*\?.r?", "*\udcff.r?", "z*ab*",
                    "a?c/s*b/a*", "[as]*/sub/aa*", "*//sub/*.r?", "sub/*"):
        compare(root, "-a0bc", "--exclude=" + pattern, "./glob/", limited=True)
    compare(folder, "-skl", "--exclude=*.r?", "--exclude=linked", "abc//sub/")
    compare(folder, "-aSkc", "--exclude=*//sub/*.r?", "abc//sub/", "linked")


def packed_suffixes(root):
    base = root / "packed-suffix"
    folder = base / "sub"
    folder.mkdir(parents=True)
    for name in ("a", "x.rs", "x.rb", "y.r?", "ab.r\udcff", "z.rust", "12345678",
                 "123456789", "m" * 250 + ".rs", "stay"):
        (folder / name).write_bytes(b"x" * len(name))
    (base / "keep").hardlink_to(folder / "x.rs")
    (base / "drop.rs").mkdir()
    (base / "drop.rs" / "nested").write_bytes(b"hidden")
    (base / "link.rb").symlink_to("missing")
    # Check masks of one to eight bytes, longer fallback, escaped literals
    # and suffixes spanning the slash before a short basename.
    for pattern in ("*a", "*?s", "*.r?", "*?.r?", "*b/a", "*b?a", "*ub?x.rs",
                    "*1234567?", "*12345678?", r"*.r\?", "*r\udcff", "*[xy].rs"):
        compare(root, "-a0bc", "--exclude=" + pattern, "packed-suffix", limited=True)
    compare(root, "-skl", "--exclude=*.r?", "packed-suffix", limited=True)
    compare(root, "-aLc", "--exclude=*.r?", "--time", "--time-style=full-iso",
            "packed-suffix", limited=True)
    compare(base, "-aSbc", "--exclude=*.r?", "--files0-from=-",
            stdin=b"sub//\0keep\0.\0", limited=True)
    compare(base, "-aSbc", "-X-", ".", stdin=b"*.r?\n", limited=True)
    # The original scan was nonempty even when compaction removes all names.
    compare(base, "-Labcl", "--exclude=*nest??", "drop.rs///", limited=True)


def suffix_blocks(root):
    folder = root / "blocks"
    folder.mkdir()
    # An odd record width walks every possible terminator offset in a
    # 64-byte window. Mix full matches with identical last bytes.
    for i in range(192):
        ext = ("rs", "rb", "xs", "md", "rs", "xs")[i % 6]
        (folder / f"f{i:03}.{ext}").write_bytes(b"x" * (i + 1))
    for size in (60, 61, 62, 63, 64, 127, 128, 252):
        (folder / ("x" * size + ".rs")).touch()
    (folder / "a").touch()
    (folder / "a\udcff").touch()
    (folder / "alias").hardlink_to(folder / "f000.rs")
    (folder / "nested.rs").mkdir()
    (folder / "nested.rs" / "leaf").write_bytes(b"pruned")
    for pattern in ("*.rs", "*.r?", "*xs", "*s", "*a?", "*\udcff", "*missing",
                    "*ks/a", "*ks?a", "*?????", "*x??", "*x.r?"):
        compare(root, "-a0bc", "--exclude=" + pattern, "blocks", limited=True)
    compare(root, "-skl", "--exclude=*.r?", "blocks", limited=True)
    compare(root, "-aSkc", "--exclude=*.rs", "--time", "blocks", limited=True)


def lab_cases():
    sys.path.insert(0, str(REPO / "bench"))
    from fixtures import prepare

    cases = [case for path in sorted((REPO / "tests/cases").glob("odu-*.json"))
             for case in json.loads(path.read_text())]
    assert cases, "no shared odu contracts"
    for spec in cases:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prepare(root, spec)
            compare(root, *spec["args"], stdin=spec.get("stdin", "").encode())
    print(f"Verified all {len(cases)} shared odu scenarios")


def timestamps(root):
    path = root / "stamps"
    sub = path / "sub"
    sub.mkdir(parents=True)
    files = [path / "first", path / "second", sub / "later", path / "negative"]
    for i, name in enumerate(files):
        name.write_bytes(b"x" * (i + 1))
    timestamps = [1709251199123456780, 1709251199123456781, 1709251199123456782,
                  -1234567891000000000, 1700000001111111111, 1700000001222222222]

    def reset():
        for name, ns in zip([*files, sub, path], timestamps):
            os.utime(name, ns=(ns + 321987654, ns))

    reset()
    for style in ["iso", "i", "l", "long-iso", "f", "full-iso", "+", "+%s.%N", "+%Y-%m-%d %H:%M:%S",
                  "+%F %R %T %X %e %k %C %y %j %q", "+%G-W%V-%u %g %w %z %Z %:z %::z %:::z",
                  "+%s%t%3N%n%6N %12N %% %? %", "bad", "locale", "", "posix-iso"]:
        compare(root, "-abc", "--time", "--time-style=" + style, "stamps")
    for source in ["a", "atime", "ac", "access", "use", "c", "ctime", "st", "status", "u",
                   "s", "modification", "mtime", "change", "birth", ""]:
        compare(root, "-b0ac", "--time=" + source, "--time-style=+%s.%N", "stamps/first")
    for args in [("-abc",), ("-aSbc",), ("-sbc",), ("-abc", "-d1"), ("-abc", "--exclude=later"),
                 ("-abct1K",), ("-bc", "--time-style=bad", "--time-style=iso")]:
        compare(root, "--time", "--time-style=+%s.%N", *args, "stamps")
    for env in ["iso", "full-iso", "+%F %T", "locale", "+%Y\n%j", "posix-posix-long-iso",
                "posix-locale", "bad", ""]:
        compare(root, "-bc", "--time", "stamps/first", env={"TIME_STYLE": env})
        compare(root, "-bc", "--time", "--time-style=+%s", "stamps/first", env={"TIME_STYLE": env})
    # Many records in the same second exercise ISO prefix reuse while
    # their nanoseconds change and the packed output buffer wraps.
    repeated = b"stamps/first\0stamps/second\0" * 1300
    for style in ["iso", "long-iso", "full-iso", "+%F %T.%N"]:
        compare(root, "-b0l", "--time", "--time-style=" + style, "--files0-from=-",
                stdin=repeated)
    compare(root, "-bc", "--time-style=", "stamps")
    compare(root, "-abc", "--time=atime", "--time-style=+%s.%N", "stamps", reset=reset)
    compare(root, "-ab", "--time-style", "+%s.%N", "--time", "stamps", "--time=access", reset=reset)
    compare(root, "-b", "--time", "--time-style=+%F", "stamps/negative")
    compare(root, "-bc", "--time", "--time-style=+%s.%N", "--files0-from=-", stdin=b"")


def pre_epoch(root):
    old = root / "old"
    sub = old / "child"
    sub.mkdir(parents=True)
    leaf = sub / "leaf"
    leaf.touch()
    other = root / "prior"
    other.touch()
    for p, ns in [(old, -5000000000), (sub, -3000000000), (leaf, -2999999999), (other, -10)]:
        os.utime(p, ns=(ns, ns))
    for args in [("old",), ("prior", "old"), ("old/child/leaf", "old"),
                 ("-l", "old", "old"), ("-Sl", "old", "old"), ("--exclude=leaf", "old"),
                 ("--exclude=child", "old"), ("--exclude=leaf", "-S", "old")]:
        compare(root, "-abc", "--time", "--time-style=+%s.%N", *args)


def calendar_fields(root):
    path = root / "calendar"
    path.write_bytes(b"x")
    def set_time(ns):
        os.utime(path, ns=(ns, ns))

    full = ("%a %A %b %B %c %C %D %e %F %g %G %h %H %I %j %k %l %m %M %n %N %p %P %q %r "
            "%R %s %S %t %T %u %U %V %w %W %x %X %y %Y %z %Z %%")
    for year, month, day in [*((2024, m, 12) for m in range(1, 13)),
                             *((2021, 1, d) for d in range(1, 9)), (2024, 2, 29),
                             (1970, 1, 1), (2038, 1, 19), (1902, 12, 31), (1999, 12, 31)]:
        date = datetime.datetime(year, month, day, (month + day) % 24, 34, 56,
                                 tzinfo=datetime.timezone.utc)
        set_time(int(date.timestamp()) * 10**9 + 123456789)
        compare(root, "-b", "--time", "--time-style=+" + full, "calendar")
    for ns in (0, 1, 100, 1_000_000, 123456000, 999999999):
        set_time(ns)
        for style in ("%N %3N %6N %12N |%_N|%-N| %03N %_3N %-3N",
                      "%e=%_d=%0e %5e %10Y %-6d %_3d %03d %0d %-d %-H %_H %s %5s",
                      "%a %^a %#a %^b %#b %^A %^p %#p"):
            compare(root, "-b", "--time", "--time-style=+" + style, "calendar")


def time_modifiers(root):
    names = []
    for sec in [-1234567890, -1, 0, 12345, 1577883900, 1709251199]:
        name = f"modified-{sec}"
        names.append(name)
        (root / name).write_bytes(b"x")
        ns = sec * 10**9 + 123456000
        os.utime(root / name, ns=(ns, ns))
    # Include unsupported modifier pairs, escaped percent signs, and
    # adjacent incomplete directives. Keep comparisons byte-for-byte.
    fields = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for prefix in ["E", "O", "^O", "_8E", "09O", "_#10", "^_12", "-10", "+12", "0-9", "-09"]:
        style = "|".join("%" + prefix + k for k in fields)
        compare(root, "-bc0", "--time", "--time-style=+" + style, *names)
    for style in ["%_8s %08s %_12F %+11F %+5Y %+4C %+4y %+6G %_12G",
                  "%^#p %^#P %^#Z %#c %^30c %020r %15R %08a %12B",
                  "%10%Y %^? %E%F %% %09% %10::::z %10::a %10E",
                  "%-z %_z %3:z %_11::z %09:::z %O:z %E::z %^Z %#Z",
                  "%4096s%4096A%4096T%4096z"]:
        for zone in ["UTC", "Abc-05:45:01", "CST6"]:
            compare(root, "-bc", "--time", "--time-style=+" + style, *names, env={"TZ": zone})


def transition_files(root, points):
    paths = []
    for seconds in points:
        for t in (seconds - 1, seconds):
            name = f"transition-{t}"
            paths.append(name)
            ns = t * 10**9 + 987654321
            (root / name).write_bytes(b"abc")
            os.utime(root / name, ns=(ns, ns))
    return paths


def recurring_zones(root):
    # Nonmonotonic years exercise the one-year transition cache. Test
    # seconds on both sides of actual changes, including the leap day
    # difference between J60 and 59 and a southern hemisphere winter.
    points = [-45000000, 0, 1710054000, 1730613600, 1709164800, 1709251200,
              1712419200, 1728144000, 1711846800, 1729990800, 1677628800, 1704067200]
    paths = transition_files(root, points)
    for zone in ["EST5EDT,M3.2.0,M11.1.0", "EST5EDT,M3.2.0/2,M11.1.0/2",
                 "AEST-10AEDT-11,M10.1.0,M4.1.0/3", "<+10>-10<+11>,M10.1.0,M4.1.0/3",
                 "AAA0BBB,J60/0,J300/1", "AAA0BBB,59/0,300/1",
                 "CET-1CEST,M3.5.0,M10.5.0/3", "ABC-0:30DEF-1:00,59/0,300/0",
                 "AAA0BBB,200/26,360/-1", "AAA0BBB,0/0,365/25",
                 "AAA-1BBB,M3.5.0/26,M10.5.0/-1:30:15"]:
        compare(root, "-bc0", "--time", "--time-style=+%F %T.%N %s %Z %::z", *paths, env={"TZ": zone})
        compare(root, "-b", "--time", "--time-style=full-iso", *paths, env={"TZ": zone})


def future_zones(root):
    # The 2038 boundary is not a DST boundary. Include it and actual
    # future changes, then reread historical data in the same process.
    dates = [(2050, 3, 13, 7), (2050, 11, 6, 6), (2050, 3, 27, 1),
             (2050, 10, 30, 1), (2050, 1, 1, 0), (2050, 7, 1, 0),
             (2100, 7, 1, 0), (1950, 1, 1, 0), (2024, 7, 1, 0)]
    points = [2**31] + [int(datetime.datetime(*date, tzinfo=datetime.timezone.utc).timestamp())
                         for date in dates]
    paths = transition_files(root, points)
    for name in ["America/New_York", "Europe/London", "Europe/Dublin", "America/Santiago",
                 "Asia/Gaza", "Asia/Kolkata", "Pacific/Chatham", "Australia/Lord_Howe",
                 "Antarctica/Troll", "Pacific/Auckland"]:
        if (Path("/usr/share/zoneinfo") / name).is_file():
            compare(root, "-bc", "--time", "--time-style=+%F %T.%N %s %Z %::z", *paths, env={"TZ": name})
            compare(root, "-bc0", "--time", "--time-style=full-iso", *paths, env={"TZ": ":" + name})


def zones(root):
    paths = []
    # Both sides of US spring-forward and fall-back and a fractional
    # second immediately before the Unix epoch.
    for seconds in (-1, 0, 1710053999, 1710054000, 1730613599, 1730613600, 1735689600):
        name = f"clock-{seconds}"
        paths.append(name)
        ns = seconds * 10**9 + 123456789
        (root / name).write_bytes(b"x")
        os.utime(root / name, ns=(ns, ns))

    style = "--time-style=+%F %T.%N %s %z %:z %::z %:::z %Z %j %V"
    for zone in [None, "", "UTC", "GMT", "UTC0", "UTC+10", "UTC-05:30", "XXX-7:15:33", "GMT+11:30:56",
                 "<+05>-5", "<-00>0", "EST5"]:
        compare(root, "-bc", "--time", style, *paths, env={"TZ": zone})
    for name in ["America/New_York", "America/Chicago", "Europe/London", "Asia/Kathmandu",
                 "Asia/Kolkata", "Australia/Lord_Howe", "Pacific/Auckland", "Etc/GMT+6"]:
        if (Path("/usr/share/zoneinfo") / name).is_file():
            compare(root, "-bc", "--time", style, *paths, env={"TZ": name})
            compare(root, "-bc", "--time", "--time-style=full-iso", *paths, env={"TZ": ":" + name})

    # Reject absolute paths and traversal even when the destination is
    # a real, readable TZif file. Compare against UTC fallback.
    for zone in ["/usr/share/zoneinfo/Asia/Kolkata", "Etc/../Asia/Kolkata",
                 ":/usr/share/zoneinfo/Asia/Kolkata", "x" * 256, "UTC-9999", "UTC-01:60",
                 "XXX2YYY,M13.1.0,M3.1.0", "XXX2YYY,M1.6.0,M3.1.0", "XXX2YYY,M1.1.7,2",
                 "XXX2YYY,J0,J123", "XXX2YYY,366,1", "XXX2YYY,1/168,2",
                 "XXX2YYY,1/1:60,2", "XXX2YYY,1,2/1:00:60", "XXX2YYY,1,2junk", "XXX2YYY,1,"]:
        proc = subprocess.run([*sys.argv[1:], "-b", "--time", "--time-style=+%z %Z", "clock-0"],
                              capture_output=True, cwd=root, env={**os.environ, "TZ": zone}, timeout=10)
        assert proc.returncode == 0 and proc.stdout == b"1\t+0000 UTC\tclock-0\n", (zone, proc)


def output(root):
    # Each row consumes 16 bytes. Hit the final byte of the buffer,
    # then cross it in the middle of a path and a formatted value.
    name = "x" * 13
    (root / name).write_bytes(b"x")
    for count, extra in [(4096, b""), (4097, b"e\0"), (8650, b"sibling\0")]:
        compare(root, "-b0l", "--files0-from=-", stdin=extra + (name.encode() + b"\0") * count)
    with open("/dev/full", "wb") as full:
        failed = subprocess.run([*sys.argv[1:], "-b", name], cwd=root, stdout=full,
                                stderr=subprocess.PIPE, timeout=20)
        assert failed.returncode == 1 and b"cannot write" in failed.stderr, failed

        # With working stderr, recoverable errors and warnings allow the
        # valid operand to print. A failed diagnostic stops the walk.
        for args, data, status, message in [
            (["missing", name], b"", 1, b"cannot access missing"),
            (["--files0-from=-"], b"\0" + name.encode(), 1, b"invalid name in --files0-from"),
            (["-s", "-d", "0", name], b"", 0, b"warning: summarizing is the same as using --max-depth=0"),
            (["--inodes", name], b"", 0, b"warning: options --apparent-size and -b are ineffective with --inodes"),
        ]:
            command = [*sys.argv[1:], "-b", *args]
            normal = subprocess.run(command, cwd=root, input=data, capture_output=True, timeout=20)
            assert (normal.returncode, normal.stdout, normal.stderr) == (
                status, b"1\t" + name.encode() + b"\n", b"odu: " + message + b"\n"), normal
            failed = subprocess.run(command, cwd=root, input=data, stdout=subprocess.PIPE,
                                    stderr=full, timeout=20)
            assert failed.returncode == 1 and not failed.stdout, failed


def limits(root):
    names = root / "names"
    names.mkdir()
    for n in [1, 2, 3, 4, 7, 8, 9, 250, 251, 252, 253, 254, 255]:
        (names / ("u" * n)).write_bytes(b"x" * n)
    (names / "linked").hardlink_to(names / "uu")
    (root / "tail").mkdir()
    # A single 3,800-byte root contributes over 8 MiB of child names.
    for i in range(2250):
        (root / "tail" / f"f{i}").touch()
    compare(root, "-sbl", "./" * 1900 + "tail")
    for flags in ("-ab", "-sbl", "-skl", "-sb", "-s", "-bS"):
        compare(root, flags, "names")

    # One basename plus its NUL fits exactly. Adding one byte must
    # restore the individual path check and skip the oversized leaf.
    (root / "trim").mkdir()
    operand = "./" * 2013 + "trim"
    leaf = root / "trim" / ("f" * 64)
    leaf.write_bytes(b"charged")
    assert len(operand) + 1 + len(leaf.name) == 4095
    compare(root, "-sbl", operand, limited=True)
    leaf.rename(leaf.with_name(leaf.name + "x"))
    proc = subprocess.run([*sys.argv[1:], "-sbl", operand], cwd=root,
                          capture_output=True, timeout=20)
    assert (proc.returncode, proc.stdout, proc.stderr) == (
        1, b"0\t" + operand.encode() + b"\n", b"odu: path exceeds 4095 bytes\n"), proc

    # Open the final directory by descriptor to avoid counting the
    # temporary directory prefix against the test's own path length.
    edge = Path("edge")
    (root / edge).mkdir()
    for _ in range(16):
        edge = edge / ("d" * 246)
        (root / edge).mkdir()
    limit = 4095 - len(str(edge)) - 1
    fd = os.open(root / edge, os.O_DIRECTORY)
    try:
        for n in (limit - 1, limit):
            os.close(os.open("f" * n, os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=fd))
        compare(root, "-ab", "edge")
        os.close(os.open("f" * (limit + 1), os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=fd))
        proc = subprocess.run([*sys.argv[1:], "-sbl", "edge"], cwd=root,
                              capture_output=True, timeout=20)
        assert proc.returncode == 1 and b"path exceeds 4095 bytes" in proc.stderr, proc
    finally:
        os.close(fd)

    proc = subprocess.run([*sys.argv[1:], "--files0-from=-"], input=b"x" * 1120201 + b"\0names/uu",
                          cwd=root, capture_output=True, timeout=20)
    assert proc.returncode == 1 and proc.stdout.endswith(b"\tnames/uu\n") and b"invalid name" in proc.stderr


def packed_paths(root):
    # Vary the size of the pending listing modulo eight so child frame
    # alignment cannot overwrite a parent's next unread entry.
    folder = root / "packed"
    folder.mkdir()
    for n in range(1, 9):
        parent = folder / ("d" * n)
        parent.mkdir()
        nested = parent / "nested"
        nested.mkdir()
        (nested / ("x" * 255)).write_bytes(b"x" * n)
        (parent / ("z" * n)).write_bytes(b"end")
        (parent / "sibling").symlink_to("nested")
    for path in ("packed", "./packed/", "././packed", ".//packed", "././/packed"):
        compare(root, "-a0b", path)
        compare(root, "-sblL", path)
        compare(root, "-akl", "--time=mtime", "--time-style=full-iso", path)
        compare(root, "-abc", "--exclude=**/zzz", "--exclude=dd/nested", path)
    compare(root, "-abc", "--files0-from=-", stdin=b"./packed/dd\0.//packed/d\0")


def relative_paths(root):
    # Exercise directory-relative lookups, directory changes and full-path
    # fallback with ordinary files, wide names, hard links and symbolic links.
    base = root / "relative"
    base.mkdir()
    folder = base
    for level in range(5):
        for i in range(24):
            (folder / f"file-{i:02}").write_bytes(b"x" * (i + level))
        (folder / ("x" * 255)).touch()
        (folder / "bad-\udcff").touch()
        (folder / "link").hardlink_to(base / "file-12")
        (folder / "symlink").symlink_to("file-10")
        child = folder / "next"
        child.mkdir()
        folder = child
    # Interleave batched file totals with hard-link deduplication, special
    # files and directory descent. A sparse leaf separates bytes from blocks.
    with (base / "next" / "sparse").open("wb") as output:
        output.truncate(2**34 + 17)
    os.mkfifo(base / "pipe")
    for flags in (("-sbl",), ("-skl",), ("-sb",), ("-sk",),
                  ("-bS",), ("-kS",), ("-a0b",), ("-a0Lcl",),
                  ("--inodes", "-s"), ("--inodes", "-sl"),
                  ("--inodes", "-ac"), ("-x", "-bS"), ("-shc",),
                  ("-akt-2K",), ("-abc", "--exclude=next/file-10"),
                  ("-bac", "--time=mtime", "--time-style=+%s.%N")):
        compare(root, *flags, "./relative/", limited=True)
    compare(root, "-blc", "--files0-from=-", stdin=b"relative\0relative/next\0", limited=True)

    # Visible leaves at the depth boundary and batched leaves below it
    # must both reach the grand total, including under separate-dirs.
    # The exclusion forces the full-path lookup route for the same tree.
    for flags in (("-sklc",), ("-skc",), ("-aklcd0",), ("-abc", "-d1"),
                  ("--inodes", "-acd2"), ("-aSclb", "-d2", "-t10"),
                  ("-aScb", "-d1", "--exclude=file-10"),
                  ("-aLclb", "-d1"), ("-axcd1",), ("-acd1", "--time")):
        compare(base, *flags, "././.", limited=True)
    # Use distinct lookup offsets in one process. Keep the original
    # spelling in output, including .// and trailing separators.
    compare(base, "-abcld2", "--files0-from=-",
            stdin=b"././\0next\0.//next/\0./next/next\0", limited=True)

    # The failed lookup must name the missing leaf without disturbing the
    # cursor, so later valid siblings and operands are still processed.
    (base / "dangling").symlink_to("absent")
    compare(root, "-aLbc", "relative", "sibling", limited=True)
    result = subprocess.run([*sys.argv[1:], "-sLb", "relative"], cwd=root,
                            capture_output=True, timeout=20)
    assert result.returncode == 1 and b"relative/dangling" in result.stderr


def compact_listings(root):
    # Every basename fits even if the whole listing is treated as one
    # path component. Only metadata reveals that a followed link descends.
    base = root / "compact"
    base.mkdir()
    (base / "original").write_bytes(b"data" * 1203)
    (base / "alias").hardlink_to(base / "original")
    (base / "link").symlink_to("original")
    (base / "folder").symlink_to("../nested")
    (root / "nested").mkdir()
    (root / "nested" / "child").write_bytes(b"nested contents")
    os.mkfifo(base / "pipe")
    for flags in (("-sbl",), ("-skl",), ("-sb",), ("-sblL",), ("-sklLc",),
                  ("-blLSc",), ("-slL", "--inodes"), ("-alLbc", "-d1"),
                  ("-sblL", "--exclude=*as")):
        compare(root, *flags, "compact", limited=True)
    (base / "broken").symlink_to("absent")
    compare(root, "-sblL", "./compact/", "compact/original", limited=True)
    proc = subprocess.run([*sys.argv[1:], "-sblL", "./compact/"], cwd=root,
                          capture_output=True, timeout=20)
    assert proc.returncode == 1 and proc.stderr == b"odu: cannot access ./compact/broken\n", proc


def mixed_runs(root):
    # Alternate subdirectories with short and long runs of files. Include
    # a DT_DIR byte inside names and vary the NUL position across the end
    # of the lookahead. Lookup choices must preserve traversal order.
    base = root / "mixed"
    base.mkdir()
    shared = base / "shared"
    shared.write_bytes(b"linked")
    for i, count in enumerate((1, 2, 3, 4, 5, 8, 3, 2, 1)):
        child = base / f"d{i}"
        child.mkdir()
        (child / "alias").hardlink_to(shared)
        (child / "leaf").write_bytes(b"data" * i)
        for j in range(count):
            (base / f"f{i}\x04{j}").write_bytes(b"x" * (i + j))
    for width in (60, 61, 62, 63, 64):
        (base / f"sub{width}").mkdir()
        (base / ("x" * width)).write_bytes(b"tail")
    for flags in ((), ("--apparent-size",), ("-sbl",), ("-skl",), ("-ab0c",),
                  ("-bSc",), ("--inodes", "-ac"), ("--time", "-abc")):
        compare(root, *flags, "mixed", limited=True)
    (base / "broken").symlink_to("absent")
    compare(root, "-Labcl", "mixed", "sibling", limited=True)


def resumed_runs(root):
    # Visit the same mixed parents at depths three and four, then under
    # a long prefix. Reversing creation order still leaves one or five
    # files between descents. A hard link makes visit order observable.
    base = root / "resumed"
    top = base / ("sub/" * 9)
    for name, count in (("one", 1), ("five", 5)):
        folder = top / name
        folder.mkdir(parents=True)
        for i in range(8):
            child = folder / f"dir{i}"
            child.mkdir()
            (child / "leaf").write_bytes(b"x" * (i + 1))
            for j in range(count):
                (folder / f"f{i}-{j}.txt").write_bytes(b"y" * (i + j + 1))
            (child / "alias").hardlink_to(folder / f"f{i}-0.txt")

    # Reach the same folder at depth one with a short multi-component
    # prefix and with a path over 32 bytes.
    long_operand = str((top / "five").relative_to(base))
    short_operand = "././sub/sub/five"
    for cwd, operand in ((top.parent, "."), (top.parent.parent, "."), (base, "."),
                         (top.parent.parent, short_operand), (base, long_operand)):
        for exclusions in ((), ("--exclude=dir3", "--exclude=*-0.txt", "--exclude=five/dir6/leaf")):
            compare(cwd, "-a0bc", *exclusions, operand, limited=True)
            compare(cwd, "-sblc", *exclusions, operand, limited=True)


def ancestor_collision(root):
    # Pick two different directories whose inodes share their low nine
    # bits. Entering the child must not look like a cycle. Leaving it must
    # not clear the parent's mark before the next link back to the parent.
    base = root / "collision"
    base.mkdir()
    seen = {}
    for i in range(513):
        child = base / str(i)
        child.mkdir()
        bucket = child.stat().st_ino & 511
        if bucket in seen:
            parent = seen[bucket]
            break
        seen[bucket] = child
    # Cover both forward and reverse creation order.
    (parent / "first").symlink_to(".")
    child.rename(parent / "nested")
    (parent / "nested" / "kept").write_bytes(b"payload")
    (parent / "last").symlink_to(".")
    for args in ((), ("--exclude=absent",)):
        compare(parent, "-aLlb0c", *args, ".", limited=True)


def deep(root):
    path = root / "deep"
    path.mkdir()
    for n in range(128):
        path = path / "p"
        path.mkdir()
        (path / "f").write_bytes(str(n).encode())
    (path / "up").symlink_to("../../..")
    compare(root, "-Labl", "deep")
    compare(root, "-skl", "deep")
    compare(root, "-sbl", "deep")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        paths(Path(tmp))
        lists(Path(tmp))
        pattern_records(Path(tmp))
        suffix_patterns(Path(tmp))
        glob_retries(Path(tmp))
        packed_suffixes(Path(tmp))
        suffix_blocks(Path(tmp))
        collating_symbols(Path(tmp))
        options(Path(tmp))
        deep(Path(tmp))
        packed_paths(Path(tmp))
        relative_paths(Path(tmp))
        compact_listings(Path(tmp))
        mixed_runs(Path(tmp))
        resumed_runs(Path(tmp))
        ancestor_collision(Path(tmp))
        scales(Path(tmp))
        large_units(Path(tmp))
        limits(Path(tmp))
        output(Path(tmp))
        timestamps(Path(tmp))
        pre_epoch(Path(tmp))
        calendar_fields(Path(tmp))
        time_modifiers(Path(tmp))
        zones(Path(tmp))
        recurring_zones(Path(tmp))
        future_zones(Path(tmp))
    lab_cases()
    print(f"Verified {CHECKS} comparisons with GNU du")
