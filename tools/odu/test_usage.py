"""Check the native usage engine against installed GNU du on the same tree."""

import errno
import os
import resource
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "out"


def check_descriptor_budget(work, binary, env):
    # Three standard streams, a --files0-from reader and four directories.
    # Give the oracle its normal limits so it can supply every output row.
    def limit():
        resource.setrlimit(resource.RLIMIT_NOFILE, (8, 8))

    root = work / "deep"
    root.mkdir()
    outside = work / "outside"
    outside.mkdir()
    (outside / "other").write_bytes(b"elsewhere")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        # Pass PATH_MAX and the descriptor budget independently. Both
        # direct children and links have pending siblings on the way up.
        for depth in range(64):
            name = "cut" if depth == 32 else "d" * 80
            os.mkdir(name, dir_fd=fd)
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
            if depth % 4 == 0:
                for link in ("first", "second"):
                    os.symlink(outside, link, dir_fd=fd)
            for leaf in ("one", "skip", "two"):
                with os.fdopen(os.open(leaf, os.O_CREAT | os.O_WRONLY, dir_fd=fd), "wb") as f:
                    f.write(b"x" * (1 + depth))
            os.close(fd)
            fd = child
    finally:
        os.close(fd)
    (work / "roots").write_bytes(b"deep/\0outside\0")
    cases = [
        ["bytes", "all", "total"],
        ["inodes", "all", "dereference", "null"],
        ["bytes", "dereference", "count-links", "all", "total"],
        ["block-size=1", "separate-dirs", "exclude=skip", "total"],
        ["apparent-size", "time", "time-style=+%s.%N", "max-depth=16"],
        ["inodes", "dereference-args", "all", "exclude=second", "total"],
        ["inodes", "dereference", "count-links", "summarize"],
    ]
    for flags in cases:
        options = [*flags, "files0-from=roots"]
        # GNU du uses full path lookups under -L. Test its logical
        # traversal within PATH_MAX, and its physical traversal beyond it.
        if "dereference" in flags:
            options.append("exclude=cut")
        expected = subprocess.run(["du", *["--" + flag for flag in options]], cwd=work, env=env,
                                  check=True, capture_output=True, timeout=15)
        actual = subprocess.run([binary, *options, "--"], cwd=work, env=env, preexec_fn=limit,
                                capture_output=True, timeout=15)
        assert actual.returncode == 0 and not actual.stderr, (options, actual.stderr)
        assert actual.stdout == expected.stdout, (options, len(actual.stdout), len(expected.stdout))
    # The Oil walker can also resolve links beyond PATH_MAX. Each of 32
    # aliases contributes the target directory and its one file with -l.
    logical = subprocess.run([binary, "inodes", "dereference", "count-links", "summarize",
                              "--", "deep/"], cwd=work, env=env, preexec_fn=limit, check=True,
                             capture_output=True, timeout=15)
    assert logical.stdout == b"321\tdeep/\n" and not logical.stderr, logical
    return len(cases)


def check_time_formats(work, check):
    # Include a negative second, a leap day, and both occurrences of 01:30
    # either side of a fall-back transition. None depend on zoneinfo files.
    times = {
        "before": -1_500_000_000,
        "epoch": 0,
        "leap": 951_827_696_012_300_000,
        "summer": 1_636_263_000_123_456_789,
        "winter": 1_636_266_600_999_999_999,
    }
    for path, ns in times.items():
        (work / path).touch()
        os.utime(work / path, ns=(ns, ns))
    formats = (
        "full-iso", "long-i", "i", "+%F %T.%N %Z %z %:z %::z %:::z",
        "+%s.%N|%12s|%_12s|%-12s|%04q|%_3q|%-2q|%q",
        "+%1N %3N %6N %12N %-N %_N %-4N %_12N %0N %^N %#3N %ON %EN",
        "+%_z %-z %3z %08z %_:z %-::z %12:::z %+10:z",
        "+%1d %2j %1m %1H:%1M:%1S %_d %-5d %12F %+6Y %+12F %OY %G-W%V-%u",
        "+%12EC %-6Ey %+6EY %_Oy %OE %#Eb %Ez %Eq",
        "+%a %^A %b %#B %c %D %r %R %x %X %p %P %Z %n%t%Q %%N %%%N %%",
        "+%^f %:N %9::Z %_12::::z %3%N %3%Y %N%",
        "+%Y=%m\n%H:%M\n%s.%N%", "+" + "abc%T" * 48 + "%N" + "xyz" * 64,
    )
    for style in formats:
        check(["time", "time-style=" + style, "total", "null"], list(times),
              TZ="EST5EDT,M3.2.0,M11.1.0", TIME_STYLE="bad")
    for zone in ("UTC0", "NST3:30", "NPT-5:45", "XYZ0:00:45", "<-00>0"):
        check(["time", "time-style=+%F %T %Z %z %:z %::z %:::z %_z %-:z %12::z"],
              ["epoch"], TZ=zone)
    for style in ("posix-posix-iso", "posix-locale", "posix-+%F\n%T", "+%F\n%T\n%N"):
        check(["time"], ["leap"], TIME_STYLE=style)
    for style in ("", "locale", "posix-iso", "long-isoX", "iso\n"):
        check(["time-style=" + style, "time"], ["epoch"], TIME_STYLE="iso")


