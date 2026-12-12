"""Compare the freestanding image with jq on repository fixtures and selectors."""

from itertools import product, zip_longest
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "bench"))
from fixtures import prepare

ENV = dict(os.environ, LC_ALL="C", TZ="UTC", HOME="/nonexistent", NO_COLOR="1")


def invoke(command, case, diagnostic=None):
    with tempfile.TemporaryDirectory(prefix="ojq-case-") as scratch:
        prepare(Path(scratch), case)
        result = subprocess.run(
            [*command, *case["args"]], cwd=scratch, env=ENV,
            input=case["stdin"].encode(), capture_output=True, timeout=15,
        )
        assert result.returncode == case["status"], (
            case["name"], command, case["status"], result.returncode, result.stderr[:300]
        )
        if diagnostic is not None:
            assert bool(result.stderr) == diagnostic, (case["name"], command, result.stderr[:300])
        return result.stdout


def selector_cases():
    def documents(rows):
        return "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
                       for row in rows)

    # One compact result per document makes an omitted value distinguishable
    # from null, an empty array, or an error that discards the whole array.
    values = [
        None, False, 0, "x💧y", {}, {"b": False}, {"b": [0, 1]}, [], [None],
        [0, False, 0], [[], [1], [2, 3]], [{"b": 1}, 0, {}, {"b": 1}],
    ]
    rows = values + [[v] for v in values]
    rows += [{"a": a, "b": b, "k": k, "lo": lo, "hi": hi}
             for a, b in zip(values, reversed(values))
             for k, lo, hi in (("b", 0, -1), (0, None, 2), (False, "bad", True))]
    data = documents(rows)
    bases = (".a", ".a?", ".[0]?", ".[]?", "(.a?,.b?)")
    steps = (".b?", "[0]?", "[-1]?", "[]?[]?", "[]?.b?", "[.k?]?",
             "[.lo?:.hi?]?", "[:.hi?]?", "[.lo?:]?", "[0?:1?]?")
    for base, step in product(bases, steps):
        term = base + step
        yield f'try [0,{term},1] catch "caught"', data, 0
        yield f'[0,[1,{term},2]?,3]', data, 0
        yield f'try [path({term})] catch "caught"', data, 0

    # Empty bounds skip later work. Explicit errors identify which filter
    # ran first without relying on either program's diagnostic wording.
    for term in (
        'error("base")[error("key")?]?', 'error("base")[error("lo")?:error("hi")]?',
        'error("base")[(0,1):error("hi")?]?', 'error("base")[error("lo"):error("hi")]?',
        'error("base")[:error("hi")]?', '(error("base")[:error("hi")])?',
        'try (try .a.b? catch error("inner")) catch .',
    ):
        yield f'try [{term}] catch .', "[]", 0

    # Zero, one and repeated results for each bound, with two bases. Keep
    # duplicates and order significant, including when a bound is invalid.
    bounds = ([], [0], [-1, 0, -1], [None, False, 2])
    data = documents({"a": [0, 1, 2], "b": "x💧y", "lo": lo, "hi": hi}
                     for lo, hi in product(bounds, repeat=2))
    for term in ("(.a,.b)[.lo[]?:.hi[]?]?", ".a[.lo[]?]?", ".b[:.hi[]?]?"):
        yield f'[{term}]', data, 0
        yield f'[path({term})]', data, 0

    # Each key must read a fresh base and each start must read a fresh end.
    yield '[input[(0,1)]?]', 'null\n[1,2]\n[3,4]\n', 0
    yield '[input[(0,1):input]?]', 'null\n1\n[1,2]\n2\n[3,4]\n', 0

    # Run without a collecting array too. The projector and the expression
    # evaluator must agree on -e, even when the last input emits nothing.
    for query in ('.a?[]?.b?', '(.a?[]?.b?)', 'try .a?[]?.b? catch 0'):
        for source, status in (
            ('', 4), ('{"a":[0,[]]}', 4), ('{"a":[{}]}', 1),
            ('{"a":[{"b":false},0]}\n{}', 1), ('{"a":[{"b":1},{"b":1}]}\n{}', 0),
        ):
            yield query, source, status
    for source, status in (
        ('{"a":[1],"lo":[],"hi":[1]}', 4), ('{"a":[1],"lo":[0],"hi":[false]}', 4),
        ('{"a":null,"lo":[0],"hi":[1]}', 1), ('{"a":[1],"lo":[1],"hi":[0]}', 0),
        ('{"a":[1,2],"lo":[0,0],"hi":[1,2]}\n{}', 0),
    ):
        yield '.a[.lo[]?:.hi[]?]?', source, status

    # Runtime errors, invalid JSON after a complete result, and syntax
    # errors must not turn into successful empty selections.
    for query in ('.a[0]?', '(.a[0]?)', '[[.a[0]?]]', '.[.k]?', '.[.lo:1]?', '.[0:.hi]?'):
        yield query, '[]', 5
    for query, suffix in product(('.a?[]?', 'try [.a?[]?] catch 0'),
                                 ('[1,]', '{"a":[2],"x":}', '{"a":[[')):
        yield query, '{"a":[1]}\n' + suffix, 5
    for query, source in (
        ('.[0?]?', '[2]'), ('.[0?]', '[3]'), ('.["a"?]?', '{"a":2}'),
        ('.["?"]', '{"?":1}'), ('.[- 1]?', '[2]'), ('.[ - 1 ? ]', '[1]'),
        ('.a? //0', '{}'), ('. as [$v] ?// {v:$v} | $v', '[1] {"v":2}'),
    ):
        yield query, source, 0
    for query in ('.[?]', '.a?[0', '.[1:2:3]?', '[[.a?],]', 'try .a? catch',
                  '.[:]', '.[: ]?', '.a?//0', '.a?//.x', '. as [$v] ? // {v:$v} | $v'):
        yield query, 'null', 3
    # An earlier successful pattern must not hide an invalid alternative.
    for pattern in ('1', 'true', '[]', '{}', '[$v] ?// false'):
        yield '. as [$v] ?// ' + pattern + ' | $v', '[1]', 3
    yield '. as [$v] ?// $v | $v', '[1] 2', 0


def verify_selectors(binary, runner):
    count = 0
    for query, data, status in selector_cases():
        case = {"name": (query, data[:100]), "args": ["-ce", query], "stdin": data, "status": status}
        diagnostic = status in (3, 5)
        expected = invoke(["jq"], case, diagnostic)
        got = invoke([*runner, binary], case, diagnostic)
        if got != expected:
            # Only the two large matrices have one output per input.
            # Keep short multi-document examples intact for replay.
            if len(data) <= 100:
                raise AssertionError((query, data, expected, got))
            rows = data.splitlines()
            for i, (a, b) in enumerate(zip_longest(expected.splitlines(True), got.splitlines(True))):
                if a != b:
                    raise AssertionError((query, rows[i] if i < len(rows) else data, a, b))
        count += 1
    print(f"{binary.name}: {count} selector cases match jq stdout, exit status and diagnostic presence")


def verify(binary, runner):
    count = 0
    for group in ("ojq-filters", "ojq-options", "ojq-edge"):
        cases = json.loads((ROOT / "tests/cases" / f"{group}.json").read_text())
        for case in cases:
            expected = invoke(["jq"], case)
            got = invoke([*runner, binary], case)
            assert got == expected, (case["name"], got[:300], expected[:300])
            count += 1
    print(f"{binary.name}: {count} repository fixtures match jq stdout and exit status")
    verify_selectors(binary, runner)


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() / f"ojq-{sys.argv[2]}", sys.argv[3:])
