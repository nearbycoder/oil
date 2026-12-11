"""Run after cargo build --release --locked. Exercise the compiled Oil CLI."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OIL = ROOT / "target/release/oil"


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
        env = dict(os.environ)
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
            self.assertFalse(run.stderr)
        for flag in ["-V", "--version"]:
            self.check([flag, "ignored"], [], output=b"ofd 0.1.0\n")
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

    def test_long_option_errors(self):
        for args in (
            ["--type"], ["--exclude", "--"], ["--extension", "--quiet"], ["--max-depth"],
            ["--hidden="], ["--print0=yes"], ["--strip-cwd-prefix="], ["--version=yes"],
            ["--=arg"], ["--exec", "echo"],
        ):
            self.check(args, [], 2)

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
                "option", "exclude", "a=b", "option", "max-results", "1",
                "option", "full-path", "", "option", "print0", "", "finish",
            ],
        )
        self.check(["-eHI", "-e="], ["option", "extension", "HI", "option", "extension", "", "finish"])
        self.check(["-VZ"], [], output=b"ofd 0.1.0\n")

    def test_cluster_errors(self):
        for args in [["-HZ"], ["-Hd"], ["-Ht", "--"], ["-He", "-g"], ["-H=1"]]:
            self.check(args, ["option", "hidden", ""], 2)
        self.check(["-HIL", "a"], ["option", "hidden", ""], 3, option=3)
        for key in ["x", "X", "?", "z"]:
            self.check(["-" + key], [], 2)

    def test_host_status(self):
        self.check(["--hidden", "a"], ["option", "hidden", ""], 13, option=13)
        self.check(["a", "b"], ["pattern", "a"], 7, pattern=7)
        self.check(["a", "b", "c"], ["pattern", "a", "root", "b"], 255, root=255)
        self.check([], ["finish"], 1, finish=1)
        self.check([], ["finish"], 2, finish=256)


if __name__ == "__main__":
    unittest.main()
