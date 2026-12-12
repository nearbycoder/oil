"""Run labelled examples and check diagnostics against original source bytes."""
import json
import subprocess
import sys
from pathlib import Path


def check(source, expected, args=()):
    records = []
    for command in COMMANDS:
        result = subprocess.run([*command, *args], input=source, capture_output=True, timeout=10)
        assert (result.returncode, result.stderr) == (int(bool(expected)), b""), result
        records.append(result.stdout)
    assert records[0] == records[-1]
    doc = json.loads(records[0])
    assert (doc["ok"], doc["schema"], doc["count"]) == (True, "oil.lint.v1", len(expected)), doc
    sources = [source] if doc["files"][0]["path"] is None else [
        Path(row["path"]).read_bytes() for row in doc["files"]]
    found = []
    for diag in doc["diagnostics"]:
        file, pos = diag["file"], diag["byte"]
        data = sources[file]
        assert diag["combinedByte"] == doc["files"][file]["start"] + pos
        assert diag["line"] == data.count(b"\n", 0, pos) + 1
        assert diag["column"] == pos - data.rfind(b"\n", 0, pos)
        found.append((diag["code"], data[pos:diag["endByte"]]))
    assert found == expected, (found, expected, source[:300])
    return doc


def fixtures(work):
    check(b"", [])
    check(b'fn f()->unit{// for i in range(0) {}\nlet x="range(0)";for n in range(1){}}', [])
    check(b'fn f()->unit{ for row in range(00){} }', [("empty-range", b"00")])
    a, b = work / "q α.oil", work / 'test".oil'
    a.write_bytes(b"// header\nfn f()->unit{}")
    b.write_bytes(b'// \xff\nfn sum()->u64{fold i in range(0) with n=0{n}}')
    doc = check(b"", [("empty-range", b"0")], ("--", a, b))
    assert doc["files"][1]["start"] == a.stat().st_size + 1
    assert doc["diagnostics"][0]["file"] == 1


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    COMMANDS = [[sys.argv[2]]]
    if sys.argv[3]:
        COMMANDS.append(sys.argv[3:5])
    fixtures(folder)
    print("Verified olint examples and source spans on", len(COMMANDS), "architectures")
