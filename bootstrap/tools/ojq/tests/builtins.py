"""Compare freestanding jq builtin results with jq's JSON output, one row at a time."""

import base64
import json
import os
import platform
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
BOOTSTRAP = HERE.parents[1]
DRIVER = r"""
fn jb_arg(entry: u64) -> u64 needs { native } {
    if entry == 0 { 0 } else { j_get(entry, 1) }
}

fn main() -> unit needs { native, stdin, stdout } {
    j_init();
    j_input(true, 0);
    j_set(8, 2);
    j_require(!j_builtin_exists(j_text("unknowable"), false), "unexpected registration at byte");
    j_require(!j_builtin_exists(j_text("has"), false) && !j_builtin_exists(j_text("length"), true),
              "unexpected arity at byte");
    j_require(!j_format_exists(j_text("sv ")) && !j_format_exists(j_text("uri ")),
              "partial format name at byte");
    while j_nonspace() != 256 {
        let row = j_read(49152);
        let head = j_get(row, 1);
        let value = cell(head);
        let a = cell(value);
        let b = if a == 0 { 0 } else { cell(a) };
        let name = j_get(jb_arg(head), 1);
        let format = j_format_exists(name);
        let chained = j_get(row, 3) == 5;
        let registered = j_builtin_exists(name, !chained && a != 0);
        j_require(format != registered, "missing or conflicting registration at byte");
        let prepared = if chained {
            j_builtin(j_get(jb_arg(cell(b)), 1), jb_arg(value), 0, 0)
        } else { jb_arg(value) };
        let result = if chained {
            if prepared <= 1 { prepared } else { j_builtin(name, prepared, 0, 0) }
        } else {
            if format { j_format(name, prepared) } else { j_builtin(name, prepared, jb_arg(a), jb_arg(b)) }
        };
        if result == 0 {
            j_fixed("\"!\"\n")
        } else {
            j_emit(91);
            if result != 1 { j_json(result) };
            j_fixed("]\n")
        }
    };
    j_flush()
}
"""


