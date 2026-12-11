"""Run from bootstrap via verify.sh. Only the test driver needs Python."""
import json
import re
from pathlib import Path
import subprocess
import sys

command = sys.argv[1:]


def query(source=b"", *args, error=None):
    r = subprocess.run([*command, *args], input=source, capture_output=True, timeout=12)
    assert r.returncode == (2 if error else 0) and r.stderr == b"", (r, r.stderr)
    doc = json.loads(r.stdout)
    assert doc["schema"] == "oil.index.v1" and doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error, doc
    return doc


assert query()["tokens"] == 0
source = b'// comment\nfn test_2()->bytes{"a\\"{}//"}'
doc = query(source)
assert doc["bytes"] == len(source) and doc["tokens"] == 9, doc
assert query(b'//x\n"abc\\', error="unterminated_string")["error"]["line"] == 2
assert query(b"//\0", error="nul")["error"]["byte"] == 2
assert query(b" " * 2097152)["tokens"] == 0
query(b" " * 2097153, error="source_limit")
query(b"!" * 524289, error="token_limit")
assert query(Path("oil.oil").read_bytes())["tokens"] > 10000
symbol, = doc["declarations"]
assert symbol.pop("location") == {"byte": 14, "endByte": 20, "combinedByte": 14, "line": 2, "column": 4}
assert source[symbol.pop("start"):symbol.pop("end")] == source.splitlines()[1]
assert source[symbol.pop("bodyStart")] == ord("{")
assert symbol == {
    "kind": "function", "name": "test_2", "exported": False, "parameters": [],
    "returns": "bytes", "effects": []
}
doc = query(b"""export fn ready(n:u64, good:bool) -> bool { if good { true } else { false } }
fn main()->unit needs{native, stdout, args}{ print("} fn bogus()"); }""")
first, last = doc["declarations"]
assert [(p["name"], p["type"], p["location"]["byte"]) for p in first["parameters"]] == [
    ("n", "u64", 16), ("good", "bool", 23)
]
assert first["exported"] and first["returns"] == "bool"
assert last["effects"] == ["native", "stdout", "args"]
for bad, code in [
    (b"fn foo(){", "expected_arrow"), (b"fn ()->unit{}", "expected_identifier"),
    (b"fn a(x u64)->u64{}", "expected_colon"), (b"fn x()->unit{", "unclosed_body"),
    (b"fn a()->unit{}", None), (b"fn a()->unit needs{stdout args}{}", "expected_comma")
]:
    query(bad, error=code)
# Independently recover every top-level declaration and name position from the compiler.
compiler = Path("oil.oil").read_bytes()
symbols = query(compiler)["declarations"]
matches = list(re.finditer(rb"^fn (\w+)\(", compiler, re.MULTILINE))
assert len(symbols) == len(matches) > 100
for symbol, match in zip(symbols, matches):
    pos = match.start(1)
    assert symbol["name"].encode() == match.group(1)
    assert symbol["location"] == {
        "byte": pos, "endByte": match.end(1), "combinedByte": pos,
        "line": 1 + compiler[:pos].count(b"\n"), "column": 4
    }
    assert compiler[symbol["start"]:symbol["end"]].endswith(b"}")
unusual = '// ää\r\nfn\thello()->bytes{"😄"} fn main()->unit{}'.encode()
loc = query(unusual)["declarations"][1]["location"]
assert loc["byte"] == unusual.index(b"main") and loc["column"] == unusual.splitlines()[1].index(b"main") + 1
print(f"Verified oindex on {command[-1]}")
