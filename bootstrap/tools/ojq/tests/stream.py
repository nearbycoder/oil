"""Compare jq streaming modes, path events and JSON sequences on both targets."""
import json
import os
import select
import subprocess
import sys
import tempfile
from pathlib import Path


def verify(executable, runner):
    env = dict(os.environ, LC_ALL="C", TZ="UTC", HOME="/nonexistent", NO_COLOR="1")
    count = 0
    with tempfile.TemporaryDirectory(prefix="ojq-stream-") as tmp:
        folder = Path(tmp)

        def compare(args, data):
            nonlocal count
            def run(command):
                p = subprocess.run([*command, *args], input=data, capture_output=True,
                                   cwd=folder, env=env, timeout=30)
                assert p.returncode >= 0, (args, p.returncode, p.stderr)
                return p.returncode, p.stdout, p.stderr

            native = run(["jq"])
            oil = run([*runner, executable])
            assert native[:2] == oil[:2], (args, data[:160], native[0], native[1][:400],
                                           oil[0], oil[1][:400], oil[2][:200])
            assert bool(native[2]) == bool(oil[2]), (args, native[2], oil[2])
            count += 1

        roots = [
            b"null false true 3 -0.25e2",
            b'"" "letter" "\\u0000\\t" "\\ud83d\\udca7"',
            b'{} [] [[]] {"":[],"x":{}}',
            b'{"a":[1,[2],{}],"b":{"x":3},"c":[]}',
            b'[[1,2],{"three":[{"four":[]}]},[]]',
            b'{"a":false,"a":1,"b":2,"a":3}',
            b'{"\\u0000":0,"":"text","\\u03a9":[1,2]}',
            b"[" * 190 + b"42" + b"]" * 190,
        ]
        for data in roots:
            compare(["-c", "tostream"], data)

        for data in [*roots, b"", b"[1,2]\n[3,4]\n", b'{"a":[{}],"a":4}']:
            compare(["--stream", "-ce", "."], data)
        malformed = [
            b'[1,', b'[1', b'{"a":1', b'["x"', b'[1,]', b'[1 2]', b'[1,,2]', b'[,1]',
            b'[}', b'{]', b'{"a":}', b'{"a":,}', b'{"a"}', b'{"a":1,}', b'{a:1}',
            b'{"x" 1}', b'{true:1}', b'{"x":[1,}', b'{', b'[', b'"foo', br'{"a":"bad\g"}',
            b'{"a":"bad\n"}', b'{"a":tru}', b'[not json]', b'bad\n{"a":1}', b'nope',
            b']', b'}', b':', b',', b'1,2,3', b'{"a":1}\n{bad\n{"b":2}\n',
            b'not json\n{"k":2}', br'"abc\uZZ00"', b'{"a": 1e}', b'null x',
            b'[true false]', b'[true,\nfalse,]', b'{"a":1\n "b":2}', b'[1 2,3]',
            b'[1,,2] 3\n[4]', b'[{},]', b'[[1],]', b'[{"a":null},]', b'[1] [2] [',
            b'[oops]\n[2]', b'{"x":1,[]}', b'{"x" [1]}', b'{"x":1,"y":false,}',
        ]
        for data in malformed:
            compare(["--stream", "-ce", "."], data)
            compare(["--stream-errors", "-ce", "."], data)
        for data in [
            b'', b'1\n', b'garbage\n{"ok":true}\n', b'\x1e1', b'\x1e1\n',
            b'\x1e1\x1e2\n', b'\x1etrue\x1efalse\x1enull', b'\x1e{}\x1e[42]\n',
            b'\x1enope\n\x1e{}\n', b'\x1e[1,]\n\x1e[2,3]\n',
            b'\x1e{"bad":\x1e{"good":1}', b'\x1e\x1e\x1e', b'\x1e[1,',
            b'\x1e[1,\x1e[2]\n', b'\x1e7 8 9\n', b'\x1e"foo" \x1e"bar"',
            b'\x1efalse', b'\x1e{} 1\n\x1e3\n', b'\x1e{"k":0,"k":1}\n',
        ]:
            for mode in ([], ["--stream"], ["--stream-errors"]):
                compare(["--seq", *mode, "-ce", "."], data)

        for n in (0, 1, 2, 5):
            expression = f"{n} | truncate_stream(inputs)"
            for data in roots[:7]:
                compare(["-nc", "--stream", expression], data)
            for data in [
                b'[[],1]\n[[1,2],null]\n[[1,2]]\n[[1]]',
                b'[["x",0,1],{},false]\n[["x",0,1]]\n[]',
                b'["\\ud83d\\udca7error",["k",2]]',
                b'null\n[null,3]\n[[]]\n',
            ]:
                compare(["-nc", expression], data)

        for data in roots:
            compare(["-c", "fromstream(tostream)"], data)
            compare(["-nc", "--stream", "fromstream(inputs)"], data)
            compare(["-nc", "--stream", "fromstream(1 | truncate_stream(inputs))"], data)
        for data in [
            b'[[0],1]',
            b'[[1]]',
            b'[["a",0],1]\n[["a",1],2]\n[["a",1]]\n[["a"]]',
            b'[[3],"x"]\n[[3]]',
            b'[[3],1] [[1],2] [[-1],3] [[1]]',
            b'[[1.5],true]\n[[1.5]]',
            b'[["a"],[{"x":1}]]\n[["a",0,"x"],true]\n[["a"]]',
            b'[["a"],1] [["a"],2] [["a"]]\n[[],null] [[0],3] [[0]]',
            b'[[0],1]\n[[],false] [[1]]',
            b'[[0],null] [[0,"x"],99] [[0]]',
            b'[[0],false] [[0]] [[],0] [[],{}]',
        ]:
            compare(["-nc", "fromstream(inputs)"], data)
        for data in [
            b'[[0],1]\n[[0,"x"],true]',
            b'[[true],1]',
            b'[[-1],1]',
            b'["invalid",[]]',
        ]:
            compare(["-nc", "try fromstream(inputs) catch type"], data)

        for data in [
            b'\xef\xbb\xbf{"nested":[1,2]}', b'\xef\xbb\xbf[1,]', b'\xef\xbb\xbf',
            b'\xef', b'\xef\xbb', b'\xef\xbbx', b'\xef\xa1\x96[1]',
            b' \xef\xbb\xbf3', b'\xef\xbb\xbf12\n\xef\xbb\xbf3',
            b'{"x":1:2}', b'{"a":"k":2}',
        ]:
            compare(["--stream-errors", "-ce", "."], data)

        for data in [
            b'[NaN,nan,-NAN,+NaN,nan000,sNaN,Snan,sNaN0]',
            b'{"n":+Infinity,"m":-inf,"z":INFINITY,"x":-infinity}',
            b'[-0,-.0,1.,.5,+2,01,1.e1,1.0000e+1,0e3,0e0]',
            b'1e400 1E-4000 -1.23e+25 123456789012345678901234567890',
            b'[nan123]', b'[NaN1]', b'Infinity0', b'{"v":-InfX}',
        ]:
            compare(["--stream-errors", "-c", "."], data)
            compare(["--seq", "-c", "."], b"\x1e" + data + b"\n")

        reads = "(try input catch .),(try input catch .),(try input catch .)"
        for data in [
            *malformed, b'bad\nfalse\ntrue\n', b'[1,] 2\n3\n', b'1 2', b'',
            b']\n]\n]', b'\xef\xbb\xbf42', b'\xef\xba\xbf4', b'\xef\xbb',
            b'{"x":\n]', b'{"k":1:2}', b'{"k":"a":2}', b'{{}}', b'{[1]:2}',
        ]:
            compare(["-nc", reads], data)

        texts = [
            "", "   ", "1 2", "null", " [1] ", "\ufeff[42]", "false\n",
            '"hi"', "[{},{}]", '{"x":1}{"a":2}', '{"nested":[1,{"a":3,"a":4}]}',
            "[1,]", "word", "-12.3e4", r'"\uD83D\uDCA7"', r'"\n"', "true",
            "0", "[1,,2]", "{foo:true}", "[", "true false", "bad\n[3]",
            "[\"unterminated]", "[[]] \r\n", ' {\n"nested":{}\n}', "NaN", "-inf",
        ]
        compare(["-c", "fromjson?"], b"\n".join(json.dumps(t).encode() for t in texts))
        # A filter decoding individual leaves must never consume source bytes
        # from the next event or disturb the active key and array-index stack.
        nested = (json.dumps({"entry": texts, "rest": [texts]}) + "\n"
                  + json.dumps({"next": texts})).encode()
        for mode in (["--stream"], ["--stream-errors"], ["--seq", "--stream"]):
            source = b"\x1e" + nested if "--seq" in mode else nested
            compare(["-c", *mode, ".[1] | strings | fromjson?"], source)

        for raw in [
            b"\x80", b"\xc0\xaf", b"\xe0\x80\x80", b"\xe2x", b"\xed\xa0\x80",
            b"\xf0\x9f", b"\xf4\x90\x80\x80", b"\xffx", b"ok\xe2\x82\xac",
            b"\xe2\x82x", b"\xf0\x9f\x92\xa7", b"\x80\\n\xff", b"\xc0\\u00e9",
        ]:
            data = b'{"' + raw + b'":["prefix' + raw + b'",42]}'
            compare(["--stream", "-c", "."], data)
            compare(["--seq", "-ac", "."], b"\x1e" + data + b"\n")

        def live(command, mode, start, finish):
            with subprocess.Popen([*command, *mode, "--unbuffered", "-c", "."],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, cwd=folder, env=env, bufsize=0) as p:
                try:
                    p.stdin.write(start)
                    p.stdin.flush()
                    assert select.select([p.stdout], [], [], 10)[0], (mode, "waited for EOF")
                    first = p.stdout.readline()
                    assert first, (mode, "missing first event")
                    rest, err = p.communicate(finish, timeout=10)
                    return p.returncode, first, rest, err
                finally:
                    if p.poll() is None:
                        p.kill()

        for mode, start, finish in [
            (["--stream"], b'[{"a":1,\n', b'"b":2}]\n'),
            (["--stream-errors"], b'[,1]\n', b'[1,2]\n'),
            (["--seq"], b'\x1e[1]\n', b'\x1e[2]\n'),
        ]:
            expected = live(["jq"], mode, start, finish)
            assert live([*runner, executable], mode, start, finish) == expected
            count += 1

        for left, middle, right in [
            (b'[1,', b'', b'2]'), (b'[1,\n', b'{"x":', b'3}]'),
            (b'{"a":', b'{"b":', b'2}}'), (b'123', b'45', b'6\n'),
            (b'["x', b'y', b'z"]'), (b'"\\ud83', b'd\\udc', b'a7"'),
            (b'\xef', b'\xbb', b'\xbf[1]'), (b'"\xf0\x9f', b'\x92', b'\xa7"'),
            (b'1\n', b'2\n', b'\xef\xbb\xbf3'), (b'[1,]', b'[]', b'3'),
            (b'\x1e[1]', b'[2]', b'\x1e{"x":',),
            (b'\x1e1', b'2\n', b'\x1e[1,\x1e3\n'),
        ]:
            (folder / "first.json").write_bytes(left)
            (folder / "last.json").write_bytes(right)
            for mode in (["--stream"], ["--stream-errors"], ["--seq"],
                         ["--seq", "--stream-errors"]):
                compare([*mode, "-c", ".", "first.json", "-", "last.json"], middle)

        # Force every kind of partial lexeme across a packed input page.
        for token in [b"123456789", b"00001.2500e+3", b"false", br'"\ud83d\udca7"',
                      b'"\xf0\x9f\x92\xa7"', b'"quoted\\"end"', b"[null,{}]"]:
            data = b"[" + b" " * 65533 + token + b",42]"
            compare(["--stream", "-c", "."], data)
        compare(["--stream", "-c", "."], json.dumps(list(range(128))).encode())

        # The full document is larger than the cell arena. Recycling must
        # retain outer keys while discarding earlier leaf values and outputs.
        chunk = b'"' + b"a" * 32768 + b'"'
        document = b'{"outer":{"deep":[' + b",".join([chunk] * 130) + b']}}'
        compare(["--stream", "-c", ".[0]"], document)

        # Metadata reflects newline-terminated input read from the current
        # source. Recoverable parse errors advance physical lines separately.
        for data in [
            b'1', b'1\n', b'1 2', b'1 2\n', b'1 2\n\n3\n', b'1\n2\n3',
            b'[]\n[3]', b'\n\n[1,\n2\n]', b'{"k":1}\n{"k":2}',
        ]:
            compare(["--stream", "-c", "input_line_number"], data)
            compare(["-nc", "inputs | input_line_number"], data)
        for data in [b'bad\n[3]\n', b'bad\n[3]', b'[1,]\n2\n[3]', b']\n]\n]']:
            compare(["--stream-errors", "-c", "input_line_number"], data)
        (folder / "left").write_bytes(b'[1,\n')
        (folder / "right").write_bytes(b'2]\n3\n')
        for query in ("input_filename", "input_line_number"):
            compare(["--stream", "-c", query, "left", "right"], b"")

    print(f"{executable.name}: {count} streaming comparisons passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() / f"ojq-{sys.argv[2]}", sys.argv[3:])
