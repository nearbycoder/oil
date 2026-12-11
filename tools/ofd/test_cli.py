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

    def test_host_status(self):
        self.check(["--hidden", "a"], ["option", "hidden", ""], 13, option=13)
        self.check(["a", "b"], ["pattern", "a"], 7, pattern=7)
        self.check(["a", "b", "c"], ["pattern", "a", "root", "b"], 255, root=255)
        self.check([], ["finish"], 1, finish=1)
        self.check([], ["finish"], 2, finish=256)


if __name__ == "__main__":
    unittest.main()