def cases():
    values = [None, False, True, 0, -2.5, "", "油", [], [False], {}, {"x": 0}]
    for name in ("type", "not", "empty", "nulls", "values", "booleans", "numbers",
                 "finites", "strings", "arrays", "objects", "iterables", "scalars"):
        yield name, [[item] for item in values]

    for name in ("length", "utf8bytelength"):
        yield name, [[v] for v in values + ["e\u0301", "\x00油🥳", -2147483648, -1.75, {"b": 1, "a": 2}]]
    strings = ["", "aaa", "a\x00b", "Öl/油", "AaZz 19!ß", "🪔prefix🪔"]
    for name in ("ascii_downcase", "ascii_upcase"):
        yield name, [[s] for s in strings + [None, [], 1]]
    for name in ("startswith", "endswith", "ltrimstr", "rtrimstr"):
        yield name, [[s, piece] for s in strings for piece in ("", "a", "aa", "油", "a\x00", "🪔", s)]
    pairs = [[["x", "y"], i] for i in (-1, -0.5, 0, 1.4, 2, 9e17, "0", False)]
    pairs += [[{"a": None, "": False, "a\x00": 1}, k] for k in ("", "a", "a\x00", "z", 1)]
    pairs += [[None, "x"], [False, "x"], [3, 2], [None, None]]
    yield "has", pairs
    yield "in", [[item, owner] for owner, item in pairs]
    points = [0, 1, 65, 127, 128, 2047, 2048, 55295, 57344, 65535, 65536, 1114111]
    yield "explode", [[s] for s in strings + ["".join(map(chr, points)), None, 0]]
    yield "implode", [[a] for a in ([], points, [65.5], [0, 1, 2], [55296, 57343, -1, 1114112],
                                      [False], [1, "a"], "oops", None)]
    space = [9, 10, 11, 12, 13, 32, 133, 160, 5760, *range(8192, 8203), 8232, 8233, 8239,
             8287, 12288, 8203, 65279]
    for name in ("trim", "ltrim", "rtrim"):
        yield name, [[chr(c) + "  🪔  " + chr(c)] for c in space] + [[""], [" \t\n "], [False]]
    yield "split", [[s, sep] for s in strings + ["aaa", "aaaaa", ",a,,b,", "ababcabab", ",,"]
                    for sep in ("", "aa", ",", "ab", "abab", "\x00", "🪔")]
    for name in ("index", "rindex", "indices"):
        yield name, [[s, key] for s in strings + ["🍀aaa", "🥳🍀🍀🍀", "e\u0301az", "ababa", "aaaab"]
                     for key in ("", "\x00", "aa", "a", "🍀🍀", "aba", "aab", "z", s)]
    for name in ("tostring", "tojson"):
        yield name, [[v] for v in values + strings + [{"q": ["𝄞", 8e-10, 3.50], "x": 1}, "a" * 4100]]
    joinables = [[], [True], [None], ["", "", "end"], ["a", None, False, 1, -2.5, "🥳"],
                 [1, {}], {"second": 2, "first": 1}, {"x": [1]}, False, None, "abc"]
    yield "join", [[items, sep] for items in joinables for sep in ("", "·", "\x00", "a,b", None, 2)]
    numbers = [" ", "\t3", "3 ", "-0", "-00.00", "9", "05", " +.0e5", "-.5", ".5", "+1",
               "+00", ".", "-", "--3", "1.e-4", "1.", ".e2", "00034", "00034.500e-3", "5e+0",
               "1E+010", "12e", "1e-", "01.00", "2..3", "1_000", "1e002", "0xAF", "-06e+001",
               "2\x003", "123456789012345678901234567890", "-0.00000001e-10"]
    yield "tonumber", [[v] for v in values + numbers]
    yield "toboolean", [[v] for v in values + ["true", "false", "0", "TRUE", "true\x00"]]
    groups = [[], {}, {"x": False, "y": 0}, [False], [None], [True, False, None], [0, "", {}],
              [2.0, 2, 2.0, 2], ["b", 1, "a", False, [], {}], [[2, 0], [2], [2, -1]],
              [{"a": 1, "b": 2}, {"b": 2, "a": 1}], [-3.25, 2, -4, 3.5, 0, 42, -100]]
    for name in ("any", "all", "first", "last", "min", "max"):
        yield name, [[v] for v in values + groups]
    orders = groups + [[None, True, 3, 3.0, "a", [None], [1, 2], [1, 1], {"b": 1}, {"a": 0}],
                       [{"x": [1]}, {"x": [2]}, {"x": [1.0]}, {"x": None}],
                       ["a", "aa", "", "\x00", "油", "z", "¤"], list(range(65, -1, -1))]
    orders.extend([[(j * 17 + i) % 23 for j in range(i)] for i in (3, 7, 8, 9, 32, 33, 511)])
    for name in ("reverse", "sort", "unique"):
        yield name, [[v] for v in values + orders]
    objects = [{"z": 1, "a": False, "A": [], "a\x00b": 2, "a\x00": 3, "": True, "油": "💧"},
               {f"key{i:03d}": i for i in range(72, -1, -1)}]
    for name in ("keys", "keys_unsorted"):
        yield name, [[v] for v in values + groups + objects]
    yield "to_entries", [[v] for v in values + groups + objects]
    entries = [[{"key": "a", "value": False, "Value": True}], [{"key": "z"}],
               [{"key": None, "Key": "a\x00", "value": None, "Value": "fallback"}],
               [{"key": False, "Name": "🔔", "Value": [1]}], [{"name": "x", "value": 2}],
               [{"key": "x", "value": 1}, {"Key": "y", "Value": 2}, {"name": "x", "value": 3}],
               [{"key": 1, "value": 2}], [{"Key": "x"}, {"name": False}],
               {"x": {"key": "ok", "value": 2}}]
    yield "from_entries", [[v] for v in values + entries]
    items = [[], [1, 1, 1, 1], [1, 2, 1, 2, 1], [False, None, True, "x"],
             [{"a": 2.0}, "x", {"a": 2}], [[1], [1]], {"x": [2, 4]}, {"x": 1}, None]
    for name in ("index", "rindex", "indices"):
        yield name, [[v, key] for v in items for key in ("x", None, False, 1, [1, 1], [1, 2, 1],
                                                          [[1]], [], {"a": 2})]
    members = [None, True, False, 2, 2.0, -2, "", "a\u0000b", "\u0000", "🍀", "🌱🍀", {}, {"x": None},
               {"x": 2, "b": []}, [], [2], [2, 2], [None], [False], ["🍀"], ["🌱🍀"], [[2]], [[2, 3]]]
    nested = [[{"x": [False, {"y": ["oil", 3]}, {"y": [2]}]}, {"x": [{"y": ["il"]}]}],
              [[{"a": False}, {"b": 2}], [{"b": 2}, {"a": False}]], [[1, 2, 3], [3, 1]],
              [[{"x": [1]}], [{"x": [1]}, {"x": [2]}]], [{"a": {"b": 1}}, {"a": {"b": 2}}]]
    for name in ("contains", "inside"):
        yield name, [[a, b] for a in members for b in members] + nested + [[b, a] for a, b in nested]
    boxes = values + [[], [[]], [[0], [-1, [], 3], 4], [[[[1]]]], [None, False, {"x": [1]}],
                      {"z": [3, [[2]]], "a": {"v": 1}}, [{"x": 1}, [[], [], 1], 0]]
    yield "flatten", [[value] for value in boxes]
    yield "flatten", [[value, limit] for value in boxes for limit in
                      (0, 0.0, 1, 1.0, 2, 4, -0.25, 0.25, 1.25, 100000000, -1, "1", None, True)]
    matrices = [[], [[]], [[], [], []], [None, None], [None, [], [1, True], [False]],
                [[], [1, 2], [3]], [[{"r": "hi"}], [[1], [2]]], [[1], None], [None, [1], [2]],
                [1, 2], [0], [0, [1]], [False], [[], {}], [[], "x"], {"a": [1, 2], "b": [3]},
                [[i * j for i in range(j % 25)] for j in range(128)]]
    yield "transpose", [[value] for value in values + matrices]
    sorted_items = [[], [2], [-2, 0, 0, 1, 4], [None, False, True, 3.0, "", "λ", [1], {"z": 2}],
                    *[[0] + [1] * n + [2, 4, 5] for n in range(20)], None, False, "x", {}]
    yield "bsearch", [[items, key] for items in sorted_items
                      for key in (None, False, -9, 0, 1, 3, 3.5, "", "λ", "無", [1], {"z": 2})]
    fields = values + strings + [["", None, "", None], [None, False, True, 2.0, 1e-9, -3.2],
                                 ["x,y", 'quoted "item"', "'", "a\x00b", "\\", "\r\n\t", "油"],
                                 ["first", ["nested"]], [{}], [f"field{i}" for i in range(1024)]]
    for name in ("@csv", "@tsv", "@sh"):
        yield name, [[v] for v in fields]
    markup = fields + ["<a data='&amp;'>&</a>", "".join(map(chr, range(128))),
                       "https://example.org/file?a+b=x y#frag", {"a": ["<💧>", '"', False, 8e-10]}]
    for name in ("@text", "@json", "@uri", "@html"):
        yield name, [[v] for v in markup]
    encoded = ["%00", "a%00b", "%41%20%42%2b+", "%E2%82%AC", "%f0%9f%aa%94", "õ +%20",
               "%ed%a0%80", "%F4%90%80%80", "%c0%80", "%FF", "%00%", "a%1", "%1z", "%e2%82"]
    yield "@urid", [[v] for v in markup + encoded]
    yield "@base64", [[v] for v in markup + ["a", "aa", "aaa", "aaaa", "油\0" * 129]]
    blobs = [bytes([i]) for i in range(256)] + [bytes(range(256)), "🪔\x00».油".encode(),
             b"\xe9A", b"\xf1AB", b"\xe9AB", b"\xc0\x80", b"\xe2\x80\x00", b"\xed\xa0\x80", b"\xf5\x80\x80\x80", b"\xf0\x90\x80"]
    yield "@base64d", [[base64.b64encode(v).decode()] for v in blobs] + [
        [v] for v in values + ["a=", "AA", "abc===", "abc", "=", "==A", "YQ==!", "AA-",
                                 "AA_", "QUJDA", "YQ", "AB==", "ABCD\n", "Q\x00A"]]
    dates = ["1970-01-01T00:00:00Z", "1969-12-31T23:59:59Z", "1969-12-31T23:59:58Z",
             "1969-12-31T23:59:57Z", "1970-1-1T0:0:0Z", "2020-02-29T23:59:60Z",
             "2014-01-02T03:04:05Z", "2000-01-01T00:00:00Z\n", "2000-01-01T00:00:00Zbad",
             "0000-01-01T00:00:00Z", "9999-12-31T23:59:59Z", "2001-01-01T00:00:00+01:00",
             "2021-04-31T13:00:00Z", "2021-01-01T12:00:00.001Z", "1970-01-01T24:00:00Z",
             "1970-00-01T12:30:00Z", "1985-01-00T00:00:00Z", "1970-01-01T12:59:62Z"]
    dates += [f"{year:04}-{month:02}-29T08:35:17Z" for year in
              (1, 400, 1000, 1582, 1800, 1900, 1969, 2000, 2023, 2024, 2100, 2400) for month in range(1, 13)]
    for name in ("fromdate", "fromdateiso8601"):
        yield name, [[v] for v in values + dates]
    calendar = [[], [1970], [1970, 0, 1], [2020, 1, 29, 12, 3, 4, 6, 59],
                [1970, 0, 1, 0, 0, 59.5], [1970, 0, 1, 0, 0, -2], [1970, 0, 1, 0, 0, -3],
                [2000, 0, 0], [2000, -1, 45], [2000, 12, 31, 24, -1, 61], [2000, 0, 1, 0, 0, None],
                [2000, 0, 1, 0, 0, 0, {}, 0], [1900, 1, 29, 0, 0, 0, 0, 0, {}],
                [1, 0, 1, 0, 0, 0], [9999, 11, 31, 23, 59, 59]]
    calendar.extend([[year, month, 1, 12, 30, 45] for year in (1900, 1970, 2000, 2024, 2100)
                     for month in range(-2, 14)])
    yield "mktime", [[v] for v in values + calendar]
    stamps = [-62167219200, -62135596800, -2208988800, -86401, -86400, -86399, -3, -2, -1, 0,
              -1.25, -0.125, 0.001, 59.875, 1e9, 86400, 951782400, 1582934400, 2147483647,
              2147483648, 253402300799, 253402300800]
    stamps.extend(range(-1893456000, 4102444800, 31234567))
    for name in ("todateiso8601", "todate"):
        yield name, [[v] for v in values + calendar + stamps]
    formats = ["%F %T %Z %z %s", "%Y %C %y %m %d %e %H %k %I %l %M %S %p %P",
               "%A %a %B %b %h %c %x %X %r %R %D", "%j %w %u %U %W %G %g %V"]
    yield "strftime", [[v, fmt] for v in values + calendar + stamps for fmt in formats]
    yield "strftime", [[0, fmt] for fmt in ("", "%% %t%n", "%Q%", "%Y\0%M", "油 %F", None, False)]
    # The first and last ISO weeks can spill into a neighboring year.
    yield "strftime", [[[y, 0, d], "%F %G-W%V-%u %U %W"] for y in range(1996, 2025) for d in range(-3, 6)]
    yield "strptime", [[v, "%FT%TZ"] for v in dates + values]
    yield "strptime", [
        [f"{y}-{d:03}", "%Y-%j"] for y in (1900, 2000, 2023, 2024, 2100)
        for d in (0, 1, 59, 60, 61, 365, 366, 367)
    ]
    yield "strptime", [
        ["20240229010203", "%Y%m%d%H%M%S"], ["2024-02-29  1:2:3", "%F %T"],
        [" 2024/2/29 07:05", "%Y/%m/%d %R"], ["23:59:61", "%X"], ["24:00:00", "%T"],
        ["29/fEb/2024:20:15:16 +0530", "%d/%b/%Y:%T %z"],
        ["sAt, 01 JANUARY 2000", "%a, %e %B %Y"], ["May  4 1985", "%h %e %Y"],
        ["Thursday February 29 01:02:03 2024", "%c"], ["Tue 2024-02-29", "%A %F"],
        ["02/28/69 12:01:45 AM", "%D %r"], ["02/29/68 12:01:45 pm", "%x %r"],
        ["PM 1", "%p %I"], ["00 PM", "%I %p"], ["12:00:00 am", "%r"],
        ["9 PM", "%l %p"], [" 7", "%k"], ["19 56", "%C %y"], ["2024", "%Y"],
        ["2024-010 3", "%Y-%j %w"], ["2023-001 7", "%Y-%j %u"],
        ["2024-02-29 GMT", "%F %Z"], ["2024-02-29 payload", "%F"],
        ["2024-02-29 通知\0more", "%F"], ["2024-02-29Z", "%F"],
        ["2024\0ignored", "%Y"], ["2024", "%Y\0-%m"], ["%%\n2024\t09", "%%%%%n%Y%t%m"],
        ["", ""], ["", "%Y"], ["2024", "%Q"], ["2024", "%Y%"], ["2024", None],
    ]
    yield "strptime", [["2024-02-29T20:15:16" + zone, "%FT%T%z"] for zone in
                       ("Z", "+00", "+0530", "-01:45", "-0200", "+00:60", "+12:", "+123", "z", "")]
    yield "gmtime", [[v] for v in values + calendar + stamps + [
        -62.75, -1.875, -0.001, -0.00001, 0.00001, 1.125, 59.25, 60.5, 1000000000.125]]

    for name in ("isfinite", "isinfinite", "isnan", "isnormal", "normals"):
        yield name, [[v] for v in values + [-1e-320, 1e-310, 2.2250738585072014e-308,
                                            1e-300, 1e-30, 1, 1e308, 1.7976931348623157e308]]


    nonfinite = ["nan", "NaN", "+NaN", "sNaN", "-snan0", "NaN00", "NaN3", "qnan", "nan()",
                 "iNf", "InfINity", "-INFINITY", "+Inf", "inf ", " Infinity", "1e999", "-1e999",
                 "1.7976931348623158e308", "1.7976931348623159e308", "2.2250738585072013e-308"]
    for name in ("nan", "infinite"):
        yield name, [[v] for v in values]
    yield "tonumber", [[v] for v in nonfinite]
    for name in ("isnan", "isfinite", "isinfinite", "isnormal", "type", "length", "numbers",
                 "finites", "normals", "tostring", "tojson"):
        yield "tonumber|" + name, [[v] for v in nonfinite]
        yield "nan|" + name, [[None]]
        yield "infinite|" + name, [[None]]
    for name in ("gmtime", "todate"):
        yield "tonumber|" + name, [[v] for v in nonfinite[:15]]


