"""Compare results preceding a runtime error with jq on a built ojq image."""

from pathlib import Path
import subprocess
import sys


def verify(binary, runner):
    count = 0

    def compare(data, *filters):
        nonlocal count
        for query in filters:
            def run(command):
                result = subprocess.run([*command, "-ce", query], input=data,
                                        capture_output=True, timeout=15)
                return result.returncode, result.stdout, bool(result.stderr)

            expected = run(["jq"])
            assert expected[0] in (0, 1, 4, 5), (query, data, expected)
            actual = run([*runner, binary])
            assert actual == expected, (query, data, actual, expected)
            count += 1

    compare(b'[{},1]', '(.[].a)?', '[try .[].a.b? catch 0]', '(.[].a)')
    compare(b'[1,{}]', '(.[].a)?', '[try .[].a catch 0]')
    rows = b'[{"a":{"b":2}},{"a":7},{},1,{"a":{"b":9}}]'
    # An optional selector skips bad inputs locally. A grouped try ends at
    # the first error, retaining only results already produced by its body.
    compare(rows,
            '[try .[].a.b? catch 0]', '[.[].a?.b?]', '[(.[].a.b)?]',
            '[try (.[] | .a.b?) catch 0]', '[.[] | try .a.b? catch 0]',
            '[try (.[].a | .b?) catch 0]', '[try (.[].a as $x | $x.b?) catch 0]',
            '[try (7, .[].a.b?, 8) catch 0]', '7, (.[].a.b?), 8',
            'def read(f): f; [try read(.[].a.b?) catch 0]',
            '[try path(.[].a.b?) catch 0]')

    # An array is one result, emitted only after its entire body succeeds.
    compare(rows,
            'try [.[].a.b?] catch 0', '[try [1, .[].a.b?, 2] catch 0]',
            '[[.[].a.b?]?, 9]', '[try map(.a.b?) catch 0]',
            '[try ([1,2], [.[].a], [3]) catch 0]', '[try [.[].a.b?] catch empty]')

    # Drain only keys, end bounds and bases produced before the first error.
    compare(b'[2]',
            'try .[0:(1,error(2))]? catch .', '[try .[(0,error(3))]? catch .]',
            '[try .[(0,1,error(3)):(1,2,error(4))]? catch .]',
            '[try (.,error(5))[(0,1)]? catch .]',
            '[try (.,error(6))[(0,error(7)):(1,error(8))]? catch .]')
    compare(b'[[1,2],[3],false,[4]]',
            '[try .[][] catch 0]', '[try .[][0] catch 0]', '[try .[][:1] catch 0]')

    # In a product an inner error stops the outer iterator as well.
    compare(rows, '[try (.[].a.b? == 2) catch 0]', '[try (2 == .[].a.b?) catch 0]',
            '[try {x:.[].a.b?} catch 0]')
    compare(b'null',
            '[try ((1,2,error(3)) + (4,5,error(6))) catch .]',
            '[try ((1,2) + (4,5,error(6))) catch .]', '[try (error(1) + empty) catch .]',
            '[try {a:(1,2),b:(3,error(4)),c:(5,6)} catch .]',
            '[try {a:(1,2),("x","y",error(3)):(5,6)} catch .]',
            '[try {("a",1,"b"):2} catch 0]', '[try {a:empty,b:(1,error(3))} catch .]',
            '[try pow((1,2,error(3));(4,5)) catch .]')

    # Errors in a handler or in downstream work belong to the outer scope.
    compare(b'null',
            '[try (try (1,error(2)) catch (.,error(3))) catch .]',
            '[try ((1,error(2)) | try error(3) catch .) catch .]',
            '[try ((1,error(2)) | error(3)) catch .]',
            '[try ((try (1,error(2)) catch 3) | error(4)) catch .]',
            '[try ((null,false,error(2)) // 3) catch .]',
            '[try (if (true,false,error(3)) then 1 else 2 end) catch .]',
            '[try (if (true,false) then (1,error(2)) else 3 end) catch .]',
            '[try ((true,false) and (true,error(2))) catch .]',
            '[try select((true,error(2))) catch .]', '[try (-(1,error(2))) catch .]',
            'try (1,error(2)) catch (.,error(3))',
            '[label $stop | (1,error(2)) | (.,break $stop)]')
    compare(b'[{},1]\n[{"a":false},1]\n[{"a":3}]\n', '(.[].a)?', '[try .[].a catch 0]')
    print(f"{binary.name}: {count} error prefix and catch scope cases match jq")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() / f"ojq-{sys.argv[2]}", sys.argv[3:])
