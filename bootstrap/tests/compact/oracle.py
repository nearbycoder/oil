"""Independent byte-level oracle for Oil compaction and diagnostic coordinates."""

import json
import re

# Mirror the compiler's lexical units. In particular, the formatter groups
# '..=' as one range marker but the compiler counts three punctuation tokens.
LEXEME = re.compile(
    rb'//[^\n]*|"(?:\\.|[^"\\])*"|[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+|->|[!=<>]=|&&|\|\||[^ \t\r\n]'
)
SCHEMA = "oil.compact.v1"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def unique(items):
    out = dict(items)
    require(len(out) == len(items), "duplicate JSON key")
    return out


def report(raw):
    require(raw.endswith(b"\n") and raw.count(b"\n") == 1, "expected one JSON line")
    return json.loads(raw, object_pairs_hook=unique)


def code(source):
    return [m for m in LEXEME.finditer(source) if not m[0].startswith(b"//")]


def verify(source, compact, raw):
    doc = report(raw)
    rows = doc.pop("tokens")
    header = dict(schema=SCHEMA, ok=True, inputBytes=len(source), outputBytes=len(compact))
    require(json.dumps(doc, sort_keys=True) == json.dumps(header, sort_keys=True), ("compact header", doc))
    require(compact.endswith(b"\n") and compact.count(b"\n") == 1 and b"\r" not in compact,
            "expected one terminal LF")
    original = code(source)
    # Keep any accidental comments in the compact text to detect slash merging.
    output = list(LEXEME.finditer(compact))
    require(isinstance(rows, list) and len(rows) == len(original) == len(output),
            ("token counts", len(original), len(output), len(rows)))
    for ordinal, (a, b, row) in enumerate(zip(original, output, rows, strict=True)):
        require(a[0] == b[0], ("token drift", ordinal, a[0][:80], b[0][:80]))
        expected = [ordinal, *a.span(), *b.span()]
        require(row == expected and all(type(x) is int for x in row), ("map", ordinal, row, expected))
    return rows


def coordinates(files, path, byte):
    # Test bundles are in the compiler's resolved order including each LF separator.
    before = list(files)[:list(files).index(path)]
    text = files[path]
    return dict(file=path, byte=byte, combinedByte=byte + sum(len(files[p]) + 1 for p in before),
                line=1 + text.count(b"\n", 0, byte), column=byte - text.rfind(b"\n", 0, byte))


def translate(files, compact, maps, issue):
    """Translate a compact diagnostic back to the corresponding original byte."""
    path, offset = issue["file"], issue["byte"]
    require(path in compact and issue == {**coordinates(compact, path, offset),
                                         "code": issue["code"], "message": issue["message"]},
            ("invalid compact diagnostic coordinates", issue))
    for ordinal, start, end, left, right in maps[path]:
        if left <= offset < right:
            byte = start + offset - left
            require(byte < end and files[path][start:end] == compact[path][left:right],
                    ("wrong original token", ordinal, path))
            return {**issue, **coordinates(files, path, byte)}
    raise ValueError(f"diagnostic at {path} byte {offset} does not point into any token")
