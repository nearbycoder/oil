"""Compare a built ojq with jq and with the ordinary, unbuffered evaluator."""

from pathlib import Path
import subprocess
import sys
import tempfile


QUERY = "select(.live) | .item.text"


def verify(binary, runner):
    count = 0

    def check(data, query=QUERY, *flags, malformed=False, ordered=False):
        nonlocal count
        # Regular files give the page-boundary tests reproducible short tails.
        with tempfile.TemporaryFile() as source:
            source.write(data)

            def run(command, merge=False):
                source.seek(0)
                p = subprocess.run([*command, *(flags or ("-re",)), query], stdin=source,
                                   stdout=subprocess.PIPE, timeout=10,
                                   stderr=subprocess.STDOUT if merge else subprocess.PIPE)
                return p.returncode, p.stdout, p.stderr

            fast = [*runner, binary]
            slow = [*fast, "--unbuffered"]
            actual = run(fast)
            expected = run(slow)
            assert actual == expected, (query, flags, data[-120:], actual, expected)
            if ordered:
                assert run(fast, True) == run(slow, True), (query, flags, data[-120:])
            if malformed:
                assert actual[0] == 5 and actual[2] and actual[1] == b"first\nsecond\n", actual
            else:
                status, out, err = run(["jq"])
                assert status in (0, 1, 4, 5), (query, status, err)
                assert (actual[0], actual[1], bool(actual[2])) == (status, out, bool(err)), (
                    query, flags, data[-120:], actual, status, out, err)
        count += 1

    def row(flag, value, suffix=b"true"):
        return (b'{"n":123,"item":{"text":' + value + b'},"live":' + flag
                + b',"more":[' + suffix + b',"end"]}')

    first = row(b"true", b'"first"')
    second = row(b"true", b'"second"')
    drop = row(b"false", b'"drop"')
    empty = row(b"null", b'"empty"')
    prefix = first + drop + second + empty
    # Both predicate orders, learning on a rejected input, changing widths,
    # and decoded strings before and after a skipped result.
    sample = (drop + prefix + row(b"true", br'"a\n\u00e9"') + row(b"false", br'"\u0000"')
              + row(b"true", b'""', b"false") + row(b"true", b'"\x7f"') + b"\r\n")
    for flags in (("-re",), ("-ce",), ("-je",), ("--raw-output0", "-e"), ("-ae",)):
        check(sample * 360 + drop, QUERY, *flags)
    check(drop * 20 + empty)
    check(row(b"true", b"false") + drop * 20 + empty)
    check(prefix + row(b"true", br'"\u0000"'), QUERY, "--raw-output0", "-e", ordered=True)
    check(prefix + row(b"true", b'"' + b"x" * 32768 + b'"') + second)
    check((b'{"live":true,"item":{"text":-1.20}}{"live":false,"item":{"text":2}}'
           b'{"live":true,"item":{"text":0.0000001}}{"live":true,"item":{"text":7e2}}') * 80)
    # Repeated decoded keys, long literal fragments, nested lookalikes, and
    # an earlier null that changes the step count in the predicate sample.
    repeated = (br'{"a.b":null,"a.b":false,"\u0061.b":%s,"other":{"a.b":true},'
                br'"0123456789abcdefghi":{"x":1,"x":%d},"tail":false}')
    rows = b"\n".join(repeated % (test, i) for i, test in enumerate(
        (b"false", b"true", b"null", b"true") * 550))
    check(rows, 'select(.["a.b"]) | .["0123456789abcdefghi"].x')
    check(rows, 'select(."a.b"?) | ."0123456789abcdefghi"["x"]?')
    check(rows.replace(b'"a.b":null,', b""), 'select(.["a.b"]) | ."0123456789abcdefghi".x')
    check((br'{"\u0000":true,"":{"q":"pass"},"tail":false}'
           br'{"\u0000":false,"":{"q":"drop"},"tail":true}') * 30,
          r'select(."\u0000") | .[""].q')

    # A late duplicate can change the tentative predicate or selected value.
    check(prefix + first[:-1] + br',"\u006cive":false}' + second)
    check(prefix + drop[:-1] + br',"\u006cive":true}' + second)
    check(prefix + first[:-1] + b',"item":{"text":"replacement"}}')
    for truthy in (b"0", b'""', b"[]", b"{}"):
        check(prefix + row(truthy, b'"truthy"') + drop + second)
    invalid = b'{"live":true,"item":false}'
    skipped = b'{"live":false,"item":false}'
    for suffix in (invalid, invalid + drop, invalid + first, b"[]", b"[]" + first,
                   skipped, b'{"live":true,"item":{}}', b"{}" + drop, b"null"):
        check(prefix + suffix, ordered=True)
    for query in ("select(.live?) | .item.text?", "(select(.live) | .item.text)?",
                  "try (select(.live) | .item.text) catch 7", "select(.live) | .item[]",
                  "select(.live) | .item[.key]", "select(.live, .live) | .item.text",
                  "def select(f): .; select(.live) | .item.text"):
        check((prefix + invalid + skipped + b'{"live":true,"key":"text","item":{"text":4}}') * 3,
              query, "-ce", ordered=True)

    for cut in range(1, len(drop), 3):
        check(b" " * (65536 - len(first) - cut) + first + drop + second)
    # Never publish the candidate or skip syntax validation on false.
    for flag in (b"true", b"false"):
        good = row(flag, b'"tentative"')
        for bad in (good[:-1], good.replace(b"123", b"01"), good.replace(b"123", b"1e-"),
                    good.replace(b"tentative", br"\uDC00"), good.replace(b"end", b"\xff"),
                    good.replace(b"end", br"\uD800"), good[:-2] + b",]}"):
            check(prefix + bad, malformed=True, ordered=True)
    for bad in (b"tru", b"false1", b"nul", b"nule"):
        check(prefix + row(bad, b'"tentative"'), malformed=True, ordered=True)
    print(f"{binary.name}: {count} conditional projections, fallbacks and error order cases passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() / f"ojq-{sys.argv[2]}", sys.argv[3:])
