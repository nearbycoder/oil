"""Compare freestanding search with ripgrep on bytes and exit status."""

import os
import random
import select
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path


def cases(modern):
    text = b"aaa aaaa\n x\n\naa\nnaaaa"
    for flags in (
        "", "-F", "-bc", "-nb", "-bno", "--column", "--column -N",
        "--column -N -n", "--column --no-column", "--column -nbo", "-c",
        "--count-matches", "-oc", "-c --count-matches", "--count-matches -c",
        "-c -m1", "-m 2 --count-matches", "--max-count=2 -on", "--max-count +1",
        "-nm=2", "-m0", "-cm0 --include-zero", "--quiet", "-cq", "-v", "-nv",
        "-vo", "-v --column", "-vom1 --column", "-v --count-matches",
        "-l", "-l0", "-H0c", "-nH0", "--with-filename --no-filename",
        "--files-without-match", "-l -c", "-c -l", "-q --files-without-match",
        "--passthru -n", "--passthru -m1 -n", "--passthru -v -o --column",
        "--passthru -m1 -n --column", "--passthru -m1 -nbo --column",
        "-w", "-x", "-xw", "-wx", "--line-regexp -n",
    ):
        yield [*shlex.split(flags), "aa"], text

    groups = b"n1\nn2\nxx xx\nn4\nn5\nn6\n7xx\n8xx\n9xx\nn10\nn11\nn12\nxx\nn14"
    for flags in (
        "-nA1", "-nB2", "-nC1", "-C0", "-n -A1 -B0", "-n -A1 -B1",
        "-n -A0 -C1", "-n -C1 -A0", "-n -B0 -C1", "-n -C1 -B0",
        "-n -C1 --no-context-separator", "-n -C1 -o -b --column",
        "-n -C1 -v -o -b --column", "-n -A3 -m2", "-n -A3 -m2 -o --column",
        "-n -C1 -m1", "-n -C2 --stop-on-nonmatch", "-n -C1 -v --stop-on-nonmatch",
        "--stop-on-nonmatch -A5 -B2 -n", "-n -A1 --passthru", "-n --passthru -A1",
        "-nH0 -C1", "-n -C1 --crlf", "-n -C1 --null-data", "-c -A3 -m2",
        "--count-matches -A3 -m2", "-n --context 1", "-n --context=2",
        "--before-context=1 --after-context 1", "--after-context=1 --before-context 1",
        "-nC=1", "-n -A2 -C1 -B2", "--trim -A1 -n", "-nC2 -o -v",
    ):
        data = groups.replace(b"\n", b"\0") if "--null-data" in flags else groups
        yield [*flags.split(), "xx"], data

    for flags in ("-nA3", "-nB3", "-nC3", "-nC3 -v", "-nC3 -o --column"):
        yield [*flags.split(), "ab"], b"ab\nxx\nab\nxx\nab\nxx\nab\nxx"
    yield ["-nA2", "-m1", "--stop-on-nonmatch", "xx"], b"xx\nxx\nxx\n"
    yield ["-C1", "-n", "--crlf", "x"], b"q\r\nx\r\nq\r\ngap\r\nq\r\nx"
    yield ["-B4096", "-nb", "x"], b"q\n" * 5000 + b"x\n"
    # Compact across the 4 MiB workspace with an entire context group
    # retained, then merge a second group without repeating a row.
    prefix = b"p" * 2050000 + b"\n" + b"q" * 2070000 + b"\n" + b"n\n" * 1500
    yield ["-C2", "-nb", "x"], prefix + b"prev\n" + b"t" * 6000 + b"x\nb\nx"
    yield ["-vC1", "-nb", "x"], b"x\n" * 4097 + b"gap\n" + b"x\n" * 4600 + b"end"
    for args in (["-B"], ["-A-1", "x"], ["--context="], ["-Cx", "x"]):
        yield args, groups
    for flags in ("-n", "-c", "-v", "-vc", "-no", "--count-matches",
                  "-m1 --passthru -n", "-v --passthru -n", "-i", "-x"):
        yield ["--stop-on-nonmatch", *flags.split(), "ok"], b"miss\nok\nOK\nok ok\nok\nstop\nok"
    yield ["--stop-on-nonmatch", "-vn", "x"], b"a\nx\nb\nx\n"
    yield ["--stop-on-nonmatch", "-vn", "x"], b"first\nx\nb\nx\n"
    yield ["--stop-on-nonmatch", "-c", "x"], b"no\n" + b"x\n" * 2048 + b"stop\nx"
    yield ["--stop-on-nonmatch", "-v", "-c", "x"], b"x\n" * 2050 + b"a\nb\nx\nc"
    for data in (b"", b"\n", b"ok\n", b"ok"):
        for flags in ("", "-q", "-v", "-l", "--files-without-match", "-c",
                      "-c --include-zero", "--count-matches --include-zero"):
            yield [*flags.split(), "missing"], data

    for data in (b"abc\nhi\n\n\r\nx \n", b"ababa", b"x ", "café\n".encode()):
        for flags in ("", "-x", "-w --no-unicode", "-co", "-o --column -nb", "--count-matches"):
            yield [*flags.split(), ""], data

    literal = b"+a.b[]* -foO\nFOO aa foo_ab\nfoo\r\nfoo \n\tfoo\n"
    for args in (
        ["-F", "+a.b[]*"], ["-e", "-foO"], ["--", "-foO"], ["--regexp=-foO"],
        ["-iefoo"], ["-e=foo"], ["--regexp", "FOO"], ["-i", "foo", "-s"],
        ["--ignore-case", "-w", "foo"], ["-S", "FoO"], ["-S", "foo"],
        ["-Foxi", "foo"], ["-oni", "--column", "-b", "foo"], ["-i", "foo", "-"],
        ["--trim", "-in", "--column", "foo"], ["-i", "--case-sensitive", "foo"],
    ):
        yield args, literal

    for data in (b"\r\n\0a\rab\nabc\n\n\n", b"ab\n\0zzab\naab\rab",
                 b"\0\nabc\0ab\n\0aaaa\n", b"ab\0ab\0ab", b"\xef\xbb\xbfab\n"):
        for flags in ("", "-v", "-a", "-H0", "-c", "-v -c", "-l", "-m1", "--passthru",
                      "--count-matches", "--null-data -n", "--null-data -o -b --column"):
            yield [*flags.split(), "ab"], data

    for flags in ("--crlf -x", "--crlf --trim", "--crlf -o", "--crlf -cv",
                  "--crlf -x --column", "--crlf -n"):
        yield [*flags.split(), "ab"], b"ab\r\nzzab\naab\rab"
    yield ["--null-data", "-n", "-o", "a\nb"], b"a\nb\0abc\0zza\nb"
    yield ["-a", "-o", "-nb", "é"], "🌈café café\n".encode()
    yield ["--no-unicode", "-iw", "a"], "éAé\n".encode()

    for args in ([], ["-e"], ["-m"], ["-m", "x", "ab"], ["-m-1", "ab"],
                 ["--max-count=18446744073709551616", "ab"], ["--bad-flag", "ab"],
                 ["--crlf", "\r"], ["\n"], ["ab", "absent-file"]):
        yield args, text

    # Include overlap fallback, cross-page matches and a compaction across
    # the end of the reserved workspace. All offsets are relative to input.
    yield ["-no", "--column", "aab"], b"aaaaaab aaab\n" * 16
    yield ["-nwo", "--column", "a-a"], b"xa-a-a a-a-a\na-a\n"
    for pos in (1, 2, 3, 4094, 4095, 4096, 4097, 4098, 4099, 8190, 8192, 8194):
        data = b"x" * pos + b"needle\nneedle\npartial need"
        yield ["-nbo", "--column", "needle"], data
        yield ["-n", "needle"], data
        yield ["-vnb", "needle"], data
        yield ["-c", "needle"], data
        yield ["-vc", "needle"], data
    # Fill all 4096 entries in the delimiter index, then verify the next
    # line's number and absolute offset. The partial final line has a hit.
    yield ["-nb", "needle"], b"\n" * 8195 + b"needle"
    yield ["-nb", "needle"], b"\xef\xbb\xbf" + b"x" * 4093 + b"needle\n"
    yield ["-n", "q"], b"x" * 200000 + b"\n" + b"z" * 3999999 + b"\nq"
    # The counting path only retains the prefix, even for a record
    # larger than the output window. The second row below is unterminated.
    yield ["-c", "needle"], b"xx\n" + b"q" * 4100000 + b"needle"
    yield ["-c", "aaab"], b"a" * 4120 + b"b\n" + b"a" * 8190 + b"b"
    yield ["-c", "needle"], b"nee\ndle"
    yield ["-lc", "needle"], b"\xef\xbb\xbfneedleneedle"
    yield ["-q", "needle"], b"n" * 4097 + b"eedle"
    yield ["-c", "needle"], b"\xef"
    yield ["-vc", "needle"], b"\xef\xbb"
    yield ["-n", "needle"], b"A" * 32768 + b"needle" + b"x" * 8192
    yield ["-c", "a" * 8191 + "b"], b"a" * 40000 + b"b\n"
    yield ["-bon", "--column", "needle"], b"x\n" * 100000 + b"a" * 3999994 + b"needle"

    # A regular file fixes the read boundaries, including the initial
    # three-byte BOM probe. Split each literal across a word, output
    # block and count block, with near misses and an unterminated hit.
    for length in (*range(1, 10), 15, 16, 17, 23, 24, 25, 31, 32, 33):
        pattern = ("abababacd" * 4)[:length]
        literal = pattern.encode()
        partial = literal[:-1]
        data = b"x\n\n"
        for boundary in (64, 4096, 65536, 131072, 262144):
            data += b"x" * (boundary + 3 - len(partial) - len(data))
            data += literal + literal + b"\n" + partial + b"x\n"
        Path("boundary.txt").write_bytes(data + literal)
        for flags in ("-c", "-vc", "-nb", "-vnb", "-nC1", "-cm2", "-oc"):
            yield [flags, pattern, "boundary.txt"], b""
        yield ["-nbo", "--column", pattern, "boundary.txt"], b""

    # Common leading pairs force a fallback to masks. Check skipping to
    # a rare final pair, including a false suffix, a hit split across
    # reads, and a matching row that continues through a read of misses.
    for pattern in ("Z", "_Z", "Xet", "offset_Z", "offset_" + "y" * 24 + "Z"):
        hit = pattern.encode()
        for sep, flags in ((b"\n", []), (b"\0", ["--null-data"])):
            data = b"abc"
            for size in (4096, 65536, 131072, 262144):
                room = size + 3 - len(data) - len(hit) + 1
                data += (b"offset_X" + sep) * (room // 9) + sep * (room % 9)
                data += hit * 2 + sep + b"wrong" + hit[-2:] + sep
            data += hit + b"." * 65536 + sep + hit
            Path("suffix.txt").write_bytes(data)
            for mode in ("--count-matches", "-oc", "-c", "-q", "-nb", "-nbo --column"):
                yield [*flags, *mode.split(), pattern, "suffix.txt"], b""
    for size in (255, 256, 257, 65536):
        Path("suffix.txt").write_bytes(b"ab\n" + (b"of" * size)[:size - 1] + b"\n")
        for mode in ("--count-matches", "-n", "-c"):
            yield [mode, "offset_Z", "suffix.txt"], b""

    # Hit masks include overlapping starts. Count all bits only for
    # literals that cannot overlap. Check a split candidate, adjacent
    # matches, a false prefix and a final hit without a separator.
    for pattern, run in (("a", b"a" * 129), ("aa", b"a" * 129),
                         ("aba", b"ab" * 65 + b"a"), ("abab", b"ab" * 65),
                         ("a" * 31 + "b", b"a" * 128 + b"b")):
        hit = pattern.encode()
        for sep, flags in ((b"\n", []), (b"\0", ["--null-data"])):
            data = b"xx" + sep + b"." * 4095 + hit + hit + sep + run + sep
            data += hit[:-1] + b"!" + sep + hit * 3
            Path("occurrences.txt").write_bytes(data)
            for mode in ("--count-matches", "-ocm1", "-voc", "-nbo --column"):
                yield [*flags, *mode.split(), pattern, "occurrences.txt"], b""
    for mode in ("--count-matches", "-oc", "-nbo --column", "-r [$0]"):
        yield [*mode.split(), "needle"], b"x" * 4097 + b"\nneedle" + b"x" * 8192 + b"needle"
    yield ["--count-matches", "--include-zero", "needle"], b"x" * 4096 + b"needl"
    yield ["--count-matches", "needle"], b"x" * 4096 + b"needle"
    yield ["--count-matches", "--stop-on-nonmatch", "ab"], b"abab\nab\nx\nabab"

    # Plain -o batches equal spans in complete rows only. Force sparse
    # pairs, dense masks, a false pair and an unterminated final hit.
    for pattern in ("Z", "xy", "fn ", "猫", "offset_Z", "a" * 31 + "Z", "aba"):
        hit = pattern.encode()
        for sep, flags in ((b"\n", []), (b"\0", ["--null-data"])):
            data = ("café 🐱".encode() + sep) * 100 + hit * 3 + sep
            data += (hit + b" " * 255 + sep) * 20
            data += hit[:2] + b"!" + sep + hit * 129 + sep + hit
            Path("batch.txt").write_bytes(data)
            for mode in ("-o", "-oc", "--count-matches"):
                yield [*flags, mode, pattern, "batch.txt"], b""

    # A previous hit on an unfinished row has already been counted but
    # is still waiting for output. Check both sides of the 4 KiB bound.
    for gap in (1, 3, 4095, 4096, 4097, 65536):
        data = b"." * (262144 + 3 - gap) + b"fn " + b"x" * max(0, gap - 3)
        data += b"fn \n" + b"fn fn \n" * 150 + b"fn "
        Path("batch.txt").write_bytes(data)
        for mode in ("-o", "-oc", "--count-matches"):
            yield [mode, "fn ", "batch.txt"], b""

    # Binary notices depend on decoded block boundaries. The Latin-1
    # case expands a multi-byte sequence into several output characters.
    for flags, prefix in (([], b"abc\n" * 256),
                          (["-Elatin1"], ("cafés\n" * 1366)[:8191].encode())):
        data = prefix + b"fn a\n" + b"...\n" * 30 + b"bad\0x\nfn b\n"
        Path("batch.txt").write_bytes(data)
        for mode in ("-o", "-ao", "-oc", "--count-matches"):
            yield [*flags, mode, "fn ", "batch.txt"], b""

    data = b"   fn fn \n" * 64 + b"fn "
    for mode in ("-no", "-bo", "-o --column", "-o --trim", "-o -M2", "-o -r [$0]",
                 "-o --color=always", "-o --crlf", "-o -C1", "-om2", "-vo", "-Ho"):
        yield [*mode.split(), "fn "], data

    # Check decimal width changes without emitting a million rows.
    # An unaligned second field must overwrite the first field's padding.
    for terminator, extra in ((b"\n", []), (b"\0", ["--null-data"])):
        lines = bytearray()
        previous = 0
        for size in range(1, 7):
            for line in (10**size - 1, 10**size, 10**size + 1):
                lines += terminator * (line - previous - 1) + b"x" + terminator
                previous = line
        yield [*extra, "-nb", "x"], bytes(lines)
    for delta in (-1, 0, 1):
        offsets = bytearray(b"\n" * 1000003)
        for size in range(1, 7):
            offsets[10**size + delta] = ord("x")
        yield ["-nb", "x"], bytes(offsets)

    # At the end of a 256 KiB read, retain a suffix on either side of
    # the one-page cutoff. Check the next record and its byte offset.
    for pending in (0, 1, 4095, 4096, 4097, 262142):
        data = b"ok\n" + b"x" * (262143 - pending) + b"\n" + b"y" * pending
        Path("staged.txt").write_bytes(data + b"needle\n" + b"needle\n" * 6)
        yield ["-nb", "needle", "staged.txt"], b""
    # Fill one read with the maximum number of selected records and
    # both numeric fields, then switch to a row longer than the buffer.
    for sep, flags in ((b"\n", []), (b"\0", ["--null-data"])):
        Path("staged.txt").write_bytes(b"ok" + sep + (b"a" + sep) * 131072 +
                                       b"z" * 270000 + b"a" + sep + b"a")
        yield [*flags, "-nb", "a", "staged.txt"], b""

    # Find the prior separator directly or in an earlier mask word.
    # The intervening nonmatches keep the search on the sparse path.
    for sep, flags in ((b"\n", []), (b"\0", ["--null-data"])):
        sample = b"".join(b"-" * 320 + sep + b"." * start + b"needle" + sep
                          for start in (*range(65), 65, 127, 128, 129, 4096, 65536))
        yield [*flags, "-nb", "needle"], sample

    # Search separated rows with both terminators in range, then leave
    # that path at a missing delimiter, a false pair or a close hit.
    for pattern in ("ab", "abc", "abcdefgh"):
        hit = pattern.encode()
        for sep, flags in ((b"\n", []), (b"\0", ["--null-data"])):
            skipped = b"miss" * 31 + sep
            complete = skipped + b"x" * 63 + hit + b":" * (63 - len(hit)) + sep
            for edge in (b"x" * 64 + hit, hit + b"!" * 64, b"ab?" + hit, hit + sep + hit):
                data = complete * 9 + skipped + edge + sep + complete * 5 + hit
                yield [*flags, "-nb", pattern], data
            for mode in ("-n", "-b", "-N"):
                yield [*flags, mode, pattern], complete * 23

    # Interleaved count cursors split at a real terminator. Exercise
    # mismatched candidate pairs, unequal halves, an earlier hit carried
    # through a read and the transition to a finite match budget.
    for pattern in ("ab", "abc", "abcdefgh"):
        hit = pattern.encode()
        partial = b"ab?" + b"x" * 41
        for end, flags in ((b"\n", []), (b"\0", ["--null-data"])):
            record = hit + b"x" * 63 + hit + end
            for data in (
                record * 7000 + partial,
                record * 100 + partial + end + record * 2400 + hit,
                hit + b"." * 271100 + end + record * 4500,
                b"x" * 160000 + end + record * 3200,
            ):
                Path("split.txt").write_bytes(data)
                yield [*flags, "-c", pattern, "split.txt"], b""
    Path("split.txt").write_bytes(b"abc\n" * 280000)
    yield ["-cm262144", "abc", "split.txt"], b""
    yield ["-c", "abc", "split.txt"], b""

    # Carry through all-one and all-zero words, a high bit at offset
    # 63, several hits on one line, and every possible delimiter lane.
    runs = b"xx\n" + b"a" * 256 + b"\n" * 192 + b"x" * 62 + b"aa\n" + b"ab\n" * 95 + b"a"
    for ending, flags in ((b"\n", []), (b"\0", ["--null-data"])):
        for mode in ("-c", "-vc", "-nb", "-vnb", "-nbm1", "-cvl"):
            yield [*flags, mode, "a"], runs.replace(b"\n", ending)
    for flags in ("-c", "-vc", "-nb", "-vnb", "-n --passthru"):
        yield ["-a", *flags.split(), "aa"], runs.replace(b"x", b"\0")
    yield ["-nb", "needle"], b"x" * 3999994 + b"needle\n" + b"needle\n" * 500
    yield ["-vnb", "needle"], b"xx\n" + b"\n" * 8192 + b"nee"
    yield ["-nb", "needle"], b"xxx" + b"\n" * 150000 + b"a" * 3950000 + b"needle"

    for name in ("records.txt", "space here.txt"):
        for flags in ("-F", "-nH", "-H0c", "-Hnbo", "-l0", "-v", "-i --column"):
            yield [*flags.split(), "aa", name], b"stdin is different\n"

    # Seeded combinations exercise clashing options without checking in
    # a list of opaque snapshots or assuming an ordering for diagnostics.
    randomizer = random.Random(123)
    pool = ("-n", "-o", "-c", "-b", "-H", "-0", "-l", "--files-without-match",
            "-v", "--column", "-N", "--count-matches", "-m 1", "--max-count=3",
            "-q", "-w", "-x", "-S", "-i", "--include-zero", "--trim", "--passthru",
            "--crlf", "--null-data", "-a", "", "", "", "", "")
    for _ in range(int(os.getenv("OGREP_MIXED", "128"))):
        data = randomizer.choice((
            b"  aaaa ab A\n\tx..\taa\t\n\n  \naB.\r\n\r\nabab",
            b"\x00\nabc\x00ab\n\x00aaaa\n", b"\r\n\x00a\rab\nabc\n\n\n",
            b"", b" a b .ab.\r\nab\r", b"\nabc\r\n\n\r\n\n",
        ))
        pattern = randomizer.choice(("ab", "a", "aa", "ab", "aab", "aB", ".", "", "", "_", "x", " "))
        flags = " ".join(randomizer.choices(pool, k=randomizer.randrange(1, 8)))
        # Older rg anchors --null-data at embedded LF as well, and its
        # inverted passthru keeps printing selected prefixes past -m.
        # Test those semantics against the targeted rg 16 release only.
        args = flags.split()
        if not modern:
            if "-x" in args and "--null-data" in args:
                args = [item for item in args if item != "--null-data"]
            if "-v" in args and "--passthru" in args:
                args = [item for item in args if item != "--passthru"]
        yield [*args, "-e", pattern], data


def sort_cases(modern):
    # Times interleave across directories, include a pre-epoch value and
    # differ by one nanosecond. Equal keys must keep discovery order.
    tree = Path("times")
    (tree / "sub").mkdir(parents=True)
    for i, (name, modified) in enumerate((
        ("last.txt", 300), ("sub/first.txt", -100), ("middle.rs", 101),
        ("sub/middle.txt", 100), ("tie.txt", 101), (".hidden", 50),
    )):
        path = tree / name
        path.write_bytes(b"miss\n" if name == "tie.txt" else b"foo\nfoo\n")
        os.utime(path, ns=(1_000_000_000 * (6 - i), modified))
    (tree / "link").symlink_to("sub/first.txt")
    # Only list files before checking access order. Searching their
    # contents with either executable can update these timestamps.
    for option in ("--sort", "--sortr"):
        yield [option, "accessed", "--files", "--hidden", "times"], b""
        yield [option, "accessed", "--files", "-0", "times/last.txt", "times/sub"], b""
    for order in ("--sort modified", "--sortr=modified"):
        for mode in ("--files", "--files -L0 --path-separator=| --color=always",
                     "--files -g *.txt", "-nC1 foo", "-c --include-zero foo",
                     "-m1 -n foo", "-l0 foo", "--files-without-match foo", "-q missing"):
            yield [*order.split(), *mode.split(), "times"], b""
        for mode in ("--files", "-n foo", "-q foo", "-q absent"):
            yield [*order.split(), *mode.split(), "times/last.txt", "-", "times/sub",
                   "missing", "times/last.txt"], b"foo stdin\n"
        if modern:
            yield [*order.split(), "--in0=-", "-n", "foo"], b"times/last.txt\0times/sub\0times/tie.txt"
    for order in ("--sort=none", "--sortr none", "--sortr path --sort-files",
                  "--sort modified --no-sort-files", "--sort accessed --sortr path",
                  "--sort-files --sort=modified", "--sort invalid"):
        yield [*order.split(), "--files", "times"], b""


def command_cases(modern):
    """Check the public CLI with rg's normal regex mode and explicit path order."""
    sample = (b"cat\ncatalog\nCAt food\ncat 42\nfoo:1\ncar 5\nDog\n\tcat!\n\n"
              b"foox\nababc\nabcab\n10 22 333\na.c\nfoo:59\n42:cat")
    for pattern in ("cat", "^cat", "cat$", "c.t", "[0-9]+", "foo:[0-9]", "cat|Dog",
                    "(ab)+c", "a{1,2}", r"\d+", "[^a-z]+", r"\w+", r"\.", "^$", "$",
                    "a*", "[a-z]?", "[", "(", "a{3,2}"):
        for mode in ("", "-n", "-c", "-o", "-Hbon --column", "--count-matches",
                     "-i", "-w", "-x", "-nC1", "-vm2", "-q"):
            yield [*mode.split(), "-e", pattern], sample
    for flags in ("-F", "--fixed-strings", "--no-fixed-strings",
                  "-F --no-fixed-strings", "--no-fixed-strings -F"):
        yield [*flags.split(), "a.c"], sample
    yield from sort_cases(modern)

    # Check per-file reset of numbers, byte offsets, context, limits and
    # status with repeated paths, stdin and a missing file between hits.
    for paths in (["repo"], ["repo/a.txt", "repo/b.txt"],
                  ["repo/a.txt", "missing", "repo/b.txt"],
                  ["repo/a.txt", "repo/b.txt", "repo/a.txt"], ["-", "repo/b.txt"],
                  ["repo/b.txt", "-"], ["repo", "-"]):
        for mode in ("-n", "-c", "-vc", "-H0l", "-q", "-o --column", "-I", "-nC1", "--count-matches",
                     "-nH --passthru", "-vnb", "-c --include-zero", "--files-without-match",
                     "-m1n", "-cm1"):
            yield ["-j1", "--sort", "path", *mode.split(), "foo", *paths], sample
    if modern:
        yield ["foo", "-", "repo/a.txt", "-"], sample
        for limit in (0, 1, 2, 3, 4, 9, 17):
            for mode in ("-nb", "-c --include-zero", "-o", "-oc", "-v", "--files-without-match"):
                yield ["--max-bytes", str(limit), *mode.split(), "foo", "repo/a.txt", "repo/b.txt"], b""
            yield [f"--max-bytes={limit}", "-n", "."], b"\xff\xfe" + "foo".encode("utf-16le")
            yield [f"--max-bytes={limit}", "-n", "f.o"], b"\xef\xbb\xbffoo\nfoo"
            yield [f"--max-bytes={limit}", "-Uo", r"cat\ncat"], sample
        for limit in (4096, 4097, 262144, 262145):
            yield ["-c", "--max-bytes", str(limit), "foo"], b"x" * (limit - 3) + b"foofoo\nfoo"
        yield ["--max-bytes=2", "--max-bytes=4", "-C1", "cat"], sample
        yield ["--max-bytes=3", "--files", "--sort=path", "repo"], sample
        yield ["--max-bytes=1K", "."], sample
        for flags in ("-G a.txt", "-G*.txt", "--glob-not=s", "--glob-not *.{txt,rs}",
                      "-G *.txt -g a.txt", "-g *.txt -G b.txt", "-G !a.txt", "-G !!b.txt",
                      "-G *.txt --glob-case-insensitive", "-G a.txt --iglob *.TXT", "-G s/"):
            for mode in ("--files", "-n foo"):
                yield ["--sort=path", *flags.split(), *mode.split(), "repo"], sample
        yield ["-nG*.txt", "foo", "repo/a.txt"], sample
        yield ["--files", "-G"], sample
        # Expand lists in argument order, including before a positional
        # pattern. Preserve whitespace, raw Unix names and duplicate paths.
        Path("lines").write_bytes(b"repo/b.txt\r\nrepo/a.txt")
        Path("new\nline").write_bytes(b"foo\n")
        Path(os.fsdecode(b"bad-\xff")).write_bytes(b"foo\n")
        raw = b"new\nline\0space here.txt\0bad-\xff\0repo/b.txt"
        Path("raw").write_bytes(raw)
        for args in ("--in lines foo", "--in=lines -e foo repo/b.txt",
                     "foo repo/a.txt --in lines --in0 raw repo/b.txt",
                     "--files -0 --in0=raw --in lines", "foo --in lines -",
                     "-f - --in lines", "foo --in repo/empty repo/b.txt",
                     "foo --in repo/empty", "foo --in missing", "foo --in raw",
                     "--in lines", "-q foo --in lines --in missing",
                     "foo --in - --in -", "foo --in - -", "-f - --in -"):
            yield args.split(), b"foo\n"
        for rows in (b"repo/a.txt\n", b"repo/a.txt\r\nrepo/b.txt\n", b"repo/a.txt\n\n",
                     b"repo/s\n", b"-\n", b"", b"repo/a.txt\x00", b"repo/empty\n" * 400 + b"repo/b.txt"):
            yield ["--sort=path", "--in", "-", "-n", "foo"], rows
        yield ["--in0=-", "--files", "-0"], raw
        Path("stream").write_bytes(b"repo/a.txt\0-\0repo/b.txt\0")
        yield ["--in0", "stream", "foo"], b"foo stdin\n"
        yield ["--in0", "stream", "foo", "-"], b"foo stdin\n"
    for flags in ("", "--hidden", "--max-depth=1", "-d2", "-d0", "--max-filesize 10",
                  "--max-filesize 1K", "-g *.txt", "-g !b.txt", "-g*.rs", "--iglob=*.TXT",
                  "-g *.txt -g !a.txt", "--no-ignore", "-u", "-uu"):
        for mode in ("--files", "--files -0", "-cn foo", "-n foo", "-n f.o", "-q foo"):
            yield ["--sort", "path", *flags.split(), *mode.split(), "repo"], sample
    for flags in ("--no-ignore-parent", "--no-ignore-vcs", "--no-ignore-dot",
                  "--no-ignore-exclude", "--no-require-git", "--ignore-file-case-insensitive",
                  "--one-file-system", "--sortr path"):
        yield ["--files", "--sort", "path", *flags.split(), "repo"], sample
    yield ["--files", "--sort=path", "--glob-case-insensitive", "-g", "*.txt", "repo"], sample
    yield ["-n", "--path-separator=|", "foo", "repo/a.txt"], sample
    yield ["--files", "--sort=path", "--path-separator", r"\x00", "repo"], sample
    for sep in ("", r"\x00", r"\t", r"\xzz", " / "):
        yield ["-HnC1", "--column", "--field-match-separator", sep,
               "--field-context-separator", sep, "--context-separator", sep, "foo"], sample
    for mode in ("-H", "-H0", "-Hc", "-nC1", "-nH --no-heading"):
        yield ["--heading", *mode.split(), "foo", "repo/a.txt", "repo/empty", "repo/b.txt"], sample
    for mode in ("-trust", "-Trust", "--type=rust", "--type-not=rust"):
        yield ["--files", "--sort=path", mode, "repo"], sample
    for flags, pattern in (("-iw", "cat"), ("-iF", "Σ"), ("-Fi", "a.b"), ("-i", "K")):
        yield [*flags.split(), pattern], "cat 猫cat CAT\nΣ ς σ\nA.b aXb\nK k\n".encode()
    yield ["--files", "--sort=path", "--type-add", "src:include:rust,py", "-tsrc", "repo"], sample
    yield ["--files", "--type-clear=rust", "--type-add=rust:*.TXT", "-trust", "repo"], sample
    for mode in ("", "-o", "-b", "-I", "-N", "-C1", "-v"):
        yield ["--vimgrep", *mode.split(), "a|t"], sample
    for mode in ("-M3", "-nM3 --max-columns-preview", "-oM3", "-M3 -C1", "-M0"):
        yield [*mode.split(), "x+"], "xxx\nxxxx\nno match\nééééx\nxxx".encode()
    # Compare the actual ANSI bytes, including resets between fields,
    # coalescing adjacent hits, empty matches and replacement spans.
    colors = b"  foo!foofoo a\nfoo x\r\nmiss\n\nfoo\n next\nfoo"
    for flags in ("-Hnb --column", "-Hnbo --column", "-C1", "-vC1", "--trim", "--vimgrep",
                  "-r [$0]", "-o -r [$0]", "-M5", "-M5 --max-columns-preview", "-Hc", "-l0",
                  "--null-data", "--crlf", "-m1 --passthru", "--heading -nH0"):
        for pattern in ("foo", "foo|$", r"\w+"):
            yield ["--color=always", *flags.split(), pattern], colors
    for flags in ("-p", "--pretty", "-pN", "-p --color never", "--color=never -p",
                  "--color ansi", "-p --no-heading", "--color auto", "--color=invalid"):
        yield [*flags.split(), "foo", "repo/a.txt", "repo/b.txt"], b""
    yield ["--color=always", "--files", "-0", "--sort=path", "repo"], b""
    yield ["--color=always", "--files", "--path-separator=|", "--sort=path", "repo"], b""
    yield ["--color=always", "-n", "foo"], b"x" * 40000 + b"foo" * 20 + b"y" * 5000 + b"foo"
    for flags in ("-Unb", "-Uonb", "-UnC1", "-Unr", "-Uor"):
        template = ["<$0>"] if flags.endswith("r") else []
        yield ["--color=always", flags, *template, r"foo\nbar"], b"pre\nfoo\nbar!foo\nbar\nend"
    # Later settings edit a single field or clear its accumulated state.
    for spec in ("match:fg:cyan", "match:bg:blue", "line:bg:yellow", "path:fg:0x1b",
                 "column:fg:0,1,255", "match:none", "line:none", "path:none",
                 "Match:FG:WHITE", "match:style:nobold", "match:fg:0x1,4,0xf0"):
        yield ["--color=always", "-Hnb", "--column", "--colors", spec, "foo"], colors
    for specs in (("match:none", "match:style:underline", "match:bg:black"),
                  ("match:style:italic", "match:style:underline", "match:style:nobold"),
                  ("match:style:intense", "match:bg:yellow", "line:style:intense"),
                  ("match:fg:120", "match:style:intense", "match:style:nointense"),
                  ("match:fg:magenta", "match:style:noitalic", "match:none"),
                  ("path:style:bold", "line:fg:blue", "column:fg:0x10,0x20,0xff")):
        yield ["-pH", "--column", *(f"--colors={s}" for s in specs), "foo"], colors
    if modern:
        for mode in ("-n", "-o", "-vC1", "--passthru", "-r [$0]"):
            yield ["--color=always", "--colors=highlight:bg:cyan", *mode.split(), "foo"], colors
    for spec in ("", "bad:fg:blue", "match:red", "match:style:dim", "match:fg:purple",
                 "match:fg:256", "column:bg:1,2", "line:fg:2,3,4,5", "match:fg:0x",
                 "line:fg:0,1,256", "path:fg:#0000ff", "match:style:", "path:bad:red"):
        yield ["--colors", spec, "foo"], colors
    yield ["--color=never", "--colors=match:fg:cyan", "foo"], colors
    yield ["--color=always", "--colors=path:bg:12", "--files", "-0", "--sort=path", "repo"], b""
    # Cross multiple listing buffer flushes with long ANSI prefixes.
    listing = Path("colored-listing")
    listing.mkdir()
    for i in range(180):
        (listing / f"long-file-prefix-{i}.txt").touch()
    yield ["--files", "--sort=path", "-0", "--color=always", "--colors=path:style:underline",
           "--colors=path:fg:0x11,99,0x66", "--colors=path:bg:0,0,0", str(listing)], b""
    for pattern in ("(?R)^cat$", "(?R).+", "(?R:cat$)|dog$", "(?R)^.+$",
                    "(?R:.{2}){2}", "(?R)cat(?-R:.)cat", "(?RR)."):
        for flags in ("-nbo", "-nboU", "-c", "-r [$0]"):
            yield [*flags.split(), pattern], b"cat\rcat\r\ndog\rcat\ncat"
    for pattern in ("^cat$", ".+", "(?R)^cat$", "(?-R)^cat$"):
        yield ["-nboU", "--crlf", pattern], b"cat\rcat\r\ncat\n"
        yield ["-nbo", "--crlf", pattern], b"cat\r\ncat\rcat\r\ncat\n"
    yield ["-nbo", "--crlf", "^cat$"], b"cat\rcat\r\ncat\n"
    yield ["-Uo", "(?sR)a.b"], b"a\rb\na\nb"
    for engine in ("--engine=default", "--engine=auto", "--engine=bogus"):
        yield [engine, "-o", "foo:[0-9]+"], sample
    for mode in ("-Fo", "-o", "-n", "-c", "-S", "-v", "--count-matches"):
        yield [mode, "-ecat", "--regexp=catalog", "-e", "dog"], sample
    yield ["-F", "-e", "a.c", "-e", "[a-z]"], sample
    Path("patterns").write_bytes(b"^cat\r\nDog$")
    for mode in ("-n", "-c", "-v", "-F", "-o"):
        yield [mode, "-fpatterns", "-e", "foo"], sample
    yield ["-f", "-", "-n", "repo/a.txt"], b"foo\nbar\n"
    yield ["-f", "repo/empty", "repo/b.txt"], b""
    yield ["-vf", "repo/empty", "repo/b.txt"], b""
    for mode in ("", "-n", "-o", "-nob --column", "-v --passthru", "-C1"):
        yield [*mode.split(), "-r", "[$0]$$", "cat|foo"], sample
    yield ["--replace=", "a"], sample
    for template in ("$1-$2", "${word}_${2}", "$8:$missing:$0", "$10-${1}0", "$$1-${1", "$01"):
        yield ["-no", "-r", template, r"(?P<word>[a-z]+)(?::([0-9]+))?"], sample
    yield ["-r", "<$1:$2>", "-e", "x([0-9]+)", "-e", "y([0-9]+)"], b"x12 y7"
    # Replay an empty or skipped group between repeated reads of a capture.
    yield ["-r", "<$2:$1:$2:$0>", r"x(a+)?(b*)!"], b"--xaaabb! x! xb!\n"
    for encoding in ("auto", "none", "utf-8", "utf-16le", "utf-16be", "latin1"):
        data = "the 🌈 cat\n猫 cat\n".encode(encoding if encoding.startswith("utf") else "utf-8")
        yield ["-E", encoding, "-nb", "cat"], data
    for encoding, mark in (("utf-16le", b"\xff\xfe"), ("utf-16be", b"\xfe\xff")):
        yield ["-n", "猫"], mark + ("a" * 4094 + "🌈猫").encode(encoding)
        yield ["--count-matches", "猫"], mark + ("a" * 4094 + "猫猫\n猫").encode(encoding)
    yield ["-EUTF-8", "-a", "-n", "."], b"x\xc2\x80\xf1\x81"
    # A regular file fixes the three-byte probe and 64 KiB raw read.
    # Split the same scalar there and across the 4093-byte ASCII output
    # limit of a 4 KiB decoded block. Check bytes and decoded offsets.
    rainbow = "🌈".encode()
    for boundary in (3, 3 + 4093, 3 + 65536):
        for split in (1, 2, 3):
            data = b"x" * (boundary - split) + rainbow + b"\ncat\n"
            Path("utf8-block").write_bytes(data)
            yield ["-Eutf-8", "-nbo", "--column", "🌈|cat", "utf8-block"], b""
            if modern:
                yield ["-Eutf-8", f"--max-bytes={boundary}", "-nbo", "\ufffd", "utf8-block"], b""
    # Test all eight high-bit positions in a packed word, invalid second
    # bytes, broken continuations, and a valid U+FFFD among replacements.
    broken = (b"\xc0\x80\xe0\x9f\xbf\xed\xa0\x80\xf0\x8f\xbf\xbf\xf4\x90\x80\x80"
              b"\xe1\x80!\xf1\x80\x80!")
    for gap in range(64, 72):
        data = b"abc" + b"x" * gap + "é猫🌈\ufffd".encode() + broken + b"\0cat\n" + b"z" * 80
        yield ["-Eutf-8", "-anb", "^"], data
    # Validate dense groups at both ends of each legal width. Corrupt
    # every lead and continuation in turn. A failed group must retry at
    # its first byte and preserve the valid prefix and the following row.
    groups = (
        ("\u0080\u0400\u0440\u07ff".encode(), (b"\xc0\x80", b"\xc1\xbf")),
        ("\u1000猫\ud7ff\uffff".encode(), (b"\xe0\x9f\xbf", b"\xed\xa0\x80")),
        ("\U00010000\U0010ffff".encode(), (b"\xf0\x8f\xbf\xbf", b"\xf4\x90\x80\x80", b"\xf5\x80\x80\x80")),
    )
    for group, invalid in groups:
        width = len(invalid[0])
        rows = [group * 64]
        for pos in range(len(group)):
            rows.append(group[:pos] + b"!" + group[pos + 1:])
            if pos % width == 0:
                rows.extend(group[:pos] + bad + group[pos + width:] for bad in invalid)
        data = b"abc" + b"\n".join(row + b" cat" for row in rows)
        yield ["-Eutf-8", "-anb", "^"], data
        yield ["-Eutf-8", "-nbo", "--column", "cat"], data
    yield ["--encoding=latin1", "-a", "-n", "."], b"\x80\x82\x97\xff"
    yield ["-Elatin1", "--no-encoding", "-n", "foo"], b"\xef\xbb\xbffoo\n"
    # Every byte, including unmapped positions, replacements, combining
    # characters and directional controls, must survive the comparison.
    for label in (
        *(f"windows-{i}" for i in range(1250, 1259)),
        *(f"cp{i}" for i in range(1250, 1259)),
        *(f"iso-8859-{i}" for i in range(1, 17) if i != 12),
        *(f"latin{i}" for i in range(1, 7)),
        "ascii", "cyrillic", "greek", "arabic", "hebrew", "iso-8859-8-i",
        "windows-874", "tis-620", "ibm866", "cp866", "866", "koi8-r", "koi8",
        "koi8-ru", "koi8-u", "macintosh", "mac", "x-mac-roman", "x-mac-cyrillic",
        "x-mac-ukrainian", "x-user-defined",
    ):
        yield ["-E", label, "-a", "^"], bytes(range(256))
    russian = "мир\nПривет, МИР!\nмир".encode("cp1251")
    yield ["--encoding=WiNdOwS-1251", "-inbo", "--column", "мир"], russian
    yield ["-Ekoi8-u", "-Ecp1251", "-r", "<$1>", "(Привет)"], russian
    yield ["-Ecp1251", "-Elatin1", "-a", "^"], bytes(range(128, 256))
    yield ["-Ecp1251", "-Eunknown", "."], russian
    yield ["-Ecp1251", "-n", "мир"], b"\xef\xbb\xbf" + russian
    yield ["-Elatin1", "-n", "café"], b"\xef\xbb\xbfcaf\xe9\n"
    if modern:
        for limit in (2, 3, 4, 9, 12):
            yield ["-Ecp1251", f"--max-bytes={limit}", "-nb", "."], russian
    # A UTF-16 BOM overrides the code page for just that file. The initial
    # directory probe can hold more raw bytes than one decoded block.
    Path("pages").mkdir()
    Path("pages/a").write_bytes(b"\xff\xfe" + "мир\n".encode("utf-16le"))
    Path("pages/b").write_bytes(b"\x88" * 65537 + russian)
    Path("pages/c").write_bytes(russian)
    for mode in ("-inbo --column", "-ic", "-i --count-matches", "-im1o"):
        yield ["--sort=path", "-Ecp1251", *mode.split(), "мир", "pages"], b""
    # Split a literal inside the 64 KiB raw staging buffer and a decoded
    # output block, with a three-byte UTF-8 expansion before each match.
    for offset in (1365, 65538, 131074):
        Path("pages/block").write_bytes(b"\x80" * offset + b"caf\xe9\ncaf\xe9")
        yield ["-Elatin1", "-nbo", "--column", "café", "pages/block"], b""
    for mode in ("-Unb", "-UnC1", "-Um1 -A2", "-Uvc", "-Unv", "-Uc", "-U --count-matches"):
        yield [*mode.split(), r"cat\ndog"], b"pre\ncat\ndog\nafter\nnext\ncat\ndog\n"
    yield ["-Un", "--crlf", r"a\r?\nb"], b"a\r\nb\r\nx\r\na\nb\n"
    for mode in ("-Uo", "-Uonb", "-Uobn --column", "-UoC1"):
        yield [*mode.split(), r"a\nb|dog"], b"pre\nqa\nb dog\nx\n"
    yield ["-Unbo", r"BEGIN\n\nend"], b"pre\nxx BEGIN\n\nend tail\n"
    yield ["-Unbo", "--multiline-dotall", "x.*?z"], b"x yy\n\nz\nxz"
    yield ["-UFo", "a\nb"], b"qa\nbox\na\nb"
    for mode in ("-U", "-Uo", "-Un", "-UnC1", "-Unob", "-Unb --column"):
        yield [*mode.split(), "-r", "$2:$1", r"([A-Z]+)\n([0-9]+)"], b"id=CAT\n34;\nid=DOG\n52;\n"
    # Stream a record-local -U expression and keep -c counting lines.
    # True cross-line predicates and absolute anchors need the full input.
    for pattern in ("a", "a.", "a|b", "(ab)+", r"\w+", "[a-z]+", "a$", r"\Aa",
                    r"(?-m)^a", "(?s)a.", r"a|b\n", r"a\s"):
        yield ["-Uc", pattern], b"aa a bb aa\naa ab a\nb\n"
    yield ["-U", "--count-matches", "a|b"], b"aa a bb aa\naa ab a\nb\n"
    yield ["-UFc", "a."], b"a. a.\naa ab a\nb\n"
    yield ["-Uc", "needle"], b"needle needle\n" * 300000
    for flag in ("", "--binary", "-uuu", "-a"):
        for mode in ("-n", "-c", "-q", "-l", "--files-without-match", "--count-matches"):
            yield [*flag.split(), mode, "foo", "binary"], sample
    for args in ("--files repo/a.txt", "--files -", "--files -q repo", "--files -d0 repo",
                 "--files -g", "--max-depth -1 x", "--max-filesize 0x10 x",
                 "--max-filesize 18446744073709551615G x", "--max-filesize 1T x",
                 "--sort 1 x", "--files --sort path repo repo/a.txt"):
        yield args.split(), sample


def command_fixtures():
    for name, data in (
        ("repo/a.txt", b"foo foo\nfoo2\nx\n"), ("repo/b.txt", b"food\nabc\nfoo\nfoo!\n"),
        ("repo/.hid", b"foo\n"), ("repo/s/nested.rs", b"foo\n"),
        ("repo/s/inner/q.TXT", b"bar foo\n"), ("repo/empty", b""),
        ("binary/input", b"foo\nfoo\x00bb\n"),
    ):
        file = Path(name)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)


