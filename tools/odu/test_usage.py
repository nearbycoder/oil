"""Check the native usage engine against installed GNU du on the same tree."""

import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "out"


def verify():
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        binary = Path(tmp) / "usage"
        subprocess.run(
            ["clang", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
             HERE / "test_usage.c", "-lm", "-o", binary],
            check=True,
        )
        work = Path(tmp) / "work"
        work.mkdir()
        env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "TZ": "UTC"}
        checked = 0

        def run(command, data=b"", **variables):
            return subprocess.run(command, cwd=work, env=env | variables, input=data,
                                  capture_output=True, timeout=10)

        def check(options=(), paths=(), data=b"", **variables):
            nonlocal checked
            reference = run(["du", *["--" + o for o in options], "--", *paths], data, **variables)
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
        for unit in ("human-readable", "si", "block-size=KiB", "block-size=1KB"):
            check([unit, "inodes", "count-links", "total"], ["many"] * 3)

        sizes = work / "sizes"
        sizes.mkdir()
        for size in (0, 1, 511, 512, 999, 1000, 1001, 1023, 1024, 1025, 1126, 1127, 1536,
                     9900, 9901, 10137, 10138, 10240, 10241, 999000, 999001, 1047552,
                     1047553, 1048576, 1048577, 1073741823, 1073741825):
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