def check_time_tree(work, check):
    (work / "left/sub/deep").mkdir(parents=True)
    (work / "right").mkdir()
    (work / "left/sub/deep/new").write_bytes(b"new")
    (work / "left/near").write_bytes(b"near")
    (work / "right/hard").hardlink_to(work / "left/sub/deep/new")
    (work / "right/other").write_bytes(b"other")
    (work / "entry").symlink_to("left")
    (work / "left/sub/link").symlink_to("../../right/other")
    (work / "right/back").symlink_to("../left/sub")
    (work / "dangling").symlink_to("missing")
    # Set directory timestamps last, and the shared inode only once. The
    # latest child, its hard link and the link text have distinct roles.
    stamps = {
        "left/near": 101, "left/sub/deep/new": 102, "right/other": 100,
        "left/sub/link": 103, "right/back": 99, "entry": 104, "dangling": 105,
        "left/sub/deep": 97, "left/sub": 96, "left": 98, "right": 95,
    }

    def reset_times():
        for name, tick in stamps.items():
            os.utime(work / name, ns=(1_500_000_000_000_000_000 - tick,
                                     1_600_000_000_000_000_000 + tick), follow_symlinks=False)

    reset_times()
    timed = ["bytes", "time", "time-style=+%s.%N", "total"]
    for policy in ([], ["dereference-args"], ["dereference"], ["dereference", "count-links"],
                   ["count-links"], ["dereference", "no-dereference"]):
        for roots in (["entry", "right"], ["right", "left", "entry"],
                      ["right/hard", "left", "dangling", "right/other"]):
            check([*timed, *policy, "all", "null"], roots)
        check([*timed, *policy, "separate-dirs", "max-depth=1"], ["left", "right"])
        check([*timed, *policy, "summarize", "files0-from=-"],
              data=b"entry\0right\0left/sub/deep\0")
    for options in (["max-depth=0"], ["exclude=link"], ["exclude=sub"], ["threshold=-3"],
                    ["threshold=4", "separate-dirs"], ["inodes", "threshold=2"]):
        check([*timed, "all", *options], ["left", "right"])
    # Traversing a directory can itself update atime. Restore it before
    # each process so both see exactly the same starting metadata.
    for which in ("at", "ac", "u", "use"):
        check([*timed, "all", "time=" + which], ["left", "right"], before=reset_times)
    for which in ("c", "st", "status"):
        check([*timed, "all", "time=" + which], ["left", "right"])
    for name, tick in stamps.items():
        os.utime(work / name, ns=(-tick, -tick), follow_symlinks=False)
    for paths in (["left", "right"], ["right/other", "left"], ["entry", "right"]):
        check([*timed, "all", "dereference-args"], paths)
        check([*timed, "separate-dirs"], paths)