def run(command, data):
    result = subprocess.run(command, input=data, capture_output=True, timeout=40,
                            env=dict(os.environ, LC_ALL="C", TZ="UTC"))
    assert result.returncode == 0 and not result.stderr, (command, result.stderr)
    return result.stdout


def fixtures():
    records = []
    expected = []
    for name, rows in cases():
        args = len(rows[0]) - 1
        assert all(len(row) == args + 1 for row in rows)
        call = name + ("", "($a)", "($a;$b)")[args]
        query = '.[2] as $a | .[3] as $b | .[1] | try [' + call + '] catch "!"'
        prefix, _, function = name.removeprefix("@").rpartition("|")
        extra = [None, None, prefix] if prefix else []
        inputs = [json.dumps([function, *row, *extra], allow_nan=False, separators=(",", ":")).encode()
                  + b"\n" for row in rows]
        output = run(["jq", "-cM", query], b"".join(inputs)).splitlines(keepends=True)
        assert len(output) == len(rows), (name, len(rows), len(output))
        records.extend(inputs)
        expected.extend(output)
    return records, expected


def main():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    other, emulator = ("arm64", "QEMU_AARCH64") if host == "x64" else ("x64", "QEMU_X86_64")
    targets = [(host, [])]
    if os.environ.get(emulator):
        targets.append((other, [os.environ[emulator]]))
    inputs, expected = fixtures()
    with tempfile.TemporaryDirectory() as directory:
        driver = Path(directory) / "main.oil"
        driver.write_text(DRIVER)
        files = [BOOTSTRAP / "lib/ascii.oil", *(HERE / f"{source}.oil" for source in
                 ("scan", "read", "output", "query", "builtins")), driver]
        for arch, runner in targets:
            binary = driver.with_name("builtins-" + arch)
            seed = BOOTSTRAP / "seeds" / ("oil-linux-" + arch)
            subprocess.run([*runner, seed, "build", "--must-use", "--strict-borrows", *files, "-o", binary],
                           check=True, timeout=60)
            actual = run([*runner, binary], b"".join(inputs)).splitlines(keepends=True)
            for row, got, want in zip(inputs, actual, expected):
                if row.startswith(b'["gmtime",') and got != want:
                    # jq emits tiny fractional seconds in double notation
                    # (1e-05). Require the exact same decimal value (0.00001).
                    got = json.loads(got, parse_float=Decimal)
                    want = json.loads(want, parse_float=Decimal)
                assert got == want, (arch, row[:160], got[:200], want[:200])
            assert len(actual) == len(expected), (len(actual), len(expected))
            print(f"Verified {len(inputs)} freestanding ojq builtins cases on linux-{arch}")


if __name__ == "__main__":
    main()
