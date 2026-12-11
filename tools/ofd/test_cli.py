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

    def test_host_status(self):
        self.check(["a", "b"], ["pattern", "a"], 7, pattern=7)
        self.check(["a", "b", "c"], ["pattern", "a", "root", "b"], 255, root=255)
        self.check([], ["finish"], 1, finish=1)
        self.check([], ["finish"], 2, finish=256)


if __name__ == "__main__":
    unittest.main()
