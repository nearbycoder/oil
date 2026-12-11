"""Run with python3 tools/oawk/test_cli.py after scripts/tools.sh oawk."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

OAWK = Path(__file__).resolve().parents[2] / "out" / "bin" / "oawk"


class CommandLine(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)

    def check(self, args, expected="", *, data="", status=0):
        result = self.invoke(args, data)
        self.assertEqual(
            (result.returncode, result.stdout),
            (status, expected.encode()),
            (args, result.stderr),
        )

    def invoke(self, args, data="", locale="C"):
        return subprocess.run(
            [OAWK, *args],
            cwd=self.cwd,
            env=dict(os.environ, LC_ALL=locale, PATH=""),
            input=data.encode(),
            capture_output=True,
            timeout=5,
        )

    def test_nested_array_depth(self):
        key = "a" + "[1]" * 64
        self.check([f'BEGIN {{{key}="ok";asort(a);print {key}}}'], "ok\n")
        self.check([f'BEGIN {{{key}[1]="too deep"}}'], status=1)
        # Sorting into a child can increase depth without a deeper subscript.
        self.check([f'BEGIN {{{key}=7;asort(a,b[1])}}'], status=2)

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

    def test_binary_record_error_is_deferred(self):
        # Buffered reads may see a NUL beyond the current record. Report
        # the error only if the program actually advances into that record.
        data = "ok,7\nbad,\0\n"
        (self.cwd / "binary").write_text(data)
        for filenames in ([], ["binary"]):
            with self.subTest(filenames=filenames):
                self.check(["-F,", "{print $2}", *filenames], "7\n", data=data, status=2)
                self.check(
                    ["-F,", "{s+=$2; exit} END {print s,NF,$0}", *filenames],
                    "7 2 ok,7\n",
                    data=data,
                )

    def test_pipe_can_exit_before_eof(self):
        self.check_live_pipe(
            ["-F,", "{s+=$2; exit} END {print s,$1,$2,$0}"],
            b"key,0008\n", b"8 key 0008 key,0008\n",
        )
        self.check_live_pipe(
            ["--csv", "{print NR,NF,$1,$2; exit}"],
            b'"one\r\ntwo","3,4"\r\n', b"1 2 one\ntwo 3,4\n",
        )
        self.check_live_pipe(
            ['BEGIN{RS=""}{print NR,NF,$0,length(RT);exit}'],
            b"\n\none\ntwo\n\n\nnext", b"1 2 one\ntwo 3\n",
        )

    def test_paragraph_binary_lookahead(self):
        data = "first\nsecond\n\n\0bad"
        (self.cwd / "binary").write_text(data)
        for filenames in ([], ["binary"]):
            self.check(['{RS="";print $0; if(NR==2)exit}', *filenames],
                       "first\nsecond\n", data=data)
            self.check(['{RS="";print $0}', *filenames],
                       "first\nsecond\n", data=data, status=2)

    def check_live_pipe(self, args, data, expected):
        with subprocess.Popen(
            [OAWK, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            cwd=self.cwd,
        ) as proc:
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
                self.assertEqual(proc.wait(timeout=5), 0)
                self.assertEqual(proc.stdout.read(), expected)
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_csv_options(self):
        (self.cwd / "data").write_bytes(b'"two,three","x""y"\r\n')
        (self.cwd / "script").write_text("{print ARGIND,FNR,NF,$1,$2}")
        for option in ("-k", "--csv"):
            self.check(
                ["-f", "script", option, "-vOFS=|", "data", "-"],
                '1|1|2|two,three|x"y\n2|1|2|one\ntwo|3\n', data='"one\ntwo",3\n',
            )
            self.check([option, "{print NR;exit}"], "1\n", data="x,y\na,\0b\n")
            self.check([option, "{print NR}"], "1\n", status=2, data="x,y\na,\0b\n")

    def test_character_positions_and_flag_clusters(self):
        for options, length in [([], 3), (["-k"], 3), (["--characters-as-bytes"], 7),
                                (["-b"], 7), (["-bkvx=7"], 7), (["-kkbF:"], 7)]:
            with self.subTest(options=options):
                result = self.invoke([*options, "{print length($1)}"], "aé🌍\n", locale="C.utf8")
                self.assertEqual((result.returncode, result.stdout), (0, f"{length}\n".encode()))
        self.check(["-kkvOFS=|", "{print $1,$2}"], "x,y|a\n", data='"x,y",a\n')
        self.check(["-kbZ", "{print}"], status=2)

    def test_non_decimal_flag(self):
        for args in [["-n"], ["--non-decimal-data"], ["-bn"]]:
            self.check([*args, "{print $1+0,$2+0}"], "16 8\n", data="0x10 010\n")
        self.check(["-kn", "{print $1+0,$2+0}"], "16 8\n", data='"0x10",010\n')
        self.check(["{print $1+0,$2+0}"], "0 10\n", data="0x10 010\n")

    def test_numeric_updates_preserve_interpreter_rounding(self):
        # NaN spelling is platform-specific. The sign and the rounding of a
        # large counter must agree across scalar, vector and pipe execution.
        args = [
            "-F,",
            "BEGIN {NR=9007199254740992; a=b=c=1} {a+=$1; b=b+$1; c*=$1} "
            "END {print a,b,c,NR,FNR,NF,$0}",
        ]
        for tail in ("", "1,2\n" * 80):
            with self.subTest(length=len(tail)):
                data = "1,2\n-NaN,2\n+NaN,2\n" + tail
                (self.cwd / "rows").write_text(data)
                pipe = self.invoke(args, data)
                self.assertEqual(pipe.returncode, 0)
                self.assertTrue(pipe.stdout)
                self.check([*args, "rows"], pipe.stdout.decode())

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

    def test_argv(self):
        (self.cwd / "rows").write_text("data\n")
        self.check(
            [
                "-vtag=initial",
                "BEGIN {print ARGC,ARGV[0],ARGV[1],ARGIND; delete ARGV[2]} "
                "{print ARGIND,ARGV[ARGIND],tag,$0; ARGV[4]=FILENAME} "
                "END {print ARGIND,tag,(2 in ARGV),length(ARGV)}",
                "tag=first", "ignored", "rows", "missing", "tag=last",
            ],
            "6 oawk tag=first 0\n3 rows first data\n4 rows first data\n5 last 0 5\n",
        )
        self.check(
            ['BEGIN {ARGV[ARGC++]="rows"} {print ARGIND,FILENAME,$0}'],
            "1 rows data\n",
            data="ignored\n",
        )
        self.check(
            ['BEGIN {ARGV[1]=""; ARGC=3} {print ARGIND,FILENAME,$0}', "rows", "x=1", "bad"],
            "2 - stdin\n",
            data="stdin\n",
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

    def test_program_sources(self):
        (self.cwd / "rows.awk").write_text("{total+=$2}")
        self.check(
            ["--source=BEGIN {total=1}", "-e", 'BEGIN {print "start",total}',
             "-frows.awk", "--source", "{print NR,total}", "-eEND {print total}", "-F,"],
            "start 1\n1 3\n2 6\n6\n",
            data="a,2\nb,3\n",
        )
        self.check(["-ke{print $1}", "-e", "END {print NR}"], "a,b\n1\n", data='"a,b",c\n')
        self.check(["-e", "", "BEGIN {print 8}"], "8\n")
        self.check(["--source=", "-e", "BEGIN {print 9}"], "9\n")
        self.check(["-e", "{print", "-e", "}"], status=1)
        for args in [["--source="], ["-e"], ["--source"], ["-E"], ["--exec"]]:
            self.check(args, status=1)

    def test_exec_option(self):
        # Every argument after -E is a file, including -- and name=value.
        (self.cwd / "read.awk").write_text("{print FILENAME,$0,x}")
        names = ["--help", "--", "-vx=4", "x=7"]
        for name in names:
            (self.cwd / name).write_text("data\n")
        for flags in [["-E", "read.awk"], ["--exec=read.awk"], ["-bEread.awk"]]:
            self.check(
                ["-vx=3", "-e", "BEGIN {print ARGC}", *flags, *names],
                "5\n" + "".join(f"{name} data 3\n" for name in names),
            )
        self.check(["--exec", "read.awk", "x=missing"], status=2)

    def test_end_of_options(self):
        (self.cwd / "-vname=value").write_text("literal\n")
        (self.cwd / "print.awk").write_text("{print}\n")
        self.check(["--", "{print}", "-vname=value"], "literal\n")
        self.check(["-f", "print.awk", "--", "-vname=value"], "literal\n")
        self.check(["-F", "--", "{print $2}"], "y\n", data="x--y\n")

    def test_long_options(self):
        (self.cwd / "x=y.awk").write_text("BEGIN {print x} {print $2}")
        self.check(
            ["--field-separator=:", "--assign=x=a=b", "--file=x=y.awk"],
            "a=b\nb\n",
            data="a:b\n",
        )
        self.check(
            ["--file", "x=y.awk", "--field-separator", ":", "--assign", "x=1"],
            "1\nb\n",
            data="a:b\n",
        )
        self.check(["--field-separator=", "{print $2}"], "b\n", data="abc\n")
        self.check(["--field-separator==", "{print $2}"], "b\n", data="a=b\n")

    def test_help(self):
        for args in [["-h"], ["--help"], ["-F,", "--help"]]:
            result = self.invoke(args)
            self.assertEqual(result.returncode, 0)
            for text in [b"Usage: oawk", b"--field-separator", b"--assign", b"--file"]:
                self.assertIn(text, result.stdout)
        (self.cwd / "--help").write_text("data\n")
        self.check(["{print}", "--help"], "data\n")
        (self.cwd / "print.awk").write_text("{print}\n")
        self.check(["--file=print.awk", "--", "--help"], "data\n")

    def test_invalid_options(self):
        (self.cwd / "begin.awk").write_text('BEGIN {print "skip"}')
        for args in [
            ["-F"],
            ["-v"],
            ["-f"],
            ["--"],
            ["-F,"],
            ["-vx=1", "--"],
            ["-z", "{print}"],
            ["-vbad", "{print}"],
            ["-fmissing"],
            ["--field-separator"],
            ["--assign"],
            ["--file"],
            ["--file="],
            ["--assign=", "{print}"],
            ["--unknown", "{print}"],
            ["--files=bad", "{print}"],
            ["--help=yes"],
            ["--file=begin.awk", "--unknown"],
            ["-fbegin.awk", "--assign"],
        ]:
            self.check(args, status=2, data="skip\n")

    def test_errors(self):
        self.check(["{"], status=1)
        self.check(["BEGIN {print 1/0} {print}"], data="skip\n", status=2)
        (self.cwd / "rows").write_text("first\n")
        self.check(
            ['{print} END {print "end"}', "rows", "missing", "-"],
            "first\n",
            data="skip\n",
            status=2,
        )
        self.check(["END {print 1/0}"], status=2)


if __name__ == "__main__":
    unittest.main()
