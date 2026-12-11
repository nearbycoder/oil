"""Compare the Oil CLI with jq, using a supplied executable or a fresh build."""

import json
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


def projections(compare, root):
    # Compare complete stdout, status and (where requested) diagnostic positions.
    data = (
        b' {"_x2":{"y":{"z":"first"}},"z":"outer","other":[1,{"z":"inner"}]}\r\n'
        b'{"_x2": { "y" : {"z":"second","z":"last"} }}\n'
        b'{"_x2":{"y":{"z":2}},"_x2":{"y":{}}}\n'
        b'{"_x2":{"y":null}}\n{"_x2":null}\n{}\n'
        b'{"_x2":{"y":{"z":"present"}},"\\u005fx2":{"y":{"z":"escaped"}}}\n'
    )
    compare(["-re", "._x2.y.z"], data)
    compare(["--raw-output", '.["_x2"]."y"["z"]'], data)
    compare(["-r", ".missing.key"], data)
    compare(["-r", '.["a.b"][""]["build-id"]'], b'{"a.b":{"":{"build-id":"v1"}}}\n')
    for key in ("", "a b", "123", 'a"\\b', "line\nbreak", "nul\0key", "é大阪⚡", "🚲"):
        record = {key: {"x": "café 北京 🙂"}, "extra": [{"x": False}, None]}
        encoded = (json.dumps(record) + "\n" + json.dumps(record, ensure_ascii=False) + "\n").encode()
        compare(["-re", ".[" + json.dumps(key) + "].x"], encoded)
    compare(["-r", r'."\u0061"'], b'{"a":"one","\\u0061":"two"}\n{"a":"three"}\n')
    compare(["-r", r'.["\(1+1)"]'], b'{"2":"computed"}\n')
    compare(["-r", '.a // "none"'], b'{"a":false}\n{}\n')
    compare(["-r", ".a?"], b'[]\n{"a":true}\n')

    prefix = b'{"a":"first"}\n'
    suffix = b'{"a":"last"}\n'
    escaped = br'{"a":"\"\\\/\b\f\n\r\t\u0000\u03bb\ud83d\ude00"}' + b"\n"
    compare(["-r", ".a"], prefix + escaped + suffix)
    # JSON output can borrow a validated plain string with its quotes.
    # Backslashes, DEL, NUL and control characters need jq's canonical spelling.
    quoted = (
        prefix + escaped + b'{"a":"\x7f"}\n{"a":"\\/\\u007f"}\n{"a":""}\n'
        + '{"a":"λ 🐦\u2028"}\n'.encode() + b'{"a":-0.250}\n{"a":false}\n'
        + b'{"a":{"z":1,"a":[1,2]}}\n[]\n' + suffix
    )
    for flags in ([], ["-ce"], ["-S"], ["--tab"], ["--indent", "0"], ["-r"], ["-j"],
                  ["--raw-output0"]):
        compare([*flags, " \t .a\r\n "], quoted, check_stderr=True)
    (root / "lines.jq").write_text('  .[" a "]\n')
    compare(["-cf", "lines.jq"], b'{" a ":"ok"}\n{"a":1}\n')
    compare(["-r", ".a"], escaped.replace(br"\u0000", b"") * 3)
    compare(["-r", ".a"], b'{"a":"a\\tb","b":"\\n","a":"\\u2603"}\n{"a":"\\n","a":"last"}\n')
    compare(["-r", ".a"], b'{"a":"\\n","other":"\\q"}\n', check_stderr=True)
    compare(["-r", ".a"], b'{"a":"\xff\xed\xa0\x80"}\n{"a":"\xc0\x80"}\n')
    compare(["-r", ".a"], b'\xef\xbb\xbf{"a":1}\n' + suffix)
    numbers = b"0 -0 -35 999999999999999 123456789012345678901234567890 0.0100 -2.5e+12 1e999 01 NaN"
    compare(["-re", ".a"], b"".join(b'{"a":' + n + b'}\n' for n in numbers.split()))
    compare(["-re", ".a"], b"".join(b'{"a":"ok","v":' + n + b'}\n' for n in numbers.split()))
    for tail in (
        b"", b" \n", b"{}\n", b'{"a":false}\n', b'{"a":null}\n', b'{"a":0}\n',
        b'{"a":""}\n', b'{"a":"false"}\n', b'{"a":"null"}\n',
    ):
        compare(["-re", ".a"], tail)
        compare(["-re", ".a"], prefix + tail)

    for middle in (
        b'{"a":[1,false,{"k":2}]}\n{"a":{"z":0,"b":[null]}}\n',
        b' \n\t{\n  "a":\n    "multi"\n}\n\r\n',
        b'{"a":1}{"a":2}\t{"a":3} {\n "a":4}\n',
        b'{"a":1}\n{"a":"open", "more":[\n{"a":"nested"}\n]}\n',
        b'null\ntrue\n42\n[]\n"text"\n',
        b'{"a":"x"}\n' * 5000 + b'[]\n',
        b'false ' + b' ' * 5000 + b'{} []\n',
    ):
        compare(["-re", ".a"], prefix + middle + suffix.rstrip(), check_stderr=True)
    compare(["-re", ".a.b"], b'{"a":7,"a":{"b":1}}\n{"a":[]}\n{"a":false}\n', check_stderr=True)
    compare(["-re", ".a"], prefix + b'false', check_stderr=True)
    # A valid projected field must not hide invalid syntax elsewhere in the object.
    for bad in (
        b'not JSON\n', b'{"a":2} trailing\n', b'{"a":1,}\n', b'{"a":1,"b":[0,]}\n',
        b'{"a":"wrong","b":tru}\n', b'{"a":1,"b":1e}\n', b'{"a":1,"b":0.3e+}\n',
        b'{"a":1,"b":-.}\n', b'{"a":1,"b":"\\q"}\n',
        b'{"a":1,"b":"\\ud800"}\n', b'{"a":"tab\there"}\n', b'{"a":"nul\0here"}\n',
        b'{"a":"unterminated', b'{"a":1', b'\xef\xbb\xbf{"a":2}\n',
    ):
        compare(["-r", ".a"], prefix + bad + suffix, check_stderr=True)
    compare(["-r", ".a"], prefix * 5000 + b'{"a":', check_stderr=True)

    mixed = prefix + '{"a":"λ"}\n{"a":{"z":[2,3],"a":0}}\n'.encode() + suffix
    for flags in (
        ["-rcS"], ["-rC"], ["-ra"], ["-r", "--tab"], ["-r", "--unbuffered"],
        ["-j"], ["--raw-output0"], ["-rs"], ["-rn"], ["-rR"], ["-r", "--stream"],
    ):
        compare([*flags, ".a"], mixed)
    compare(["--raw-output0", ".a"], prefix + escaped)
    compare(["-r", "--seq", ".a"], b'\x1e{"a":1}\n\x1e{"a":"two"}\n')
    compare([".a", "-", "--raw-output"], mixed)
    (root / "left").write_bytes(prefix)
    (root / "right").write_bytes(suffix)
    (root / "read.jq").write_text(".a")
    compare(["-rf", "read.jq", "left"])
    compare(["-re", ".a", "left", "-", "right"], mixed)
    compare(["-re", ".a", "absent"])
    compare(["-r", ".a", "left", "absent", "right"])

    # Exercise both a pipe and reads from a regular file. Vary alignment,
    # including an escape split across reads and a long final record without LF.
    for n in (4095, 65536, 131065, 300000):
        long_data = b'{"a":"' + b"x" * n + b'\\u0062"}\n' + prefix + b'{"a":"' + b"y" * n + b'"}'
        (root / "long").write_bytes(long_data)
        compare(["-re", ".a", "long"])
        compare(["-re", ".a"], long_data)
    for depth in (10, 64, 80):
        compare(["-r", ".k" * depth], b'{"k":' * depth + b'"deep"' + b'}' * depth + b'\n')
    compare(["-r", ".a"], b'{"a":2,"x":' + b'[' * 100 + b'0' + b']' * 100 + b'}\n')


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ojq = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else build(root / "ojq")
        count = 0

        def run(binary, args, data):
            return subprocess.run(
                [binary, *args], input=data, cwd=root, capture_output=True, timeout=5
            )

        def compare(args, data=b"", *, check_stderr=False):
            nonlocal count
            reference = run("jq", args, data)
            actual = run(ojq, args, data)
            assert (actual.returncode, actual.stdout) == (reference.returncode, reference.stdout), (
                args,
                actual,
                reference,
            )
            if check_stderr:
                normalized = actual.stderr.replace(b"ojq:", b"jq:")
                normalized = normalized.replace(b"Use ojq --help", b"Use jq --help")
                assert normalized == reference.stderr, (
                    args, actual.stderr, reference.stderr
                )
            count += 1

        projections(compare, root)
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
        # File-open errors can coincide with the no-output status of -e.
        # Compare the actual precedence even when the next file is readable.
        for query in ("empty", "select(false)", "select(. > 10)"):
            for flags in ([], ["-e"], ["-ce"]):
                for files in (["missing.json", "a.json"], ["a.json", "missing.json", "b.json"]):
                    compare([*flags, query, *files])
                compare([*flags, query, "missing.json", "-"], b"2\n4\n")
        # Stream mode emits terminal events as well as leaves. Exercise the
        # entire event sequence without materializing a result in Python.
        for depth in (1, 8, 64, 192):
            doc = b'{"key":[' * depth + b'{},[],[{},[]]' + b']}' * depth
            for query in (".", "select(length == 1)", ".[0] | length"):
                compare(["--stream", "-c", query], doc + b"\n[]\n{}")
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
        for flags in (
            ["--debug-trace"], ["--debug-trace=all"], ["--debug-dump-disasm"],
            ["--debug-dump-disasm", "--debug-trace=all"],
        ):
            # Tracing needs the VM even for a directly projectable field.
            compare([*flags, "-r", ".x"], b'{"x":"ok"}\n{"x":2}\n', check_stderr=True)
            compare([*flags, "-c", "map(. + 2)"], b"[1,2]\n[]\n", check_stderr=True)
            compare([*flags, "-n", "range(0; 3)"], check_stderr=True)
            compare([*flags, "1+"], b"0", check_stderr=True)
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
        compare(["--unknown", "."], check_stderr=True)
        compare(["--compact", "."], b"null", check_stderr=True)
        compare(["--indent=3", "."], b"null", check_stderr=True)
        compare(["-nXr", "1"], check_stderr=True)
        compare([".", "-x"], b"true", check_stderr=True)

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
        compare(["-n", "--jsonargs", "$ARGS", "not-json"], check_stderr=True)
        compare(["-n", "--argjson", "v", "{", "$v"], check_stderr=True)
        compare(["-n", "--rawfile", "v", "missing", "$v"], check_stderr=True)
        (root / "invalid input").write_text('{"x":true}\n{"x":}\n')
        for path in ("invalid input", ".", "missing"):
            compare(["-n", "--slurpfile", "v", path, "$v"], check_stderr=True)
        for option in ("arg", "argjson", "rawfile", "slurpfile"):
            compare(["--" + option], check_stderr=True)
            compare([".", "--" + option, "x"], b"1", check_stderr=True)
        compare(["--indent"], check_stderr=True)
        compare(["--indent", "4"], b"[1,2]")
        for indent in ("-1", "-01", "-0", "0", "+4", "4", "7", "8", "-2", "x", "+-1"):
            compare([".", "--indent", indent], b'{"a":[1,2]}', check_stderr=True)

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
        (root / "nul.jq").write_bytes(b".\x00+1")
        for path in ("absent.jq", "nul.jq", "."):
            compare(["-f", path], check_stderr=True)
        for option in ("-L", "-cL", "--library-path"):
            compare([option], b"1", check_stderr=True)
        for option in ("-f", "-cf", "--from-file"):
            compare([option], b"1")
            assert b"--from-file" in run(ojq, [option], b"1").stderr
        for option in ("-h", "--help", "-nh", "-V", "--version", "--build-configuration"):
            result = run(ojq, [option, "--bad"], b"invalid json")
            assert result.returncode == 0 and b"ojq" in result.stdout and not result.stderr, result
            if option in ("-h", "--help", "-nh"):
                assert b"--from-file" in result.stdout and b"--args" in result.stdout, result
        print(f"ojq CLI passed {count} jq comparisons")


if __name__ == "__main__":
    main()
