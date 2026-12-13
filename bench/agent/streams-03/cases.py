"""Deterministic files, command lines and independent stdout/exit oracles."""

from decimal import Decimal
import hashlib
import json
import os
import re
import subprocess

from bench import selfhost

REVISION = "242765562d7962ede8e498309593a8407053fd73"
SIDES = "RSOBN"
TOOLS = {
    "ojq": ("bjq", "jq"), "oawk": ("bawk", "awk"),
    "ogrep": ("bgrep", "rg"), "ofd": ("bfd", "fd"),
}
GREP = ["-j", "1", "--hidden", "--no-ignore", "-F", "-c"]
FIND = ["-j", "1", "-H", "-I", "-t", "f"]
FILTER = ["-F,", "$2 >= 95 { print $3, $1 }"]
NUMBER = re.compile(rb"[ \t]*([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)")


def identity(data):
    return dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def sources(tree):
    names = subprocess.check_output(
        ["git", "--no-replace-objects", "ls-tree", "-r", "--name-only", "-z", REVISION, "bootstrap"],
        cwd=selfhost.ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    files = [p for p in names.decode().split("\0") if p.endswith((".oil", ".py", ".sh", ".md"))]
    selfhost.archive(tree, REVISION, files)


def tree_oracles(tree):
    manifest, matches, listing = [], [], []
    for path in sorted(p for p in tree.rglob("*") if p.is_file()):
        name = b"./" + path.relative_to(tree).as_posix().encode()
        data = path.read_bytes()
        if b"\n" in name or b"\0" in data:
            raise ValueError(f"expected text source {name!r}")
        manifest.append([name.decode(), len(data), hashlib.sha256(data).hexdigest()])
        hits = sum(b"needs {" in line for line in data.split(b"\n"))
        if hits:
            matches.append(name + b":" + str(hits).encode() + b"\n")
        if name.endswith(b".oil"):
            listing.append(name + b"\n")
    digest = hashlib.sha256(json.dumps(manifest, separators=(",", ":")).encode()).hexdigest()
    return (dict(files=len(manifest), bytes=sum(m[1] for m in manifest), sha256=digest),
            b"".join(sorted(matches)), b"".join(sorted(listing)))


def irregular_json(i):
    # A short run of identical shapes, then a miss, a new shape or a long token.
    if i % 2048 == 0:
        return '{"pad":"' + 'p' * 65539 + '","platform":17,"stop":{"label":"far"}}'
    k = i % 19
    if k < 11:
        return '{"platform":%d,"stop":{"label":"bay-%d"}}' % (i % 23, i)
    return (
        '{}', '{"platform":null,"stop":{}}', '{"platform":"17","stop":{"label":null}}',
        '{"stop":{"label":"夜行"},"platform":17.0}', '{"platform":17,"platform":3}',
        r'{"stop":{"label":"a\tb\"c"},"platform":1.7e1}',
        r'{"platform":3,"platform":17,"stop":{"label":"\u03a9"}}',
        '{ "stop" : { "label" : "' + 'z' * (i % 131) + '" }, "platform": -17 }',
    )[k - 11]


def csv_rows():
    forms = ("95", "+95", "-102", ".95e+2", "095", "94.99", "95.", "9.50e1", "950E-1",
             " 95 ", "0096.250", "94", "-0.0", "1e2", "+.94e2", "9999999999")
    for i in range(16384):
        yield f"s{i},{forms[i * 7 % len(forms)]},bay-{i % 41}"


def irregular_csv():
    forms = ("", "95kg", "94kg", "bad", "9e", "99e", " 96ms", "-2", "94", "95", "0100", "1E2")
    widths = (0, 1, 7, 31, 63, 64, 65, 113, 257)
    for i in range(16384):
        if i % 17 == 0:
            yield ""
        elif i % 29 == 0:
            yield f"only{i}"
        elif i % 37 == 0:
            yield f"short{i},101"
        else:
            width = 65539 if i % 2048 == 1 else widths[i % len(widths)]
            yield f"r{i},{forms[i % len(forms)]},dock-{i % 23}," + "x" * width


def selected(field, coerce):
    # Plain AWK comparison uses lexicographic order for nonnumeric strings.
    # Adding zero converts a numeric prefix and treats a missing prefix as zero.
    match = NUMBER.match(field)
    if match and (coerce or not field[match.end():].strip(b" \t")):
        return Decimal(match[1].decode()) >= 95
    return not coerce and field >= b"95"


def csv_output(data, coerce):
    output = bytearray()
    for row in data.split(b"\n"):
        first, field, third = (row.split(b",", 3) + [b"", b""])[:3]
        if selected(field, coerce):
            output.extend(third + b" " + first + b"\n")
    return bytes(output)


def fixtures(lab):
    inputs, cases = {}, {}

    def file(name, data):
        (lab / name).write_bytes(data)
        inputs[name] = identity(data)
        return name

    def add(name, oil, args, source, output, *, code=0, diagnostic=False, unsupported=None):
        blood, native = TOOLS[oil]
        paths = ["release/" + oil, "scalar/" + oil, "optimized/" + oil, blood, native]
        commands = {s: ["/lab/" + path, *args] for s, path in zip(SIDES, paths, strict=True)}
        wanted = {}
        for side in SIDES:
            status, err, out = code, diagnostic, output
            if unsupported and side in unsupported:
                status, err, out = unsupported[side]
            wanted[side] = dict(exit=status, diagnostic=err, stdout=identity(out))
            (lab / (name + "." + side + ".expected")).write_bytes(out)
        mode = "unsupported" if unsupported else "control" if code else "timed"
        tree = source in ("tree", "tiny")
        cases[name] = dict(mode=mode, commands=commands, input=source, unordered=tree, expected=wanted)

    latency = [f'{{"trip":{i},"latency_us":{i * 239 % 839},"zone":"z{i % 7}"}}'
               for i in range(16384)]
    decimals = ("2.50", "25e-1", "-8", "2.49", "0.025E2", "-0", "3", "10000001")
    delay = ['{"route":{"delay":%s},"id":%d}' % (decimals[i % len(decimals)], i)
             for i in range(12288)]
    mixed = [irregular_json(i) for i in range(8192)]
    for name, rows, query, extract in (
        ("latency", latency, ".latency_us >= 417", lambda r: r["latency_us"] >= 417),
        ("delay", delay, ".route.delay >= 2.5", lambda r: r["route"]["delay"] >= Decimal("2.5")),
        ("platform", mixed, ".platform == 17", lambda r: r.get("platform") == 17),
        ("label", mixed, ".stop.label", lambda r: r.get("stop", {}).get("label")),
        ("start-jq", latency[:1], ".latency_us >= 417", lambda r: r["latency_us"] >= 417),
    ):
        source = "mixed.jsonl" if rows is mixed else name + ".jsonl"
        if source not in inputs:
            file(source, "\n".join(rows).encode())
        values = [extract(json.loads(row, parse_float=Decimal)) for row in rows]
        output = "".join((v if isinstance(v, str) else json.dumps(v)) + "\n" for v in values)
        add(name, "ojq", ["-r", query], source, output.encode())

    integers = "\n".join(f"t{i},west,{i % 41},{i * 43 % 127}" for i in range(32768)).encode()
    result = b"".join(f"{i % 41} t{i}\n".encode() for i in range(32768) if i * 43 % 127 >= 80)
    add("column4", "oawk", ["-F,", "$4 >= 80 { print $3, $1 }"], file("four.csv", integers), result)
    for name, data in (("numeric", "\n".join(csv_rows()).encode()),
                       ("ragged", "\n".join(irregular_csv()).encode()), ("start-awk", b"x,97,row")):
        source = file(name + ".csv", data)
        add(name, "oawk", FILTER, source, csv_output(data, False))
        if name == "ragged":
            add("prefix", "oawk", ["-F,", "$2+0 >= 95 { print $3, $1 }"], source, csv_output(data, True))

    sources(lab / "tree")
    (lab / "tiny").mkdir()
    (lab / "tiny/single.oil").write_bytes(b"fn main() -> unit needs { stdout } { print(42) }\n")
    for tree, grep, find in (("tree", "counts", "extension"), ("tiny", "start-grep", "start-fd")):
        inputs[tree], counts, listing = tree_oracles(lab / tree)
        add(grep, "ogrep", [*GREP, "needs {", "."], tree, counts)
        add(find, "ofd", [*FIND, "-e", "oil", "", "."], tree, listing)

    good = b'{"platform":17,"tail":true}\n' * 32
    broken = file("broken.jsonl", good + b'{"platform":42,"tail":truX}\n')
    add("bad-tail", "ojq", ["-r", ".platform == 17"], broken, b"true\n" * 32, code=5, diagnostic=True)
    last = file("last.jsonl", good + b'{"platform":42,"tail":true}')
    add("false-last", "ojq", ["-e", ".platform == 17"], last, b"true\n" * 32 + b"false\n", code=1)
    add("empty", "ojq", ["-e", ".platform == 17"], file("empty.in", b""), b"", code=4)
    add("no-counts", "ogrep", [*GREP, "__absent_perf3__", "."], "tree", b"", code=1)
    add("no-files", "ofd", [*FIND, "-q", "__absent_perf3__", "."], "tree", b"", code=1)
    add("bad-script", "oawk", ["-F,", "$2 >= { print $3, $1 }"], "start-awk.csv", b"",
        code=1, diagnostic=True, unsupported={"B": (2, True, b"")})
    oversized = file("oversized.csv", b"x,97,row," + b"a" * 1048576 + b"\n")
    add("oversized", "oawk", FILTER, oversized, b"", code=2, diagnostic=True,
        unsupported={s: (0, False, b"row x\n") for s in "BN"})
    return inputs, cases
