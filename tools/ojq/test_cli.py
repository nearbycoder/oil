"""Compare the Oil CLI with jq, using a supplied executable or a fresh build."""

import subprocess
import sys
import tempfile
from pathlib import Path


HERE = Path(__file__).resolve().parent


def build(binary):
    subprocess.run(
        [
            HERE.parents[1] / "target/release/oil",
            "build",
            HERE / "main.oil",
            "--host",
            HERE / "query.h",
            "--lib",
            "jq",
            "-o",
            binary,
        ],
        check=True,
    )
    return binary


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ojq = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else build(root / "ojq")
        count = 0

        def run(binary, args, data):
            return subprocess.run(
                [binary, *args], input=data, cwd=root, capture_output=True, timeout=5
            )

        def compare(args, data=b""):
            nonlocal count
            reference = run("jq", args, data)
            actual = run(ojq, args, data)
            assert (actual.returncode, actual.stdout) == (reference.returncode, reference.stdout), (
                args,
                actual,
                reference,
            )
            count += 1

        (root / "a.json").write_bytes(b"1\n2\n")
        (root / "b.json").write_bytes(b"3\n")
        compare([], b'{"key": [true, null]}')
        compare([".a // 42"], b'{"a":0} {}')
        compare(["map(select(. > 1) | . * 2)"], b"[1, 2, 3]")
        compare(["."], b"")
        compare([".", "-"], b"true\nfalse")
        compare(["reduce inputs as $v (. + $v)", "a.json", "b.json"])
        compare(["[input_filename, input_line_number, .]", "a.json", "-", "b.json"], b"9\n")
        compare([".", "missing.json"])
        compare([".[]"], b"false")
        compare(["."], b"{invalid}")
        compare(["1+"], b"1")

        (root / "-n").write_bytes(b"42\n")
        compare(["-."], b"2")
        compare(["-n", "-12"])
        compare(["--", "-length"], b"[1, 2, 3]")
        compare([".", "--", "-n"])
        compare(["--", ".", "-n"])
        compare(["-cs", "add", "a.json", "b.json"])
        compare(["-nc", "[inputs]", "a.json", "-", "b.json"], b"5")
        compare(["[inputs]", "a.json", "-n", "b.json", "-c"])
        compare(["-Rsj", "."], b"ab\ncd\n")
        compare(["-Rr", "ascii_upcase"], b"alpha\nbeta")
        compare(["-bcaSM", "."], '{"z":"λ","a":2}'.encode())
        compare(["-C", "."], b'{"v":true}')
        compare(["-MC", "."], b"1")
        compare(["-CM", "."], b"1")
        compare(["--monochrome-output", ".", "a.json", "--color-output"])
        compare(["-re", "select(. != 0)"], b'"yes" 0')
        compare(["-e", "."], b"true false")
        compare(["--exit-status", "."], b"null")
        compare(["-ne", "empty"])
        compare(["-e", "."])
        compare(["--null-input", "--compact-output", "[inputs]"], b"1 2 3")
        compare(["--raw-input", "--slurp", "--join-output", "."], b"line\nline")
        compare(["--stream", "-c", "."], b'[1,{"x":2}]')
        compare(["--stream-errors", "."], b"[nope]")
        compare(["--seq", "."], b"\x1e1\n\x1e2\n")
        for option in (
            "tab",
            "sort-keys",
            "raw-output",
            "raw-output0",
            "ascii-output",
            "color-output",
            "monochrome-output",
            "unbuffered",
            "binary",
        ):
            compare(["--" + option, "."], '"λ" {"z":[123],"a":5}'.encode())
        compare(["--unknown", "."])
        compare(["--compact", "."], b"null")
        compare(["--indent=3", "."], b"null")
        compare(["-nXr", "1"])
        compare([".", "-x"], b"true")

        compare(["-nc", "--arg", "s", "hello", "--argjson", "j", '{"k":2}', "[$s,$j,$ARGS]"])
        compare(["-n", "--arg", "x", "", "$x", "--arg", "x", "second"])
        compare(["-n", "$ARGS", "--arg", "a", "--", "--arg", "b", "-n"])
        compare(["[$v, .]", "a.json", "--argjson", "v", "false", "b.json", "-c"])
        compare(["-n", "--slurpfile", "a", "a.json", "--rawfile", "b", "b.json", "[$a,$b]"])
        compare(["-n", "--args", "$ARGS", "", "two words", "-1", "--", "-n", "--"])
        compare(["-n", "--args"])
        compare(["--jsonargs", "-c", "[$ARGS,.]", "false", "--", "-1"], b"1 2")
        compare(["-n", "$ARGS", "--jsonargs", "true", "-2", '[1, "x"]'])
        compare(["-n", "--args", "$ARGS", "1", "--jsonargs", "2", "--args", "3"])
        compare(["[$ARGS, .]", "a.json", "--args", "value", "--arg", "x", "-", "-c"])
        compare(["-n", "--jsonargs", "$ARGS", "not-json"])
        compare(["-n", "--argjson", "v", "{", "$v"])
        compare(["-n", "--rawfile", "v", "missing", "$v"])
        for option in ("arg", "argjson", "rawfile", "slurpfile"):
            compare(["--" + option])
            compare([".", "--" + option, "x"], b"1")
        compare(["--indent"])
        compare(["--indent", "4"], b"[1,2]")
        for indent in ("-1", "-01", "-0", "0", "+4", "4", "7", "8", "-2", "x", "+-1"):
            compare([".", "--indent", indent], b'{"a":[1,2]}')

        (root / "twice.jq").write_text(". * 2")
        (root / "-script").write_text("[$ARGS, .]")
        (root / "broken.jq").write_text("1+")
        (root / "lib").mkdir()
        (root / "lib" / "math.jq").write_text("def twice: . * 2;")
        (root / "main.jq").write_text('include "math"; [twice, $name]')
        compare(["-f", "twice.jq"], b"6")
        compare(["--from-file", "twice.jq", "a.json", "b.json"])
        compare(["twice.jq", "-f", "a.json", "-c"])
        compare(["-f", "--args", "--", "-script", "-n", "arg"], b"null")
        compare(["-fc", "--arg", "name", "hi", "main.jq", "-Llib", "a.json"])
        compare(["-cfLlib", "main.jq", "--arg", "name", "test", "-"], b"7")
        compare(["-cL", "lib", 'include "math"; [twice]'], b"8")
        compare(["--library-path", "lib", 'include "math"; twice'], b"4")
        compare(['include "math"; twice', "a.json", "-L", "lib", "b.json"])
        compare(["-Lmissing", "-Llib", 'include "math"; twice'], b"2")
        compare(["-f", "broken.jq"], b"1")
        compare(["-f", "absent.jq"])
        for option in ("-L", "-cL", "--library-path", "-f", "-cf", "--from-file"):
            compare([option], b"1")
        for option in ("-h", "--help", "-nh", "-V", "--version", "--build-configuration"):
            result = run(ojq, [option, "--bad"], b"invalid json")
            assert result.returncode == 0 and b"ojq" in result.stdout and not result.stderr, result
            if option in ("-h", "--help", "-nh"):
                assert b"--from-file" in result.stdout and b"--args" in result.stdout, result
        print(f"ojq CLI passed {count} jq comparisons")


if __name__ == "__main__":
    main()
