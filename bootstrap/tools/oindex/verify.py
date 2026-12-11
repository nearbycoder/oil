"""Run from bootstrap via verify.sh. Only the test driver needs Python."""
import json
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
print(f"Verified oindex on {command[-1]}")
