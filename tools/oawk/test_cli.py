"""Run with python3 tools/oawk/test_cli.py after building out/oawk."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

OAWK = Path(__file__).resolve().parents[2] / "out" / "oawk"


class CommandLine(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)

    def check(self, args, expected="", *, data="", status=0):
        result = subprocess.run(
            [OAWK, *args],
            cwd=self.cwd,
            env=dict(os.environ, LC_ALL="C", PATH=""),
            input=data.encode(),
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(
            (result.returncode, result.stdout),
            (status, expected.encode()),
            (args, result.stderr),
        )

    def test_inline_program(self):
        self.check(
            ['BEGIN {print "start"} {print $1} END {print NR}'],
            "start\none\ntwo\n2\n",
            data="one 1\ntwo 2",
        )
        self.check([""], data="ignored\n")
        self.check([], status=2)

    def test_input_order(self):
        (self.cwd / "first file").write_text("a\nb\n")
        (self.cwd / "last").write_text("d\n")
        self.check(
            ["{print NR,FNR,FILENAME,$0}", "first file", "-", "last"],
            "1 1 first file a\n2 2 first file b\n3 1 - c\n4 1 last d\n",
            data="c\n",
        )

    def test_assignment_operands(self):
        self.check(
            ["BEGIN {print x+0} {print _n1,x,$1} END {print NR}", "_n1=a=b", "x=2"],
            "0\na=b 2 line\n1\n",
            data="line\n",
        )
        self.check(["{print FILENAME,$1}", "", "x="], "- line\n", data="line\n")
        (self.cwd / "rows").write_text("data\n")
        self.check(
            ["{print x,$1} END {print x}", "x=1", "rows", "x=2", "rows", "x=3"],
            "1 data\n2 data\n3\n",
            data="skip\n",
        )

    def test_equals_in_filenames(self):
        for path in ["1x=y", "x-y=z", "=empty"]:
            (self.cwd / path).write_text("file\n")
            self.check(["{print}", path], "file\n", data="skip\n")

    def test_short_options(self):
        self.check(
            ["-F,", "-v", "x=a=b", "-vOFS=|", "BEGIN {print x} {print $2,x}", "x=c"],
            "a=b\ntwo|c\n",
            data="one,two\n",
        )
        self.check(["-F", "", "{print NF,$2}"], "3 b\n", data="abc\n")
        self.check(["-F=", "{print $2}"], "value\n", data="key=value\n")
        self.check(["-vFS=:", "-F", ",", "{print $1}"], "a:b\n", data="a:b,c\n")
        self.check(["-F,", "-vFS=:", "{print $1}"], "a\n", data="a:b,c\n")

    def test_program_files(self):
        (self.cwd / "begin.awk").write_text("BEGIN {print x}")
        (self.cwd / "rows.awk").write_text("{print $2}\nEND {print NR}")
        self.check(
            ["-f", "begin.awk", "-vx=ready", "-frows.awk", "-F,"],
            "ready\nb\n1\n",
            data="a,b\n",
        )
        (self.cwd / "input").write_text("file\n")
        self.check(["-f-", "input"], "file\n", data="{print}\n")
        self.check(["-frows.awk", "-"], "b\n1\n", data="a b\n")

    def test_end_of_options(self):
        (self.cwd / "-vname=value").write_text("literal\n")
        (self.cwd / "print.awk").write_text("{print}\n")
        self.check(["--", "{print}", "-vname=value"], "literal\n")
        self.check(["-f", "print.awk", "--", "-vname=value"], "literal\n")
        self.check(["-F", "--", "{print $2}"], "y\n", data="x--y\n")

    def test_invalid_options(self):
        for args in [
            ["-F"], ["-v"], ["-f"], ["--"], ["-F,"], ["-vx=1", "--"],
            ["-z", "{print}"], ["-vbad", "{print}"], ["-fmissing"],
        ]:
            self.check(args, status=2, data="skip\n")

    def test_errors(self):
        self.check(["{"], status=2)
        self.check(['{print} END {print "end"}', "missing", "-"], data="skip\n", status=2)
        self.check(["END {print 1/0}"], status=2)


if __name__ == "__main__":
    unittest.main()
