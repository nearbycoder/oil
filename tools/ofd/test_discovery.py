"""Compile the standalone Oil ABI adapter and compare it with the installed fd."""

import os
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
        print(f"{count} fd parity checks passed")


if __name__ == "__main__":
    verify()