def invoke(command, args, data):
    result = subprocess.run([*command, *args], input=data, capture_output=True, timeout=30)
    return result.returncode, result.stdout, result.stderr


def live(command):
    # The upstream writer stays open. A command with a satisfied limit
    # must finish without a further read or an EOF from the producer.
    cases = [
        (["-c", "-m1", "abcd"], b"1\n"),
        (["--count-matches", "-m1", "abcd"], b"1\n"),
        (["-o", "--column", "-m1", "abcd"], b"1:1:abcd\n"),
        (["--max-bytes=4", "-n", "abcd"], b"1:abcd\n"),
        (["-q", "abcd"], b""),
        (["-l", "abcd"], b"<stdin>\n"),
        (["-m1", "-n", "abcd"], b"1:abcd\n"),
        (["-Eutf-8", "-m1", "-n", "abcd"], b"1:abcd\n"),
        (["-Eutf-16le", "-m1", "-n", "abcd"], b"1:abcd\n"),
        (["-Ecp1251", "-m1", "-n", "abcd"], b"1:abcd\n"),
        (["-Um1", "-n", "abcd"], b"1:abcd\n"),
        (["-Um1", "-n", "abc[d]"], b"1:abcd\n"),
        (["--stop-on-nonmatch", "-c", "abcd"], b"1\n"),
        (["--stop-on-nonmatch", "-n", "abcd"], b"1:abcd\n"),
    ]
    for args, expected in cases:
        with subprocess.Popen([*command, *args], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                payload = "abcd\ngap\nabcd\n" if "--stop-on-nonmatch" in args else "abcd\n"
                proc.stdin.write(payload.encode("utf-16le" if "-Eutf-16le" in args else "utf-8"))
                proc.stdin.flush()
                status = proc.wait(timeout=5)
                output = proc.stdout.read()
                if status or output != expected:
                    raise AssertionError((args, status, output, proc.stderr.read()))
            finally:
                if proc.poll() is None:
                    proc.kill()

    # A complete line must be visible before asking for more data, even
    # when the block ends inside the next match and the pipe stays open.
    with subprocess.Popen([*command, "-nm3", "needle"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            for line, chunk in enumerate((b"needle\nnee", b"dle\nn", b"eedle\n"), 1):
                proc.stdin.write(chunk)
                proc.stdin.flush()
                if not select.select([proc.stdout], [], [], 5)[0]:
                    raise AssertionError(("output delayed", line))
                actual = proc.stdout.readline()
                if actual != f"{line}:needle\n".encode():
                    raise AssertionError((line, actual))
            if proc.wait(timeout=5) or proc.stdout.read():
                raise AssertionError(("unexpected pipe result", proc.returncode))
        finally:
            if proc.poll() is None:
                proc.kill()

    # With no -m limit, a buffered short row must reach the pipe before
    # the next chunk. The following match straddles the two reads.
    with subprocess.Popen([*command, "-nb", "needle"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(b"x" * 127 + b"\nneedle\n" + b"y" * 128 + b"\nnee")
            proc.stdin.flush()
            if not select.select([proc.stdout], [], [], 5)[0] or proc.stdout.readline() != b"2:128:needle\n":
                raise AssertionError("first numbered match missing or delayed")
            proc.stdin.write(b"dle\n")
            proc.stdin.close()
            if proc.wait(timeout=5) or proc.stdout.read() != b"4:264:needle\n":
                raise AssertionError("split numbered match failed")
        finally:
            if proc.poll() is None:
                proc.kill()

    # A hit on a pending row must stay buffered until the separator
    # arrives. Complete hits must be visible while the pipe is open.
    with subprocess.Popen([*command, "-Fo", "needle"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0) as proc:
        try:
            proc.stdin.write(b"needleneedle\n" + b"x\n" * 256 + b"needle")
            proc.stdin.flush()
            for _ in range(2):
                if not select.select([proc.stdout], [], [], 5)[0] or proc.stdout.readline() != b"needle\n":
                    raise AssertionError("batched matches missing or delayed")
            if select.select([proc.stdout], [], [], 0.05)[0]:
                raise AssertionError("match emitted before its record ended")
            proc.stdin.write(b"needle\n" + b"y\n" * 256)
            proc.stdin.close()
            if proc.wait(timeout=5) or proc.stdout.read() != b"needle\n" * 2:
                raise AssertionError("pending matches missing or duplicated")
        finally:
            if proc.poll() is None:
                proc.kill()

    return len(cases) + 3


def verify(command):
    # Multiple file operands must produce deterministic output in argument
    # order, including --heading and mixed stdin/file invocations.
    reference = [os.getenv("RG", "rg"), "--no-config", "-j1"]
    version = subprocess.check_output([reference[0], "--version"]).split()[1].decode()
    modern = int(version.split(".")[0]) >= 16
    for i, (args, data) in enumerate(cases(modern), 1):
        expected = invoke([*reference, "-F"], args, data)
        actual = invoke([*command, "-F"], args, data)
        if actual[:2] != expected[:2] or (actual[0] == 2 and not actual[2]):
            raise AssertionError((i, args, data[:100], expected[0], expected[1][:100],
                                  actual[0], actual[1][:100], actual[2][:200]))

    command_fixtures()
    for j, (args, data) in enumerate(command_cases(modern), 1):
        expected = invoke(reference, args, data)
        actual = invoke(command, args, data)
        if actual[:2] != expected[:2] or (actual[0] == 2 and not actual[2]):
            raise AssertionError((j, args, expected[0], expected[1][:100],
                                  actual[0], actual[1][:100], actual[2][:200]))

    limits = (
        (["a" * 8193], b"", b"literal exceeds"),
        (["-e", "a"] * 1025, b"a\n", b"more than 1024 patterns"),
        (["--files", "-g", "a" * 4096], b"", b"glob too long"),
        (["q"], b"q" * 4000001, b"record exceeds"),
        (["needle"], b"x" * 4000001 + b"\nneedle\n", b"record exceeds"),
        (["--count-matches", "needle"], b"needle" + b"x" * 3999995, b"record exceeds"),
        (["-Fo", "needle"], b"needle" + b"x" * 3999995, b"record exceeds"),
        (["-B4097", "x"], b"x", b"before-context exceeds"),
        (["--files", "--in", "-"], b"x\n" * 8193, b"more than 8192 expanded paths"),
        (["--files", "--in0", "-"], b"x" * 4096, b"path in list exceeds"),
        (["--files", "--in", "-"], b"x" * 524289, b"option input exceeds"),
        # A full list leaves 150,016 cells for sorted paths. Multiple
        # files per root exceed the remaining space before any output.
        (["--files", "--sort=modified", "--in", "-"], (b"repo" + b"/" * 59 + b"\n") * 8192,
         b"time sort storage exhausted"),
        (["-B2", "x"], b"q" * 2500000 + b"\n" + b"q" * 2000000, b"exceed window"),
        (["-U", r"x\ny"], b"x" * 4000001, b"multiline input exceeds"),
        (["-r", "y" * 8193, "x"], b"x\n", b"replacement exceeds"),
        (["-r", "y" * 8192, "x"], b"x" * 513 + b"\n", b"expanded row exceeds"),
    )
    for args, data, error in limits:
        status, out, err = invoke(command, args, data)
        if status != 2 or out or error not in err:
            raise AssertionError((args[:1], status, out[:100], err[:100]))
    pipes = live(command)
    print(f"ogrep {Path(command[-1]).name}: {i} literal and {j} CLI comparisons against rg {version}, "
          f"{len(limits)} limit and {pipes} live pipe checks passed")


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    with tempfile.TemporaryDirectory() as directory:
        os.chdir(directory)
        for file in ("records.txt", "space here.txt"):
            Path(file).write_bytes(b"aaa aaaa\nx\nAa\naa\nnaaaa")
        verify(sys.argv[1:])
