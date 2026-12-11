"""Compare the libjq adapter with jq, independent of the Oil flag parser."""

import os
import shlex
import subprocess
import tempfile
from pathlib import Path


def main():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        binary = path / "query"
        subprocess.run(
            [
                "clang",
                "-std=gnu11",
                *shlex.split(os.getenv("CFLAGS", "-O3")),
                Path(__file__).with_suffix(".c"),
                "-ljq",
                "-o",
                binary,
            ],
            check=True,
        )
        count = 0

        def compare(query, data="", flags=(), files=(), *, check_stderr=False, env=None):
            nonlocal count
            options = []
            native = []
            positional = []
            from_file = False
            for flag in flags:
                name, *args = flag if isinstance(flag, tuple) else (flag,)
                options.extend((name, *[""] * (2 - len(args)), *args))
                if name in ("args", "jsonargs"):
                    if not positional:
                        native.append("--" + name)
                    positional.extend(args)
                else:
                    if name == "from-file":
                        from_file = True
                    native.extend(("--" + name, *args))

            def run(command):
                proc = subprocess.run(
                    [*command, *files],
                    input=data.encode(),
                    capture_output=True,
                    cwd=path,
                    env={**os.environ, **(env or {})},
                    check=False,
                    timeout=5,
                )
                if b"Sanitizer" in proc.stderr or b"runtime error:" in proc.stderr:
                    raise RuntimeError(proc.stderr.decode())
                return (
                    proc.returncode,
                    proc.stdout,
                    proc.stderr.replace(b"ojq:", b"jq:") if check_stderr else None,
                )

            ref = run(["jq", *native, *([] if from_file else [query]), *positional])
            got = run([binary, *options, "--", query])
            assert got == ref, (query, flags, files, got, ref)
            count += 1

        (path / "a.json").write_text("1\n2\n")
        (path / "b.json").write_text("3\n")
        compare(".a // 0", '{"a":3}\n{}')
        compare("map(. * 3)", "[1,2,3]")
        compare("reduce inputs as $v (. + $v)", files=("a.json", "b.json"))
        compare("[input_filename,input_line_number,.]", files=("a.json", "-", "b.json"), data="9")
        compare(".", files=("missing",))
        compare(".", files=("missing", "a.json"))
        compare(".", "true", ["monochrome-output", "color-output"])
        compare("halt_error(-4)", "null")
        compare(".", "false\nnull\n", ["exit-status"])
        compare("empty", "null", ["exit-status"])
        compare("select(. > 0)", "1 -1", ["exit-status"])
        compare("1+", "null")
        compare(".", "{bad json}")
        compare(".[]", "false")
        compare("add", flags=["slurp"], files=("a.json", "b.json"))
        compare("[inputs]", "1 2 3", ["null-input", "compact-output"])
        compare("length", "a\nb\nc", ["raw-input", "slurp"])
        compare(".", "x\ny" * 10000, ["raw-input", "join-output"])
        compare(".", '\x1e1\n\x1e"a"\n', ["seq", "raw-output"])
        compare(".", '[1,2,{"a":true}]', ["stream", "compact-output"])
        compare(".", "[false,nope]", ["stream-errors"])
        compare(".", '"a\\u0000b"', ["raw-output0"], check_stderr=True)
        compare('"a\\u0000b"', flags=["raw-output0", "null-input"], check_stderr=True)
        compare(".[]", '[1,"\\u0000",3]\n[4]', ["raw-output0"], check_stderr=True)
        compare(".x", '{"x":"fine"}\n{"x":"\\u0000"}\n{"x":"ok"}\n',
                ["raw-output0"], check_stderr=True)
        compare(".x", flags=["raw-output"], files=(".",), check_stderr=True)
        for data in ("", "no record separator\n", '\x1ebad\n\x1e{"ok":true}\n'):
            compare(".", data, ["seq"], check_stderr=True)
        for colors in ("1", "1:2:3:4:5:6:7:8", "25:bad"):
            for mode in ("color-output", "monochrome-output"):
                compare("debug", '{"k":[null,false,true,1,"text"]}', [mode],
                        check_stderr=True, env={"JQ_COLORS": colors})
        # The native driver is also used for sanitizer runs. Exercise the
        # projection scanner and its transitions to and from libjq here.
        raw = ["raw-output", "exit-status"]
        rows = '{"k":{"v":"α\\tβ"},"other":[1.2e3,null]}\n{"k":{"v":false}}\n'
        compare(".k.v", rows, raw)
        for mode in ([], ["compact-output"], ["tab", "sort-keys"], ["raw-output"]):
            compare(" .k.v\n", rows + '{"k":{"v":"\x7f"}}\n{"k":{"v":"\\u0000"}}\n'
                    + '{"k":{"v":["a",1]}}\n' + rows, mode, check_stderr=True)
        # A decoded key can select a later duplicate, replace an entire
        # parent, or contain NULs. Invalid escapes must still reach libjq.
        for row in (
            r'{"k":{"v":2},"\u006b":{"\u0076":"last\n"}}',
            r'{"\u006b":{"v":"first\n"},"k":{"v":-3.2500}}',
            r'{"k":{"v":"first\n"},"\u006b":{"\u0078":"other"}}',
            r'{"k":{"v":1.5e+08},"k\u0000":{"v":"not selected"}}',
            r'{"k":{"v":1.23456789012345678},"other":{"\u0076":1}}',
            r'{"k":{"v":42},"other":{"\q":1}}',
            r'{"k":{"v":42},"\ud800":0}',
        ):
            compare(".k.v", rows + row + "\n" + rows, raw, check_stderr=True)
        compare(r'.["a\u0000b"]', '{"a":1,"a\\u0000b":2}\n', raw)
        compare(r'.["\ud83d\udef6"]', '{"\\ud83d\\udef6":"boat"}\n', raw)
        numbers = ("-0", "0.00", "1e8", "1E-210", "-3.50e+2", "9007199254740993",
                   "12345678901234567890.01", "0.00000000000000000001", "1.5e500")
        compare(".k.v", "".join('{"k":{"v":' + n + '}}\n' for n in numbers), raw)
        # Array traversal must still validate siblings and handle absent
        # indices. Type errors and optional steps belong to the compiled VM.
        arrays = (
            '[]\n[1,{"v":"last"}]\n[null,{"v":null,"v":-2.5}]\n'
            '[[1,2],[3,4]]\n[true,false]\n{}\n'
            '{"k":[3,{"v":"first"}],"k":[0]}\n{"k":null}\n'
            '{"k":[3,{"v":"ok"}]}\n'
        )
        for query in (".[1].v", ".[01]?.v?", ".[0][1]", ".k[1].v", '.["k"]?[1]?.v?',
                      ".[2147483647]", ".[2147483648]", ".[-1]", ".[0:1]", ".[]?"):
            for mode in (raw, ["compact-output"]):
                compare(query, arrays, mode, check_stderr=True)
        for ending in ('[1,2,]\n', '[1,{"v":4,"x":bad}]\n', '[1,{"v":"x"}'):
            compare(".[1].v", arrays + ending, raw, check_stderr=True)
        compare('.["k"].v', rows + '{"k":null}\n{"k":42}\n' + rows, raw, check_stderr=True)
        compare(".k.v", rows + '{"k":{"v":"\\u2603","v":"\\n"}}\n{"k":', raw, check_stderr=True)
        compare(".k", '{"k":"' + "x" * 200000 + '"}\n' + rows, raw)
        # Exercise exact fits, drains and bypasses of the projection
        # output buffer with both VM fallback and a final partial line.
        batch = "".join('{"x":"' + "a" * n + '"}\n'
                        for n in (0, 16382, 2, 16383, 16384, 16385, 32000))
        mixed = ('{"x":1}\n' * 15000 + batch + '{"x":{"nested":2}}\n'
                 + batch + '{"x":"last"}')
        (path / "batch").write_text(mixed)
        for mode in (raw, ["compact-output"], ["join-output"], ["raw-output0"]):
            compare(".x", flags=mode, files=("batch",), check_stderr=True)
        compare(".x", batch + '{"x":2}\n{"x":3,}\n', raw, check_stderr=True)
        (path / "rows").write_text(rows + "[]\n")
        compare(".k.v", flags=raw, files=("rows",), check_stderr=True)
        for option in [
            "raw-output",
            "raw-output0",
            "join-output",
            "sort-keys",
            "ascii-output",
            "color-output",
            "monochrome-output",
            "unbuffered",
            "tab",
            "compact-output",
            ("indent", "0"),
            ("indent", "-1"),
            ("indent", "4"),
            ("indent", "8"),
        ]:
            compare(".", '"λ" {"b":[123],"a":5}', [option])
        compare("$ARGS", "null")
        compare("[$s,$x,$ARGS]", "null", [("arg", "s", "hello"), ("argjson", "x", '{"z":[1]}')])
        compare("$a", "null", [("arg", "a", "first"), ("arg", "a", "second")])
        compare("$ARGS", "null", [("args", "test"), ("args", "two")])
        compare("$ARGS", "null", [("jsonargs", "123"), ("jsonargs", "[1,2]")])
        compare("$d", "null", [("rawfile", "d", "a.json")])
        compare("$d", "null", [("slurpfile", "d", "a.json")])
        compare("$d", "null", [("rawfile", "d", "missing")])
        compare("$d", "null", [("argjson", "d", "bad")])
        (path / "filter.jq").write_text(". * 10")
        compare("", "5", [("from-file", "filter.jq")])
        compare("", "5", [("from-file", "absent.jq")])
        (path / "math.jq").write_text("def twice: . * 2;")
        compare('include "math"; twice', "4", [("library-path", ".")])
        for query in (
            "halt",
            "halt_error(25)",
            "halt_error(0)",
            "halt_error(-4)",
            "halt_error(260)",
            "stderr",
            "debug",
            'error("oops")',
            'error({"key":.})',
        ):
            compare(query, '"test"\n3\n', ["exit-status"], check_stderr=True)
        compare("debug", '"λ"', ["ascii-output"], check_stderr=True)
        compare("halt_error(42)", "3", check_stderr=True)
        compare('error("failure")', flags=["null-input"], check_stderr=True)
        compare(".[]", "false [1] 0", check_stderr=True)
        print(f"libjq adapter passed {count} jq comparisons")


if __name__ == "__main__":
    main()
