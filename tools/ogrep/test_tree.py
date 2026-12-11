"""Differential tests for tree.h against single-threaded ripgrep."""

import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def verify():
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "tree"
        subprocess.run(
            ["clang", "-std=gnu11", "-O2", HERE / "test_tree.c", "-o", binary, "-lpcre2-8"],
            check=True,
        )
        root = Path(tmp) / "fixture"
        for rel in ["a.rs", ".hidden", "dir/b.rs", "dir/.skip/q", "dir/more/space file.txt"]:
            item = root / rel
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(b"before\nmatch\n")
        (root / "empty").touch()
        (root / "link").symlink_to("dir")
        (root / "dir/cycle").symlink_to("..")
        num = 0

        def check(options, *operands, exact=False):
            nonlocal num
            num += 1

            def run(command):
                result = subprocess.run(
                    [*command, "--", *operands],
                    cwd=root,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=10,
                    check=False,
                )
                lines = result.stdout
                if not exact:
                    lines = sorted(lines.split(b"\0" if "null" in options else b"\n"))
                return result.returncode, lines

            ref = run(["rg", "--no-config", "--color=never", "-j1", *["--" + s for s in options]])
            actual = run([binary, *options])
            if actual != ref:
                raise AssertionError((options, operands, ref, actual))

        for options in [
            [],
            ["hidden"],
            ["hidden", "no-hidden"],
            ["null"],
            ["max-depth=1"],
            ["max-depth=0"],
            ["max-depth=2"],
            ["quiet"],
            ["follow"],
            ["follow", "no-follow"],
            ["threads=2"],
            ["max-depth=x"],
            ["no-messages", "follow"],
        ]:
            check(["files", *options], ".")
        check(["files"])
        check(["files", "sort=path"], ".", exact=True)
        check(["files", "sortr=path"], ".", exact=True)
        for operand in ["-", "missing", "link", "dir/", ".hidden", "a.rs"]:
            check(["files"], operand)
        for extra in [[], ["line-number"], ["no-filename"], ["files-with-matches"], ["count"]]:
            check(["regexp=match", *extra], "dir")
        check(["regexp=match"], "-")
        check(["regexp=missing"], ".")
        for opts in [
            ["glob=*.rs"],
            ["glob=!*.rs"],
            ["glob=*.rs", "glob=!a.rs"],
            ["glob=!*.rs", "glob=*.rs"],
            ["glob=*.{txt,rs}"],
            ["type=rust"],
            ["type-not=rust"],
            ["type=rust", "type=txt"],
            ["type=all"],
            ["type=unknownfixture"],
            ["iglob=*.RS"],
            ["glob=dir/**"],
            ["glob=dir/**/*.txt"],
            ["glob=/dir/*.rs"],
            ["glob=dir/*"],
            ["glob=[ab].rs"],
            ["glob=.*"],
            ["glob=?*.txt"],
            ["glob=["],
            ["max-filesize=0"],
            ["max-filesize=5k"],
            ["max-filesize=1M"],
            ["max-filesize=18446744073709551615G"],
        ]:
            check(["files", *opts], ".")
        check(["files", "glob=*.txt"], "a.rs")
        check(["regexp=match", "glob=*.rs"], ".")
        (root / ".gitignore").write_text("*.rs\\n")
        check(["files"], ".")
        check(["files", "no-require-git"], ".")
        (root / ".git/info").mkdir(parents=True)
        (root / ".git/info/exclude").write_text("/empty\\n")
        (root / ".ignore").write_text("# comment\\n!a.rs\\n*.txt\\n")
        (root / ".rgignore").write_text("a.rs\\n")
        (root / "dir/.ignore").write_text("!more/space file.txt\\n")
        (root / "manual").write_text("*.txt\\nempty\\n")
        for opts in [
            [],
            ["no-ignore"],
            ["no-ignore-vcs"],
            ["no-ignore-dot"],
            ["no-ignore-exclude"],
            ["hidden"],
            ["glob=*.rs"],
            ["ignore-file=manual"],
            ["no-ignore", "ignore-file=manual"],
            ["hidden", "no-ignore"],
            ["glob=!dir"],
            ["no-ignore", "ignore"],
            ["quiet"],
        ]:
            check(["files", *opts], ".")
        check(["files"], "dir")
        check(["files", "no-ignore-parent"], "dir")
        check(["files"], "a.rs")
        check(["regexp=match"], ".")
        (root / ".ignore").write_text("dir/\\n")
        check(["files"], ".")
        (root / ".ignore").write_text("*.TXT\\n")
        check(["files", "ignore-file-case-insensitive"], ".")
        print(f"{num} traversal parity checks passed")


if __name__ == "__main__":
    verify()