def check_scaling(check):
    # Thresholds compare raw usage. Values that display identically can
    # straddle a cutoff, and the grand total includes filtered-out entries.
    for cutoff, unit, paths in (
        ("1KB", "KiB", [999, 1000, 1001]),
        ("1KiB", "1KB", [1023, 1024, 1025]),
        ("1126", "human-readable", [1025, 1126, 1127]),
        ("9901", "si", [9900, 9901, 9999, 10000, 10001]),
        ("10K", "human-readable", [10137, 10138, 10239, 10240, 10241]),
        ("999001", "si", [999000, 999001, 999999, 1000000, 1000001]),
        ("1047553", "human-readable", [1047552, 1047553, 1048575, 1048576, 1048577]),
    ):
        roots = ["sizes/" + str(n) for n in paths]
        for threshold in (cutoff, "-" + cutoff):
            options = ["apparent-size", "threshold=" + threshold, "total"]
            check(options, roots, DU_BLOCK_SIZE=unit, BLOCK_SIZE="3", BLOCKSIZE="1")
            check(["bytes", "threshold=-1", *options, "block-size=" + unit], roots,
                  DU_BLOCK_SIZE="7", POSIXLY_CORRECT="")
    for options in (["block-size=3000", "threshold=-4096"], ["threshold=4096", "si"],
                    ["block-size=7", "apparent-size", "threshold=1025", "separate-dirs"],
                    ["threshold=-1KiB", "human-readable", "bytes", "block-size=1K"],
                    ["inodes", "block-size=KiB", "threshold=-2"],
                    ["threshold=3", "bytes", "inodes", "si", "separate-dirs"]):
        check([*options, "all", "total"], ["tree", "tree/file"], DU_BLOCK_SIZE="MB")
    for size in ("", "bad", "0", "0KiB", "-3", "512B", "3.5K", "2KBjunk", "Ki", "MBx", "pB",
                 "1Z", "18446744073709551616"):
        check(["apparent-size", "threshold=1000", "all", "total"], ["sizes"],
              DU_BLOCK_SIZE=size, BLOCK_SIZE="1", BLOCKSIZE="3", POSIXLY_CORRECT="1")
        check(["block-size=" + size, "total"], ["sizes"], DU_BLOCK_SIZE="1")
    for variables in (dict(BLOCK_SIZE="512B", BLOCKSIZE="KiB"), dict(BLOCKSIZE="3.5K"),
                      dict(BLOCK_SIZE="", BLOCKSIZE="1"), dict(BLOCKSIZE="si")):
        check(["apparent-size", "threshold=-1KiB", "all", "total"], ["sizes"], **variables)
        check(["apparent-size", "block-size=3", "all", "total"], ["sizes"], **variables)


