"""Run test_context.py CONTEXT [OINDEX [EMULATOR]] from any directory."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile


bootstrap = Path(__file__).resolve().parents[2]
project = bootstrap / "examples/project"
frames = bootstrap / "examples/frames"
stock_files = [project / name for name in ("vendor/stock/order.oil", "src/receipt.oil", "src/main.oil")]
frame_files = [frames / "src/protocol.oil", frames / "src/main.oil"]


def run(*args, error=None):
    result = subprocess.run([*sys.argv[3:], *args], capture_output=True, timeout=10)
    assert result.returncode == (2 if error else 0) and not result.stderr, result
    doc = json.loads(result.stdout)
    assert doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error, doc
    return doc, len(result.stdout)


def query(mode, root, paths):
    args = ["--" + mode, root, *paths]
    doc, size = run(sys.argv[1], *args)
    assert (doc["schema"], doc["mode"], doc["root"]) == ("oil.context.v1", mode, root)
    assert doc["files"] == list(map(str, paths))
    rows = doc["declarations"]
    assert doc["matched"] == len(rows) == doc["total"] - doc["omitted"]
    files = [path.read_bytes() for path in paths]
    for row in rows:
        data = files[row["file"]]
        assert 0 <= row["start"] < row["end"] <= len(data)
        span = data[row["start"]:row["end"]]
        assert row["name"].encode() in span and row["name"] in row["signature"]
        if row["distance"] == 0:
            assert row["name"] == root
            length = len(span) - row.get("sourceOmittedBytes", 0)
            assert row["source"] == span[:length].decode("utf-8", "replace")
        else:
            assert "source" not in row and "sourceOmittedBytes" not in row
    if len(sys.argv) > 2:
        full, full_size = run(sys.argv[2], "--calls", *args)
        assert size < full_size, (mode, root, size, full_size)
        assert doc["total"] == full["total"] and doc["matched"] == full["matched"]
        assert len(rows) == len(full["declarations"])
        for row, ref in zip(rows, full["declarations"]):
            for key in ("id", "kind", "name", "distance"):
                assert row[key] == ref[key], (key, row, ref)
            assert row["effects"] == ref.get("effects", [])
            assert row["file"] == ref["location"]["file"]
            base = full["files"][row["file"]]["start"]
            assert (row["start"], row["end"]) == (ref["start"] - base, ref["end"] - base)
    return doc, {row["name"]: row for row in rows}


def main():
    doc, rows = query("impact", "order", stock_files)
    assert (doc["total"], doc["matched"], doc["omitted"]) == (8, 5, 3)
    assert doc["tests"] == ["test_exact_stock", "test_shortfall", "test_remaining"]
    assert set(rows) == {"order", "main", *doc["tests"]}
    assert rows["order"]["signature"] == "fn order(stock: u64, requested: u64) -> Order"
    assert rows["main"]["effects"] == ["stdout"] and rows["main"]["file"] == 2

    doc, rows = query("deps", "decode", frame_files)
    assert set(rows) == {"Header", "FrameError", "validate", "octet", "decode"}
    assert not doc["tests"]
    assert rows["Header"]["signature"] == "record Header(channel: u64[1..=15], size: u64[0..=255]);"
    assert rows["FrameError"]["kind"] == "enum" and "MissingByte(u64)" in rows["FrameError"]["signature"]
    assert rows["decode"]["signature"] == "fn decode(borrow frame: slice) -> result<Header, FrameError>"
    assert rows["decode"]["effects"] == ["native"]
    doc, rows = query("impact", "validate", frame_files)
    assert rows["main"]["distance"] == 2
    assert doc["tests"] == ["test_empty_payload", "test_maximum_payload", "test_wrong_length"]

    missing, _ = run(sys.argv[1], "--impact", "absent", *stock_files, error="missing_root")
    assert missing["schema"] == "oil.context.v1" and missing["error"]["name"] == "absent"

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'café "quoted"\\\t\n.oil'
        path.write_bytes(
            '// 😀é\r\nfn choose<T>(a: T, // "in signature"\r\n\tb: T) -> T {\r\n'
            '\t// 😀 "\\ \x01\r\n\tlet s = "a\\"b\\\\c\\n"; a\r\n}\r\n'
            'fn test_args(x: bool) -> bool { choose(x, false) }\n'
            'fn test_effect() -> bool needs { stdout } { choose(true, false) }\n'
            'fn test_ok() -> bool { choose(true, false) }'.encode()
        )
        doc, rows = query("impact", "choose", [path])
        assert doc["tests"] == ["test_ok"]
        assert rows["choose"]["signature"] == "fn choose<T>(a: T, b: T) -> T"
        path.write_bytes(b"fn f()->unit { // \xff\n}")
        row = run(sys.argv[1], "--deps", "f", path)[0]["declarations"][0]
        assert row["source"] == "fn f()->unit { // \ufffd\n}"

        # A cut in the middle of a four-byte scalar must omit the whole scalar.
        prefix = b"fn large()->unit { // "
        for n in range(4093, 4097):
            path.write_bytes(prefix.ljust(n) + "😀".encode() + b"x" * 65536 + b"\n}")
            large, _ = run(sys.argv[1], "--deps", "large", path)
            row, = large["declarations"]
            assert row["source"].encode() == prefix.ljust(n)
            assert row["sourceOmittedBytes"] == path.stat().st_size - n
            assert row["end"] == path.stat().st_size

        other = Path(tmp) / "other.oil"
        path.write_bytes(b"fn split()->unit {")
        other.write_bytes(b"}")
        run(sys.argv[1], "--deps", "split", path, other, error="cross_file_declaration")

    # Compare a large transitive closure as well as the small project fixtures.
    doc, rows = query("impact", "emit", [bootstrap / "oil.oil"])
    assert doc["omitted"] and len(rows) > 30
    print("oagent context tests passed")


if __name__ == "__main__":
    main()
