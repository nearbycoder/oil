"""Validate the pure Oil output. Run from bootstrap via verify.sh."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

command = sys.argv[1:]


def run(data=b"", *flags, status=0):
    r = subprocess.run([*command, *flags], input=data, capture_output=True, timeout=15)
    assert r.returncode == status and not r.stderr, (r.returncode, r.stdout[:500], r.stderr)
    return r.stdout


def docs(data=b"", *flags, status=0):
    result = json.loads(run(data, *flags, status=status))
    assert result["schema"] in ("oil.doc.v1", "oil.index.v1")
    assert result["ok"] == (status != 2)
    return result


assert docs()["functions"] == []
source = b"""fn show(x:u64)->unit needs{native, stdout}{print(x)}
export fn choose(n: u64, enabled: bool) -> u64 { if enabled { n } else { 0 } }"""
single, = docs(source)["functions"]
assert single["exported"] and single["name"] == "choose" and single["returns"] == "u64"
assert [(p["name"], p["type"]) for p in single["parameters"]] == [("n", "u64"), ("enabled", "bool")]
assert source[single["start"]:single["bodyStart"]].startswith(b"export fn choose")
assert single["end"] == len(source)
assert docs(source, "--all")["functions"][0]["effects"] == ["native", "stdout"]
assert docs(b"", "--bad", status=2)["error"]["code"] == "usage"
assert docs(b"fn wrong", status=2)["error"]["code"] == "expected_parameters"
lib = docs(b"", "lib/ascii.oil", "lib/parse.oil")
assert all(f["exported"] for f in lib["functions"])
assert [f["name"] for f in lib["functions"]][-2:] == ["parse_decimal", "parse_hex"]
assert lib["functions"][-1]["location"]["file"] == 1
assert docs(b"", "--all", "oil.oil")["matched"] > 100
print(f"Verified odoc on {command[-1]}")
