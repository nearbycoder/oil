"""Compile the standalone Oil ABI adapter and compare it with the installed fd."""

import os
import socket
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def verify():
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "discovery"
        subprocess.run(
            [
                "clang", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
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
        env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=tmp, NO_COLOR="1")
        count = 0

        def check(options=(), *args, cwd=root):
            nonlocal count

            def run(command):
                return subprocess.run(
                    command, cwd=cwd, env=env, capture_output=True, timeout=5, check=False
                )

            native = run(["fd", *["--" + opt for opt in options], "--", *args])
            engine = run([binary, *options, "--", *args])
            if (native.returncode, native.stdout) != (engine.returncode, engine.stdout):
                raise AssertionError((options, args, native, engine))
            count += 1

        check()
        for pattern in (
            "", "abc", "AbC", "É", "é", r"^a.*\.txt$", r"^\p{L}\.md$", r"\D\.txt$",
            "^(abc|foo)", "(?i)ABC", "missing", "[", "lib/sub",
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

        for pattern in (
            "lib/", "/lib", "**/sub/**", "lib/*", "lib/**/foo.rs", "lib/**", "*.txt",
            "{lib,other}", "*/b.txt", ".*", "[", "!abc",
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
        print(f"{count} fd parity checks passed")


if __name__ == "__main__":
    verify()