def check_unit_transitions(work, check):
    # GNU rounds up, including just below a unit transition. Compare the
    # byte before, at and after every tenths boundary through 10 units, the
    # promotion cutoff and an integral boundary in the three-digit range.
    folder = work / "transitions"
    folder.mkdir()
    for base, mode in ((1000, "si"), (1024, "human-readable")):
        for power in range(1, 7):
            unit = base ** power
            boundaries = {unit - unit // base, 11 * unit, 99 * unit, 100 * unit}
            boundaries.update(unit * tenth // 10 for tenth in range(10, 101))
            sizes = sorted({value + delta for value in boundaries for delta in (-1, 0, 1)
                            if value + delta < 2 ** 63})
            paths = []
            for size in sizes:
                path = folder / str(size)
                with path.open("wb") as f:
                    try:
                        f.truncate(size)
                    except OSError as error:
                        # Some filesystems cannot represent an exabyte
                        # sparse file. Keep testing all representable sizes.
                        if error.errno not in (errno.EFBIG, errno.EINVAL):
                            raise
                        path.unlink()
                        break
                paths.append(str(path.relative_to(work)))
            if paths:
                check(["bytes", mode, "total", "null"], paths)
                for path in paths:
                    (work / path).unlink()


def verify():
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        binary = Path(tmp) / "usage"
        flags = []
        if os.getenv("ODU_PORTABLE"):
            flags.append("-DOD_PORTABLE_DIRENT")
        if os.getenv("ODU_SANITIZE"):
            flags.extend(["-fsanitize=address,undefined", "-fno-omit-frame-pointer"])
        subprocess.run(
            ["clang", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
             *flags, HERE / "test_usage.c", "-lm", "-o", binary],
            check=True,
        )
        work = Path(tmp) / "work"
        work.mkdir()
        env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "TZ": "UTC"}
        checked = 0

        def run(command, data=b"", **variables):
            return subprocess.run(command, cwd=work, env=env | variables, input=data,
                                  capture_output=True, timeout=10)

        def check(options=(), paths=(), data=b"", before=None, **variables):
            nonlocal checked
            if before:
                before()
            reference = run(["du", *["--" + o for o in options], "--", *paths], data, **variables)
            if before:
                before()
            engine = run([binary, *options, "--", *paths], data, **variables)
            if (engine.returncode, engine.stdout) != (reference.returncode, reference.stdout):
                raise AssertionError((options, paths, variables, engine, reference))
            if reference.returncode:
                assert engine.stderr, (options, paths)
            checked += 1

        tree = work / "tree"
        deep = tree / "child" / "nested"
        deep.mkdir(parents=True)
        (tree / "empty").mkdir()
        (tree / "zero").touch()
        (tree / "file").write_bytes(b"abc")
        (tree / ".hidden").write_bytes(b"x" * 1025)
        (deep / "line\nbreak").write_bytes(b"\x00" * 4097)
        (deep / "link").symlink_to("../../file")
        with (deep / "hole").open("wb") as sparse:
            sparse.truncate(1_048_577)
        os.mkfifo(tree / "fifo")

        check()
        check(["all", "total", "null"])
        for options in ([], ["all"], ["bytes"], ["inodes"], ["apparent-size", "all"],
                        ["separate-dirs", "all"], ["summarize"], ["max-depth=0", "all"],
                        ["max-depth=1", "all"], ["max-depth=2", "inodes", "separate-dirs"],
                        ["summarize", "max-depth=0"], ["max-depth=3", "max-depth=1"]):
            check([*options, "total"], ["tree"])
        for paths in (["tree///"], ["tree/."], ["tree//child///nested"],
                      ["tree/file", "tree/empty", "tree/zero"], ["missing", "tree/file"],
                      ["tree/file/"], [""], ["", "tree/empty"], ["tree", "/dev/null"]):
            check(["bytes", "all", "total"], paths)
        for options in (["all", "summarize"], ["max-depth=1", "summarize"],
                        ["max-depth=-1"], ["max-depth="], ["max-depth=bad"],
                        ["max-depth=9223372036854775808"], ["unknown"], ["all=1"]):
            check(options)
        protected = work / "protected"
        protected.mkdir()
        protected.chmod(0)
        try:
            check(["inodes", "total"], ["protected", "tree/file"])
        finally:
            protected.chmod(0o700)
        # Readable siblings must contribute to partial totals after an error.
        # A privileged runner could read the protected subtree despite mode 0.
        denied = tree / "child" / "denied"
        denied.mkdir()
        (denied / "hidden").write_bytes(b"x" * 16384)
        denied.chmod(0)
        try:
            if not os.access(denied, os.R_OK):
                for opts in (["bytes"], ["inodes"], ["block-size=512"], ["separate-dirs"]):
                    check([*opts, "total", "all"], ["tree", "protected"])
                result = run([binary, "bytes", "all", "total", "--", "tree", "tree/file"])
                assert result.returncode == 1 and b"denied" in result.stderr, result
                assert b"tree/file\n" in result.stdout and b"denied/hidden\n" not in result.stdout
                assert result.stdout.endswith(b"\ttotal\n")
        finally:
            denied.chmod(0o700)
        (denied / "hidden").unlink()
        denied.rmdir()
        links = work / "links"
        nested = links / "sub"
        nested.mkdir(parents=True)
        (links / "original").write_bytes(b"12345")
        (nested / "hard").hardlink_to(links / "original")
        (nested / "single").write_bytes(b"text")
        (nested / "parent").symlink_to("..")
        (links / "self").symlink_to(".")
        (links / "alias").symlink_to("sub")
        (links / "file-link").symlink_to("sub/single")
        (work / "root-link").symlink_to("links")
        (work / "broken").symlink_to("absent")
        (work / "loop").symlink_to("loop")
        os.link(links / "file-link", links / "hard-link", follow_symlinks=False)
        for options in ([], ["count-links"], ["dereference-args"], ["dereference"],
                        ["dereference", "count-links"], ["dereference", "no-dereference"],
                        ["dereference", "dereference-args"], ["dereference-args", "dereference"]):
            for paths in (["links"], ["root-link"], ["root-link/"], ["links", "root-link"],
                          ["links/sub/single", "links/sub/single", "links"],
                          ["links/alias", "links/sub"], ["broken", "loop", "tree/file"]):
                check([*options, "all", "bytes", "total"], paths)
            check([*options, "all", "inodes", "separate-dirs", "total"], ["links", "links"])
        devices = work / "devices"
        devices.mkdir()
        (devices / "null").symlink_to("/dev/null")
        if Path("/proc").is_dir() and os.stat("/proc").st_dev != devices.stat().st_dev:
            (devices / "other").symlink_to("/proc")
        check(["inodes", "all", "one-file-system", "dereference", "total"],
              ["devices", "/dev/null"])
        many = work / "many"
        many.mkdir()
        for i in range(250):
            (many / str(i)).touch()
            (many / (str(i) + "-copy")).hardlink_to(many / str(i))
        check(["inodes", "all", "total"], ["many"])
        check(["inodes", "total"], ["many", "many/0", "many"])
        # Unprinted leaves must still affect the right parent and the
        # unfiltered grand total. Cover both saved and counted hard links.
        for opts in (["summarize", "threshold=1"], ["all", "max-depth=0", "count-links"],
                     ["all", "max-depth=1", "separate-dirs"], ["threshold=-4"],
                     ["count-links", "one-file-system"], ["separate-dirs", "count-links"]):
            for units in ("bytes", "inodes", "block-size=1"):
                check([units, *opts, "total"], ["tree", "many", "many/0", "tree/file"])
        for unit in ("human-readable", "si", "block-size=KiB", "block-size=1KB"):
            check([unit, "inodes", "count-links", "total"], ["many"] * 3)

        # More than three directory-read batches, with nested directories
        # that interrupt iteration and leave a long list of pending siblings.
        wide = work / "wide/a/b"
        wide.mkdir(parents=True)
        for i in range(720):
            path = wide / (str(i) + "-" + "x" * (i % 191))
            if not i % 39:
                path.mkdir()
                path /= "child"
            # Fresh small writes on a compressed filesystem can switch
            # from delayed allocation to inline between the two scans.
            with path.open("wb") as f:
                f.truncate(1 + i % 17)
        for opts in (["bytes", "all", "null"], ["inodes", "all", "exclude=*xx"],
                     ["summarize", "count-links"], ["separate-dirs", "block-size=1"]):
            check([*opts, "total"], ["wide"])

        sizes = work / "sizes"
        sizes.mkdir()
        for size in (0, 1, 511, 512, 999, 1000, 1001, 1023, 1024, 1025, 1126, 1127, 1536,
                     9900, 9901, 9999, 10000, 10001, 10137, 10138, 10239, 10240, 10241,
                     999000, 999001, 999999, 1000000, 1000001, 1047552, 1047553, 1048575,
                     1048576, 1048577, 1073741823, 1073741825):
            with (sizes / str(size)).open("wb") as file:
                file.truncate(size)
        for spec in ("1", "3", "512", "1024", "1K", "1k", "K", "KB", "KiB", "MiB", "MB",
                     "10kB", "2M", "g", "1TiB", "1E", "1EB", "0x100", "010", "+123", "'K",
                     "18446744073709551615", "si", "human-readable"):
            check(["bytes", "block-size=" + spec, "all", "total"], ["sizes"])
        for options in (["human-readable"], ["si"], ["bytes", "si"], ["bytes", "human-readable"],
                        ["human-readable", "bytes"], ["bytes", "block-size=1K", "si"],
                        ["si", "block-size=3"], ["block-size=1M", "apparent-size"],
                        ["block-size=3"], ["apparent-size", "inodes"]):
            check([*options, "all", "total"], ["tree", "sizes"])
        for threshold in ("0", "+0", "1", "-1", "1000", "1kB", "-1000", "K", "1KiB", "-1K",
                          "1M", "-1MiB", "-9223372036854775808", "9223372036854775807"):
            check(["apparent-size", "all", "total", "threshold=" + threshold], ["sizes"])
        for options in (["inodes", "threshold=-2"], ["inodes", "threshold=3"],
                        ["bytes", "threshold=1", "threshold=-1025"],
                        ["separate-dirs", "threshold=4097"], ["threshold=-1"]):
            check([*options, "all", "total"], ["tree"])
        for option in ("block-size=0", "block-size=-1", "block-size=1B", "block-size=1Z",
                       "block-size=1.5M", "block-size=18446744073709551616", "block-size=",
                       "threshold=-0", "threshold=1g", "threshold=-K", "threshold=8E",
                       "threshold=9223372036854775808", "threshold=-9223372036854775809"):
            check([option, "total"], ["sizes"])
        for variables in (dict(POSIXLY_CORRECT=""), dict(BLOCKSIZE="1"),
                          dict(BLOCK_SIZE="1K", BLOCKSIZE="1"), dict(DU_BLOCK_SIZE="si"),
                          dict(DU_BLOCK_SIZE="bad", BLOCK_SIZE="1"),
                          dict(DU_BLOCK_SIZE="KiB", BLOCK_SIZE="7", POSIXLY_CORRECT="1")):
            check(["apparent-size", "all"], ["sizes"], **variables)
            check(["bytes", "all"], ["sizes"], **variables)
        check_scaling(check)
        check_unit_transitions(work, check)

        for pattern in ("", "*", ".*", "tree", "child", "child/", "*/nested", "nested/hole",
                        "tree/*/hole", "tree/*/*", "child/*", "?ile", "[fl]*", "line*break"):
            check(["all", "bytes", "total", "exclude=" + pattern], ["tree"])
        check(["all", "inodes", "exclude=tree/", "total"], ["tree/"])
        check(["all", "inodes", "exclude=broken", "exclude=missing", "dereference", "total"],
              ["broken", "tree/missing", "tree"])
        check(["bytes", "all", "exclude=original", "exclude=alias", "total"], ["links"])
        patterns = work / "patterns"
        patterns.write_bytes(b"hole\r\n*.tmp\n\nfile \t\n.hidden")
        check(["all", "bytes", "total", "exclude-from=patterns", "exclude=link"], ["tree"])
        for data in (b"", b"hole\r\n", b"hole  \n", b" hole\n", b"hole\0bad\n", b"child\nfile"):
            check(["inodes", "all", "total", "exclude-from=-"], ["tree"], data)
        repeated = work / "repeated/sub"
        repeated.mkdir(parents=True)
        for name in ("a", "a\\", "*\\", "x[", "who?", "with*star"):
            (repeated / name).write_bytes(name.encode())
        roots = ["repeated//sub", "repeated///sub/", "repeated//sub/a"]
        for pattern in ("/sub", "//sub", "/s*", "/*", "/sub/*", "*/sub", "repeated/*",
                        "/su[b]", r"/su\b", "", "a\\", "*\\", "\\*\\", r"who\?", r"x\[",
                        r"with\*star", r"sub/with\*star", "a?", "a\\\\"):
            check(["all", "bytes", "count-links", "total", "exclude=" + pattern], roots)
            check(["all", "bytes", "count-links", "total", "exclude-from=-"], roots,
                  data=(pattern + "\n").encode())
        for name in ("missing", "tree", ""):
            check(["exclude-from=" + name, "total"], ["tree"])
            check(["files0-from=" + name, "total"])

        (work / "-").touch()
        (work / "names").write_bytes(b"tree/file\0-\0tree/child\0tree/child/nested/hole")
        check(["bytes", "files0-from=names", "all", "total"])
        check(["inodes", "files0-from=missing", "files0-from=names", "count-links", "total"])
        check(["files0-from=names", "total"], ["tree/file"])
        check(["exclude-from=-", "files0-from=names", "total"], data=b"child\nhole")
        for data in (b"", b"\0", b"tree/file", b"tree/file\0", b"-\0tree/zero\0",
                     b"\0tree/file\0\0tree/empty", b"missing\0tree\0tree",
                     b"tree/child/nested/line\nbreak\0tree/file\0tree\0",
                     b"links\0links/sub/single\0links\0", b"broken\0root-link"):
            check(["all", "bytes", "files0-from=-", "total", "null", "dereference"], data=data)

        dates = work / "dates"
        (dates / "child").mkdir(parents=True)
        (dates / "child" / "new").write_bytes(b"latest")
        (dates / "first").write_bytes(b"a")
        for name, stamp in (("child/new", 1_234_567_890_012_345_678),
                            ("first", 1_234_567_890_012_300_000), ("child", 2_000_000_000),
                            (".", 1_000_000_000)):
            os.utime(dates / name, ns=(345_678_901_234_567_890, stamp))
        for style in ("full-iso", "long-iso", "iso", "f", "+", "+%s.%N", "+%Y-%m-%d\n%T",
                      "+%F %T.%3N %6N %12N %-N %_N %:z %::z %:::z %q %%N", "+" + "abc" * 64):
            check(["all", "bytes", "total", "time", "time-style=" + style], ["dates"],
                  TZ="EST5")
        for options in ([], ["separate-dirs"], ["max-depth=0"], ["exclude=new"],
                        ["threshold=-1"], ["time-style=bad", "time-style=iso"],
                        ["time=ctime", "time"], ["inodes", "null", "time-style=full-iso"]):
            check(["time", "bytes", "total", "all", *options], ["dates"], TIME_STYLE="+%s.%N")
        for which in ("atime", "access", "use", "a", "ctime", "status", "s", "mtime", "bad"):
            check(["time=" + which, "time-style=full-iso"], ["dates/first"])
        for style in ("iso", "locale", "posix-full-iso", "+%H:%M\n%F", "bad", ""):
            check(["time", "total"], ["dates"], TIME_STYLE=style)
        check(["time-style=invalid"], ["dates"])
        check(["time-style=invalid", "time"], ["dates"])
        check(["time", "time-style=full-iso", "total", "files0-from=-"])
        old = work / "old"
        old.mkdir()
        (old / "file").touch()
        for name in (old, old / "file"):
            os.utime(name, ns=(-2_345_000_000, -2_345_000_000))
        for paths in (["old"], ["tree/file", "old"], ["old/file"]):
            check(["time", "time-style=+%s.%N", "all", "total"], paths)
        check_time_tree(work, check)
        check_time_formats(work, check)

        # Only two small writes, with a hole crossing the 32-bit boundary.
        with (work / "sparse64").open("wb") as sparse:
            sparse.write(b"head")
            sparse.seek(2**32 + 510)
            sparse.write(b"tail")
        info = (work / "sparse64").stat()
        assert info.st_size == 2**32 + 514
        for opts in (["bytes"], ["block-size=1"], ["human-readable"], ["si"],
                     ["apparent-size", "threshold=4G", "block-size=512"],
                     ["threshold=4G"], ["apparent-size", "threshold=-4G"]):
            check([*opts, "total"], ["sparse64"])
        (work / "sparse64").unlink()

        raw = os.fsdecode(b"raw-\xff\t\n")
        (work / raw).write_bytes(b"raw")
        check(["null", "bytes", "total"], [raw])
        check(["null", "inodes", "files0-from=-"], data=os.fsencode(raw) + b"\0")
        # Some filesystems support sparse files all the way up to OFF_MAX.
        with (work / "huge").open("wb") as huge:
            try:
                huge.truncate(2**63 - 1)
            except OSError:
                pass
            else:
                for unit in ("human-readable", "si", "block-size=1"):
                    check(["bytes", unit, "count-links", "total"], ["huge", "huge"])
                    check(["bytes", unit, "count-links", "total"], ["huge", "huge", "tree/file"])
            finally:
                huge.truncate(0)

        # Descendant paths can exceed PATH_MAX even when the argument is short.
        long_root = work / "long"
        long_root.mkdir()
        fd = os.open(long_root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            name = "d" * 230
            for _ in range(20):
                os.mkdir(name, dir_fd=fd)
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
            check(["inodes"], ["long"])
        finally:
            os.close(fd)
        checked += check_descriptor_budget(work, binary, env)
        if Path("/dev/full").exists():
            with open("/dev/full", "wb") as full:
                failed = subprocess.run([binary, "--", "tree"], cwd=work, stdout=full,
                                        stderr=subprocess.PIPE, timeout=10)
                assert failed.returncode == 1 and failed.stderr
        reuse = run([binary, "--test-reuse"])
        assert reuse.returncode == 0
        expected = run(["du", "-b", "--exclude=child", "tree"]).stdout
        assert reuse.stdout == expected + run(["du", "tree"]).stdout
        print(f"{checked} du parity checks and API reuse passed")


if __name__ == "__main__":
    verify()
