"""Check the freestanding command against native jq in an isolated directory."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def verify(executable, runner):
    env = dict(os.environ, LC_ALL="C", TZ="UTC", HOME="/nonexistent", NO_COLOR="1")
    comparisons = 0
    with tempfile.TemporaryDirectory(prefix="ojq-input-") as tmp:
        folder = Path(tmp)

        def compare(argv, data=b""):
            nonlocal comparisons
            outputs = []
            for command in (["jq"], [*runner, executable]):
                p = subprocess.run(
                    [*command, *argv], cwd=folder, env=env, input=data,
                    capture_output=True, timeout=20,
                )
                assert p.returncode >= 0, (argv, p.returncode, p.stderr)
                outputs.append((p.returncode, p.stdout, p.stderr))
            reference, oil = outputs
            assert reference[:2] == oil[:2], (
                argv, data[:50], [(code, out[:100], err[:160]) for code, out, err in outputs]
            )
            if reference[0] == 0:
                assert not oil[2], (argv, oil[2])
            comparisons += 1

        # Informational text identifies the program and build being run.
        for flags, marker in [
            (["-h"], b"--raw-output0"), (["--help"], b"--version"),
            (["-cV"], b"ojq (Oil"), (["--version", "--invalid"], b"freestanding"),
            (["-n", "--build-configuration"], b"no linked libraries"),
        ]:
            p = subprocess.run([*runner, executable, *flags], cwd=folder, env=env,
                               input=b"invalid", capture_output=True, timeout=20)
            assert p.returncode == 0 and marker in p.stdout and not p.stderr, (flags, p)

        (folder / "part one").write_bytes(b'{"v":"first"}\n{"v":"middle"}\n')
        (folder / "end").write_bytes(b'{"v":false}\n')
        (folder / "-r").write_bytes(b'{"v":"literal"}\n')
        (folder / "blank").write_bytes(b"")
        compare([".v", "part one", "-re", "end"])
        compare([".v", "--", "-r"])
        compare(["--", ".v", "-r"])
        compare(["-r", ".v", "-", "-", "part one"], b'{"v":"start"}\n')
        compare(["-re", ".v", "part one", "-", "end"], b'{"v":2}\n')
        compare(["-sc", ".", "part one", "-", "end", "-"], b'[1,2]\n')
        compare(["-Rsc", ".", "part one", "-", "end"], b"middle\0")
        compare(["-Re", ".", "blank", "-"], b"single")
        compare(["-e", ".", "missing", "-"], b'1\n2\n')
        compare(["-e", ".", "missing", "part one"])
        compare([".", "part one", "missing", "end"])
        compare([".", "missing", "absent"])
        compare(["-n", ".", "missing"], b"invalid")
        compare(["-nse", "."], b"[1]\nnull\n")
        compare(["--null-input", "--exit-status", "."], b"true\n")
        compare(["-R"], b"one\r\n\nlast")
        compare(["--raw-input", "--raw-output0", "."], "水\n\nΩ".encode())
        compare(["-Rc", "."], b"one\0two\n\r\n")
        # A regular file gives us full 64 KiB scanner pages. Split a long
        # integer at each word alignment, then end the final short page
        # over stale digits from the first read. Neither reader may copy
        # bytes outside the current page.
        for offset in range(1, 9):
            prefix = b'["' + b"7" * (65536 - offset - 4) + b'",'
            (folder / "spans").write_bytes(prefix + b'123456789012345,"\\t\\\"' + "油".encode() + b'"]\n42')
            compare(["-c", ".", "spans"])
            compare(["--stream", "-c", ".", "spans"])
        # Raw input must preserve both bytes that end a JSON string run.
        compare(["-Rr", "."], b'a' * 65535 + b'\\' + b'"' * 65536 + b'\r\n')
        compare(["-Rje", "."], b"\n")
        compare(["-Re", "."], b"")
        compare(["--slurp", "-c", "."], b'[1,2]\nnull\n{"k":true}\n')
        compare(["-sc", ".", "blank", "part one", "end"])
        compare(["-sc", "."], b"")
        compare(["-se", ".[-1]"], b"32 0 false")
        compare(["-Rsc", "."], b"A\nB\r\n\0\n")
        compare(["-Rs", ".", "-", "blank", "end"], b"a\nb\n")
        compare(["-Rse", "."], b"")
        compare(["--binary", "-Mc", "."], b'{"n":true}')
        (folder / "filter with spaces.jq").write_text(" .v\n")
        (folder / "nul.jq").write_bytes(b".v\0.missing")
        (folder / "-script").write_text(".v")
        compare(["-rf", "filter with spaces.jq", "part one"])
        compare(["--from-file", "filter with spaces.jq", "-"], b'{"v":42}\n')
        compare(["filter with spaces.jq", "-f", "part one", "-c"])
        compare(["-fc", "--", "-script", "end"])
        compare(["-f", "missing.jq"], b"1")
        compare(["-f", "nul.jq"], b'{"v":42}\n')
        compare(["-f", "blank"], b"false")
        nested = '{"z":{"ß":"💧","a":1},"b":[{"é":"A","h":false}],"a":null}'.encode()
        compare(["-cSa", "."], nested)
        compare(["--sort-keys", "--ascii-output", "."], nested)
        compare(["-ca", ".z"], nested)
        compare(["--unbuffered", "-r", ".v", "part one"])
        for width in ("-1", "0", "+3", "7", "-00", "-01", "008", "-2", "2x", ""):
            compare(["--indent", width, "."], nested)
        compare(["-c", "--tab", "."], nested)
        compare(["--tab", "--indent", "4", "."], nested)
        compare(["--indent", "0", "-c", "."], nested)
        compare(["-c", ".", "--indent", "1"], nested)
        compare([".", "--indent"], nested)
        compare(["--arg", "x", "-r", ".v", "part one"])
        compare([".v", "part one", "--arg", "name", "--", "-r"])
        compare(["--arg", "x", "", "-nc", "."])
        compare(["-n", ".", "--arg", "x"])
        compare(["--argjson", "x", ' {"a":[false,0]} ', "-rc", ".v", "part one"])
        compare(["-n", "--argjson", "x", "1 2", "."])
        compare(["-n", ".", "--argjson", "x", ""])
        compare(["--argjson", "x", "{}", "--argjson", "x", "[", "."], b"42\n")
        compare(["--argjson", "x", "[1,]", "-nc", "."])
        compare(["--args", ".v", "part one", "--", "-n"], b'{"v":17}\n')
        compare([".v", "end", "--args", "part one", "-r"], b'{"v":18}\n')
        compare(["-n", "--args", ".", "no such file", "--jsonargs", "[3]", "--args", "x"])
        compare(["--jsonargs", ".", "-2", "--", "true"], b"7")
        compare(["-n", "--jsonargs", ".", "true", "not json"])
        (folder / "data.bin").write_bytes(b"A\x00B\n" * 17000)
        compare(["--rawfile", "data", "data.bin", "."], b"17\n")
        compare(["--rawfile", "empty", "blank", ".v", "part one"])
        compare(["--rawfile", "x", "missing", "-n", "."])
        compare(["--arg", "x", "bound", "--rawfile", "x", "missing", "-n", "."])
        (folder / "invalid.json").write_bytes(b'{"k":123}\n[1,]')
        compare(["--slurpfile", "rows", "part one", "-r", ".v"], b'{"v":"stdin"}\n')
        compare(["-sc", "--slurpfile", "rows", "blank", ".", "end", "-"], b"17\n")
        compare(["--slurpfile", "x", "invalid.json", "-n", "."])
        compare(["--slurpfile", "x", "missing", "-nc", "."])
        compare(["--argjson", "x", "null", "--slurpfile", "x", "missing", "-n", "."])
        (folder / "left").write_bytes(b"begin\nlast")
        (folder / "right").write_bytes(b"word\nend")
        compare(["-Rc", ".", "left", "blank", "right"])
        compare(["-Rr", ".", "left", "-", "right"], b"-middle-")
        compare(["-R", ".", "left", "-"], b"\n\n")
        compare(["-R", ".", "left", "blank"])
        compare(["-Rc", ".", "left", "-", "right"], b"x" * 70000)
        compare(["-Rr", "."], b"x" * 65535 + b"\n" + b"a" * 131072 + b"\n")
        compare(["-Rsc", "."], b"a" * 65536 + b"\0\r\tb\n" + b"x" * 65537)
        compare(["-R", "."], b'\\\x7f"\x1f' * 4000)
        compare(["-Rc", "."], b"\xc0\xaf!\xf5\xaa\xaa\xaa\n\xed\xa0\x80\xe0\x80.\n\xe2\x82")
        compare(["-Ras", "."], b"\x80\x81\xf4\x90\x80\x80\n\xf0\x80\x80\x80\xc2\n")
        compare(["-Rr", "."], b"ok\xff\xe2\x82A\xfd\x80\xc2\n")
        compare(["-Rac", "."], "Å\u07ff\u0800\ud7ff\ue000\U0010ffff💧".encode())
        (folder / "raw.bin").write_bytes(b"\x80\x00\xed\xa0\x80\xf4\x90\x80\x80\n")
        compare(["--rawfile", "x", "raw.bin", "-R", ".", "-", "right"], b"continued-")
        compare(["--rawfile", "x", "data.bin", "--slurpfile", "y", "end", "-r", ".v", "part one", "-"],
                b'{"v":"final"}\n')
        # Exercise bindings through the evaluator, including their lifetime
        # across repeated input documents and lookups after the parser resets.
        compare(["-nc", "$ARGS"])
        compare(["--arg", "value", "two words", "-r", "$value", "part one"])
        compare(["-nc", "--arg", "x", "first", "--arg", "x", "last", "$x"])
        compare(["-nc", "--arg", "x", "", "--arg", "y", "β", "$ARGS"])
        compare(["-nc", "--arg", "ARGS", "alpha", "$ARGS"])
        compare(["-n", "--arg", "x", "--", "$x"])
        compare(["-nc", "$x", "--arg", "x", "-c"])
        compare(["-nc", "--argjson", "x", ' {"name":["ø",true]} ', "$x"])
        compare(["-nc", "--argjson", "x", "0", "--argjson", "y", "[1,2]", "$ARGS"])
        compare(["-nc", "--argjson", "x", "null", "--argjson", "x", "[", "$x"])
        compare(["-nc", "--argjson", "x", "12.30", "--arg", "x", "later", "$x"])
        compare(["-nc", "--args", "$ARGS", "two words", "", "false", "-2", "--", "-n"])
        compare(["-nc", "$ARGS", "--args", "1", "--jsonargs", "null", "[2]", "--args", "false"])
        compare(["-nc", "--arg", "x", "-", "--jsonargs", "$ARGS", "-1", "true", '{"y":23}'])
        compare(["-nc", "--args", "$ARGS", "a", "--argjson", "flag", "false", "b"])
        compare(["-nc", "--rawfile", "x", "data.bin", "$x"])
        compare(["-nc", "--rawfile", "x", "raw.bin", "$x"])
        compare(["-nc", "--rawfile", "x", "blank", "--rawfile", "x", "missing", "$ARGS"])
        compare(["-nc", "--slurpfile", "x", "part one", "--slurpfile", "y", "end", "$ARGS"])
        compare(["-nc", "--slurpfile", "x", "blank", "$x"])
        (folder / "many").write_bytes(b'{"value":"long row"}\n' * 7000)
        compare(["-nc", "--slurpfile", "x", "many", "$x"])
        compare(["-c", "--slurpfile", "rows", "part one", "$rows[1].v", "end", "-"], b"1\n2\n")
        compare(["-c", "--argjson", "x", '{"k":1}', "[$x.k,.v]", "part one"])
        compare(["-L", "missing dir", "-r", ".v", "part one"])
        compare(["-crLfoo", ".v", "part one"])
        compare(["--library-path", "-n", "."], b"true")
        compare(["--library-path", "root", "-L.", ".", "end"])
        compare(["-L"])
        compare([".", "--library-path"], b"1")
        (folder / "primary").mkdir()
        (folder / "alternate").mkdir()
        (folder / "primary/rows.json").write_text('1\n2\n{"v":3}\n')
        (folder / "alternate/rows.json").write_text("42")
        (folder / "local.json").write_text('"here"')
        (folder / "primary/local.json").write_text('"there"')
        (folder / "primary/empty.json").touch()
        (folder / "primary/pkg").mkdir()
        (folder / "primary/pkg/pkg.json").write_text('{"x":1}')
        (folder / "primary/source.jq").write_text('# data\nimport "rows" as $r;\n[$r[2].v,.v]')
        compare(["-nc", 'import "primary/rows" as $r; $r'])
        compare(["-ncLprimary", "-Lalternate", 'import "rows" as $r; $r[2].v'])
        compare(["-nc", "-L", "alternate", "-Lprimary", 'import "rows" as $r; $r'])
        compare(["-nc", "--library-path", "primary", 'import "pkg" as $data; $data'])
        compare(["-ncLprimary", 'import "local" as $x; $x'])
        compare(["-ncLprimary", 'import "empty" as $_rows; $_rows'])
        compare(["-crLprimary", "-f", "primary/source.jq", "part one", "-"], b'{"v":7}\n')
        compare(["-nc", 'import "local" as $x; input'], b'"kept"\n')
        compare(["-nc", "--arg", "x", "cli", 'import "local" as $x; [$x,$ARGS.named.x]'])
        compare(["-nc", 'import "local" as $x; import "alternate/rows" as $x; $x'])
        compare(["-nc", 'import "local" as $x; import "alternate/rows" as $y; [$x,$y]'])
        compare(["-nc", 'import "invalid" as $x; .'])
        compare(["-nc", 'import "missing" as $x; $x'])
        compare(["-nc", 'import "primary/../local" as $x; $x'])
        compare(["-nc", 'import "local" as $x;'])
        (folder / "primary/math.jq").write_text('def double: . * 2; # final comment')
        (folder / "primary/pkg/pkg.jq").write_text('def twice(f): f | f;')
        (folder / "empty.jq").touch()
        (folder / "plain.jq").write_text('. + 2\n')
        compare(["-cLprimary", 'include "math"; double'], b"1\n-3\n")
        compare(["-ncLprimary", 'include "pkg"; 5 | twice(. + 1)'])
        compare(["-cLprimary", 'include "math"; include "pkg"; twice(double)'], b"2")
        compare(["-ncLprimary", 'import "rows" as $r; include "math"; $r[1] | double'])
        compare(["-nc", 'include "empty"; .'])
        compare(["-nc", 'include "missing"; .'])
        compare(["-nc", 'include "plain"; .'])
        (folder / "primary/functions.jq").write_text(
            '# def fake: .;\ndef double: . * 2;\n'
            'def quad: double | double;\ndef apply(f): f | double;\n'
            'def describe($double): {double: .double, label: "double", arg: $double};\n'
        )
        (folder / "alternate/functions.jq").write_text('def double: . + 2;')
        (folder / "partial.jq").write_text('def inc: . + 1; . |')
        compare(["-ncLprimary", 'import "functions" as f; 5 | f::quad'])
        compare(["-cLprimary", 'import "functions" as f; f::apply(. + 1)'], b'2\n8')
        compare(["-ncLprimary", 'import "functions" as f; {"double":5} | f::describe(7)'])
        compare(["-nc", 'import "primary/functions" as a; import "alternate/functions" as b; '
                 '5 | [a::double,b::double]'])
        compare(["-ncLprimary", 'import "rows" as $r; import "functions" as f; $r::r[1] | f::double'])
        compare(["-nc", 'include "partial"; .'])
        compare(["-nc", 'import "missing" as x; x::foo'])
        (folder / "primary/tagged.jq").write_text(
            'module {name:"tagged", "options":[true,1], desc:{"lang":"jq"}};\n'
            'def square: . * .;\n'
        )
        compare(["-ncLprimary", 'import "tagged" as t; 5 | t::square'])
        compare(["-cLprimary", 'include "tagged"; square'], b'3\n4\n')
        (folder / "primary/deps.jq").write_text(
            'module {name:"dependencies"};\n'
            'include "math"; import "rows" as $data; import "absent" as opt {search:"other"};\n'
            'def one: 1; def apply(f): f; def combine(a;b): a+b;'
        )
        (folder / "primary/overrides.jq").write_text(
            'module {defs:"override",deps:42}; def _private: 0; def f: 1; def f: 2; def f($x): $x;'
        )
        (folder / "names").write_bytes(b'"math"\n"functions"\n')
        compare(["-ncLprimary", '"deps" | modulemeta'])
        compare(["-ncLprimary", '"overrides" | modulemeta'])
        compare(["-cLprimary", "modulemeta"], b'"tagged"\n"math"\n"functions"\n')
        compare(["-cLprimary", "[modulemeta,input_line_number]"], b'"math"\n"pkg"\n"tagged"\n')
        compare(["-cLprimary", "modulemeta", "names", "-"], b'"deps"\n')
        compare(["-ncLprimary", '"pkg" | modulemeta.defs'])
        compare(["-ncLprimary", '"missing" | modulemeta'])
        compare(["-ncL.", '"empty" | modulemeta'])
        compare(["-ncLprimary", 'null | modulemeta'])
        (folder / "scripts/lib").mkdir(parents=True)
        (folder / "local.jq").write_text("def converted: . + 10;")
        (folder / "scripts/local.jq").write_text("def converted: . + 5;")
        (folder / "scripts/lib/local.jq").write_text("def converted: . + 6;")
        (folder / "scripts/lib/items.json").write_text("41\n42\n")
        script = folder / "scripts/filter.jq"
        for search in ('"./"', '"lib"', '"."', '["absent","lib"]', '"absent"', '[]'):
            script.write_text('include "local" {search:' + search + '}; .v | converted')
            compare(["-cf", "scripts/filter.jq"], b'{"v":3}\n{"v":5}')
        script.write_text('import "items" as $items {search:"lib"}; $items[1]')
        compare(["-ncf", "scripts/filter.jq"])
        compare(["-nc", 'import "local" as calc {search:"scripts"}; 3 | calc::converted'])
        compare(["--bad-option", "."], b"0")
        compare(["-rsz", "."], b"true")

    print(f"{executable.name}: {comparisons} argument and input comparisons passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() / f"ojq-{sys.argv[2]}", sys.argv[3:])
