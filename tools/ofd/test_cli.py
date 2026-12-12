"""Run after cargo build --release --locked. Set OFD_TEST_HOST for a separate discovery header."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OIL = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target")) / "release/oil"
HOST = Path(os.environ.get("OFD_TEST_HOST", HERE / "discovery.h"))


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.exe = Path(temp.name) / "ofd"
        subprocess.run(
            [OIL, "build", HERE / "main.oil", "--host", HERE / "test_cli.h", "-o", cls.exe],
            check=True,
        )

    def check(self, args, trace, code=0, output=b"", **statuses):
        env = {k: v for k, v in os.environ.items() if not k.startswith("OFD_TEST_")}
        for stage, status in statuses.items():
            env["OFD_TEST_" + stage.upper()] = str(status)
        run = subprocess.run([self.exe, *args], env=env, capture_output=True, timeout=5)
        self.assertEqual(run.returncode, code, args)
        self.assertEqual(run.stdout, output, args)
        self.assertEqual(run.stderr, b"".join(os.fsencode(x) + b"\0" for x in trace), args)

    def test_default_and_explicit_roots(self):
        self.check([], ["finish"])
        self.check(["needle"], ["pattern", "needle", "finish"])
        self.check(["", "a b", b"x\xff"], ["pattern", "", "root", "a b", "root", b"x\xff", "finish"])

    def test_literal_operands(self):
        self.check(["-"], ["pattern", "-", "finish"])
        self.check(["--"], ["finish"])
        self.check(["--", "--help", "-V"], ["pattern", "--help", "root", "-V", "finish"])
        self.check(["a", "--", "--"], ["pattern", "a", "root", "--", "finish"])

    def test_information_and_errors_skip_search(self):
        for flag in ["-h", "--help"]:
            run = subprocess.run([self.exe, flag], capture_output=True, check=True, timeout=5)
            self.assertIn(b"Usage: ofd", run.stdout)
            self.assertIn(b"-j, --threads N", run.stdout)
            self.assertIn(b"-x, --exec CMD", run.stdout)
            self.assertIn(b"-X, --exec-batch CMD", run.stdout)
            self.assertIn(b"Quote ';'", run.stdout)
            self.assertFalse(run.stderr)
        for flag in ["-V", "--version"]:
            self.check([flag, "ignored"], [], output=b"ofd 0.2.0\n")
        for flag in ["-Z", "--bogus"]:
            self.check([flag, "ignored"], [], 2)

    def test_long_options_keep_order_and_value_bytes(self):
        self.check(
            ["--hidden", "--type=file", "foo", "--extension", "rs", "a", "--type", "d", "b"],
            [
                "option", "hidden", "", "option", "type", "file", "pattern", "foo",
                "option", "extension", "rs", "root", "a", "option", "type", "d",
                "root", "b", "finish",
            ],
        )
        self.check(
            ["--and", "-a", "--format={}={/}", "--extension=", "--exclude=-*", "--size", "-1k"],
            [
                "option", "and", "-a", "option", "format", "{}={/}", "option", "extension", "",
                "option", "exclude", "-*", "option", "size", "-1k", "finish",
            ],
        )
        self.check(
            ["--search-path", "one", "--search-path=two", ""],
            ["option", "search-path", "one", "option", "search-path", "two", "pattern", "", "finish"],
        )

    def test_long_flags(self):
        for name in (
            "hidden", "no-hidden", "ignore", "no-ignore", "no-ignore-vcs", "no-require-git",
            "no-ignore-parent", "prune", "one-file-system", "glob", "regex", "exact", "full-path",
            "follow", "fixed-strings", "absolute-path", "print0", "quiet", "show-errors",
        ):
            self.check(["--" + name], ["option", name, "", "finish"])
        self.check(
            ["--sort", "--strip-cwd-prefix", "--hyperlink", "name"],
            [
                "option", "sort", "", "option", "strip-cwd-prefix", "always",
                "option", "hyperlink", "auto", "pattern", "name", "finish",
            ],
        )
        self.check(
            ["--sort=path", "--strip-cwd-prefix=never"],
            ["option", "sort", "path", "option", "strip-cwd-prefix", "never", "finish"],
        )

    def test_output_and_filter_arguments(self):
        for name, value in (
            ("ignore-file", "a b"), ("ignore-contain", ".git"), ("exclude", "build/*"),
            ("path-separator", ""), ("path-separator", "=>"), ("format", "{/}={}"),
            ("format", ""), ("color", "never"), ("extension", b"x\xff"), ("and", "--"),
        ):
            self.check(["--" + name, value], ["option", name, value, "finish"])
        self.check(["--strip-cwd-prefix", "never"], [
            "option", "strip-cwd-prefix", "always", "pattern", "never", "finish",
        ])

    def test_long_option_errors(self):
        for args in (
            ["--type"], ["--exclude", "--"], ["--extension", "--quiet"], ["--max-depth"],
            ["--hidden="], ["--print0=yes"], ["--strip-cwd-prefix="], ["--version=yes"],
            ["--=arg"], ["--exec"], ["--exec-batch", ";"], ["-x"], ["-X", ";"],
        ):
            self.check(args, [], 2)

    def test_command_boundaries(self):
        for short, long in (("-x", "exec"), ("-X", "exec-batch")):
            start = ["option", long, "fixture"]
            for flag in (short, "--" + long):
                words = ["--help", "--", "a b", "", "{}", "-x", b"bad\xff"]
                argv = [token for word in words for token in ("option", "exec-arg", word)]
                self.check([flag, "fixture", *words], [*start, *argv, "finish"])
                self.check(["foo", flag, "fixture", *words, ";", "-H", "src"],
                           ["pattern", "foo", *start, *argv, "option", "hidden", "",
                            "root", "src", "finish"])
                self.check([flag + "=fixture", "foo"], [*start, "pattern", "foo", "finish"])
                self.check([flag, "fixture"], start, 9, option=9)
            self.check(["-H" + short[1] + "fixture", "name"],
                       ["option", "hidden", "", *start, "pattern", "name", "finish"])
            self.check([short, "fixture", ";", short, "fixture"],
                       [*start, *start, "finish"])

    def test_short_names(self):
        names = {
            "H": "hidden", "I": "no-ignore", "u": "unrestricted", "s": "case-sensitive",
            "i": "ignore-case", "g": "glob", "F": "fixed-strings", "a": "absolute-path",
            "l": "list-details", "L": "follow", "p": "full-path", "0": "print0", "q": "quiet",
        }
        for key, name in names.items():
            self.check(["-" + key], ["option", name, "", "finish"])
        values = {
            "d": ("max-depth", "2"), "E": ("exclude", "*.*"), "t": ("type", "f"),
            "e": ("extension", "rs"), "S": ("size", "-2k"), "o": ("owner", "root"),
            "c": ("color", "never"), "j": ("threads", "1"), "C": ("base-directory", "lib"),
        }
        for key, (name, value) in values.items():
            for suffix in [[key, value], [key + value], [key + "=" + value]]:
                args = ["-" + suffix[0], *suffix[1:], "pattern"]
                self.check(args, ["option", name, value, "pattern", "pattern", "finish"])

    def test_clusters_stop_at_value(self):
        self.check(
            ["-j", "1", "-HItf", "-ers", "", "."],
            [
                "option", "threads", "1", "option", "hidden", "", "option", "no-ignore", "",
                "option", "type", "f", "option", "extension", "rs", "pattern", "",
                "root", ".", "finish",
            ],
        )
        self.check(
            ["a", "-gLd", "3", "dir", "-iE=a=b", "-1p0"],
            [
                "pattern", "a", "option", "glob", "", "option", "follow", "",
                "option", "max-depth", "3", "root", "dir", "option", "ignore-case", "",
                "option", "exclude", "a=b", "option", "full-path", "",
                "option", "print0", "", "option", "max-results", "1", "finish",
            ],
        )
        self.check(["-eHI", "-e="], ["option", "extension", "HI", "option", "extension", "", "finish"])
        self.check(["-VZ"], [], output=b"ofd 0.2.0\n")

    def test_cluster_errors(self):
        for args in [["-HZ"], ["-Hd"], ["-Ht", "--"], ["-He", "-g"], ["-H=1"]]:
            self.check(args, ["option", "hidden", ""], 2)
        self.check(["-HIL", "a"], ["option", "hidden", ""], 3, option=3)
        for key in ["x", "X", "?", "z"]:
            self.check(["-" + key], [], 2)

    def test_modes_and_numbers(self):
        for args in (
            ["-j0"], ["-j", "x"], ["-d-1"], ["--max-depth=+"], ["--min-depth=++1"],
            ["--exact-depth", "18446744073709551616"], ["--max-results="],
            ["--color=sometimes"], ["--hyperlink=1"], ["--strip-cwd-prefix=bad"],
            ["--ignore-file="], ["--search-path", ""], ["-C", ""],
        ):
            self.check(args, [], 2)
        self.check(["-j+1", "-d+0"], ["option", "threads", "1", "option", "max-depth", "0", "finish"])
        n = "18446744073709551615"
        self.check(["--min-depth", n], ["option", "min-depth", n, "finish"])
        self.check(["--newer=1d", "--older", "2h"], [
            "option", "changed-within", "1d", "option", "changed-before", "2h", "finish",
        ])

    def test_result_limit_precedence(self):
        for args in [["-1q"], ["-q1"], ["--max-results=2", "-1q"]]:
            self.check(args, ["option", "quiet", "", "finish"])
        for args in [["-1"], ["--max-results", "2", "-11"]]:
            self.check(args, ["option", "max-results", "1", "finish"])
        for args in [["-1", "--max-results=+2"], ["--max-results=1", "--max-results", "2"]]:
            self.check(args, ["option", "max-results", "2", "finish"])
        self.check(["-1"], ["option", "max-results", "1"], 9, option=9)
        self.check(["--max-results=0", "p", "--", "-1"], [
            "pattern", "p", "root", "-1", "option", "max-results", "0", "finish",
        ])

    def test_host_status(self):
        self.check(["--hidden", "a"], ["option", "hidden", ""], 13, option=13)
        self.check(["a", "b"], ["pattern", "a"], 7, pattern=7)
        self.check(["a", "b", "c"], ["pattern", "a", "root", "b"], 255, root=255)
        self.check([], ["finish"], 1, finish=1)
        self.check([], ["finish"], 2, finish=256)


@unittest.skipUnless(HOST.is_file() or "OFD_TEST_HOST" in os.environ, "discovery header unavailable")
class Discovery(unittest.TestCase):
    """Exercise the real host through argv, including interleaved options and paths."""

    def test_fd(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "ofd"
            subprocess.run(
                [OIL, "build", HERE / "main.oil", "--host", HOST, "--lib", "pcre2-8", "-o", exe],
                check=True,
            )
            cwd = Path(tmp) / "data"
            for name in (
                "src/main.rs", "src/sub/Test.RS", "src/.hidden.rs", "src/skip.rs",
                "other/-dash", "other/more.rs", "other/a b", "other/x=y", "README",
            ):
                path = cwd / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            (cwd / ".ignore").write_text("skip.rs\n")
            env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=tmp, NO_COLOR="1",
                       LS_COLORS="di=31:*.rs=35:fi=32")

            def result(program, args):
                run = subprocess.run([program, *args], cwd=cwd, env=env, capture_output=True, timeout=5)
                return run.returncode, run.stdout

            for args in (
                [], ["-"], ["--", "-dash"], ["", "src", "other"], ["-HItf", "-ers", "", "."],
                ["-j1", "-HItf", "-ers", "", "."], ["-H0tf", "-ers"],
                ["-j2", "-H0tf", "-ers"], ["-j", "8", "-L", "-t", "f", "rs"],
                ["--threads=8", "-q", "main"], ["--threads", "2", "-q", "absent"],
                ["-j8", "-1", "main"], ["-j2", "-l", "main"],
                ["--strip-cwd-prefix", "-0", "-e", "rs"], ["-cnever", "--path-separator=::"],
                ["-calways", "--hyperlink", "-HI0tf"], ["--color=always", "README"],
                ["--format={/}={}", "-HI0tf"], ["--format", "{/.}", "main"],
                ["--hyperlink=never", "--strip-cwd-prefix=never", "main"],
                ["-utf", "-e=rs", "-E", "sub"], ["-g", "*.rs", "-Hd2", "src"],
                ["-gd", "+2", "*.rs"], ["-pgi", "**/sub/*.rs"], ["--exact", "x=y"],
                ["-F", "x=y", "-Cother"], ["-C", "src", "--min-depth", "1", "-t", "d"],
                ["-j1l"], ["--list-details", "-Csrc"], ["-l", "main", "src"],
                ["-j1l", "--batch-size=2"], ["-l", "--batch-size", "1", "-j1"],
                ["-l0"], ["-lq"], ["-la"], ["-l1"], ["-l", "--format={}"],
                ["--prune", "--exact-depth=1"], ["--prune", "-S1b"], ["-S-1k", "--prune"],
                ["--prune", "-d1"], ["--min-depth=2", "--prune"], ["--prune", "--owner=:",
                 "--changed-before=2030-01-01"], ["--batch-size=3", "--max-results=2", "-j1"],
                ["--batch-size=0", "-1", "-j1"], ["--batch-size=3", "--max-results=0"],
                ["--batch-size=3", "--quiet"], ["--batch-size=3", "--print0"],
                ["-e", "rs", "--exclude=Test.*", "-e", "md"], ["-H", "--no-hidden"],
                ["--search-path=src", "--search-path", "other", "--and", "rs", "main|more"],
                ["main", "-a", "src"], ["--and=-dash"], ["-S", "-1k", "-tf"],
                ["-q1", "absent"], ["-1q", "main"], ["-q", "--max-results=1"],
                ["--max-results=2", "-1q"], ["--max-results", "0", "-1", "main"],
                ["-d1", "--exact-depth=2"], ["--max-depth=18446744073709551616"],
                ["-j0"], ["-tunknown"], ["--type", "-H"], ["-Hd"], ["--unknown"],
                ["--hidden="], ["--search-path", "src", "", "other"], ["", "absent"],
                ["["], ["--version=1"],
            ):
                with self.subTest(args=args):
                    actual = result(exe, args)
                    expected = result("fd", args)
                    if "--prune" in args:
                        # Parallel fd can stream these paths in discovery order.
                        # Keep checking our small sorted output, including all
                        # duplicates and terminators, against the complete set.
                        status, paths = expected
                        expected = status, b"".join(sorted(paths.splitlines(keepends=True)))
                    self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
