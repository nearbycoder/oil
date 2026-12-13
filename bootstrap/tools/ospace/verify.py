"""Verify the public layout pass and run its lowered examples on the native host."""
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import tempfile


HERE = Path("bootstrap/tools/ospace")
TOOL = HERE / "ospace"
EXAMPLES = HERE / "examples"
HOST, GUEST, EMULATOR = {
    ("Linux", "x86_64"): ("linux-x64", "linux-arm64", "QEMU_AARCH64"),
    ("Linux", "aarch64"): ("linux-arm64", "linux-x64", "QEMU_X86_64"),
}[platform.system(), platform.machine()]
OIL = Path(os.environ.get("OSPACE_OIL", "bootstrap/seeds/oil-" + HOST))
CHECK = [OIL, "check", "--json", "--all", "--checked"]


def run(*command, status=0):
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    assert result.returncode == status, (command, result)
    if status == 0:
        assert result.stderr == b"", (command, result.stderr)
    return result


def execute(work, name, *sources):
    assert json.loads(run(*CHECK, *sources).stdout)["ok"]
    for target in (HOST, GUEST):
        output = work / (name + "-" + target)
        run(OIL, "build", "--checked", *sources, "-o", output, "--target", target)
        if target == HOST:
            assert run(output).stdout == b"42\n"
        elif os.environ.get(EMULATOR):
            assert run(os.environ[EMULATOR], output).stdout == b"42\n"


def examples(work):
    original = EXAMPLES / "borrow.oil"
    lowered = work / "borrow.oil"
    lowered.write_bytes(run(TOOL, original).stdout)
    assert b"const COUNT: u64 = 1;" in lowered.read_bytes()
    assert run(TOOL, lowered).stdout == lowered.read_bytes()
    execute(work, "borrow", lowered)
    # The generated addresses are visible to the native loan checker.
    bad = work / "overlap.oil"
    bad.write_bytes(lowered.read_bytes().replace(b"put_cell(COUNT,", b"put_cell(0,"))
    problem = json.loads(run(*CHECK, bad, status=2).stdout)
    assert "overlaps borrowed slice" in problem["diagnostics"][0]["message"]

    inputs = [EXAMPLES / name for name in ("packet.oil", "main.oil")]
    layouts = []
    for attempt in ("first", "second"):
        path = work / attempt
        report = path / "map.json"
        assert not run(TOOL, "--map", report, "--out-dir", path, *inputs).stdout
        layouts.append(report.read_bytes())
    assert layouts[0] == layouts[1]
    plan = json.loads(layouts[0])
    assert plan["schema"] == "oil.workspace.v1" and plan["cellBytes"] == 8
    assert plan["workspaceBytes"] == 33554432
    assert plan["usedBytes"] == 115 and plan["highWaterBytes"] == 120
    rows = plan["allocations"]
    assert [(r["name"], r["file"], r["start"], r["startByte"], r["endByte"]) for r in rows] == [
        ("PACKET", 0, 8, 8, 11), ("DECODED", 0, 16, 16, 24),
        ("STATUS", 1, 0, 0, 8), ("STORAGE", 1, 3, 24, 120)]
    for src, row in zip(inputs, plan["files"]):
        assert row == dict(path=str(src), sha256=hashlib.sha256(src.read_bytes()).hexdigest())
        assert (work / "first" / src.name).read_bytes() == (work / "second" / src.name).read_bytes()
    for row in rows:
        assert inputs[row["file"]].read_bytes()[row["byte"]:].startswith(b"workspace ")
    execute(work, "packet", "bootstrap/lib/codec/common.oil", "bootstrap/lib/codec/wire.oil",
            "bootstrap/lib/arena/arena.oil", "bootstrap/lib/arena/buffer.oil",
            work / "first/packet.oil", work / "first/main.oil")


def syntax(work):
    path = work / "syntax.oil"
    path.write_bytes(b'// workspace X: cells(3);\r\nfn workspace() -> bytes {\r\n'
                     b'    "\\"; workspace WRONG: bytes(0); // text"\r\n}')
    assert run(TOOL, path).stdout == path.read_bytes()
    driver = Path("bootstrap/oil.oil")
    assert run(TOOL, driver).stdout == driver.read_bytes()

    path.write_bytes(b"const K: u64[1..=10] = 2 + 2 * 3;\r\n"
                     b"workspace P: bytes(K / 2 - 1) // packet\r\n align(4);\r\n"
                     b"workspace C: cells(P_SIZE * (7 % 4) + (6 & 3 ^ 1 | 4));\r\n"
                     b"workspace LAST: bytes(1) at(33554431);\r\n"
                     b"fn main() -> unit needs { stdout } { print(P_SIZE + C_SIZE + 23) }\r\n")
    data = run(TOOL, path).stdout
    assert b"const C: u64 = 1; const C_SIZE: u64 = 16;" in data
    assert b"// packet\r\n" in data and data.count(b"\r\n") == 6
    path.write_bytes(data)
    execute(work, "syntax", path)
    path.write_bytes(b"workspace ALL: cells(4194304);")
    assert b"const ALL_SIZE: u64 = 4194304;" in run(TOOL, path).stdout
    # A callback hides the builtin of the same name only in its function.
    path.write_bytes(b"workspace VALUE: bytes(1) at(42);\n"
                     b"fn id(x: u64) -> u64 { x }\n"
                     b"fn use_callback(cell: fn(u64) -> u64) -> u64 { cell(VALUE) }\n"
                     b"fn main() -> unit needs { stdout } { print(use_callback(id)) }\n")
    path.write_bytes(run(TOOL, path).stdout)
    execute(work, "callback", path)

    first, second = work / "packet.oil", work / "main.oil"
    first.write_bytes(b"workspace PACKET: bytes(3);\n"
                      b"private fn offset() -> u64 { PACKET }\n"
                      b"fn packet_start() -> u64 { offset() }\n")
    second.write_bytes(b"use packet;\nworkspace COPY: cells(2 * PACKET_SIZE);\n"
                       b"private fn offset() -> u64 { COPY }\n"
                       b"fn main() -> unit needs { stdout } {\n"
                       b"    if packet_start() == 0 && offset() == 1 { print(COPY_SIZE * 7) }\n}\n")
    run(TOOL, "--out-dir", work / "siblings", first, second)
    execute(work, "import", work / "siblings/main.oil")


def placement(work):
    # A byte occupancy table gives an independent first-fit oracle.
    rng = random.Random(3)
    rows = []
    busy = bytearray(16384)
    for i in range(100):
        width = rng.choice((1, 8))
        size = rng.randint(1, 12)
        alignment = width << rng.randrange(4)
        fixed = i % 9 == 0
        start = 64 * i if fixed else None
        if fixed:
            busy[start:start+size*width] = bytes([1]) * (size*width)
        rows.append((width, size, alignment, start))
    path, report = work / "many.oil", work / "many.json"
    with path.open("w") as source:
        for i, (width, size, alignment, start) in enumerate(rows):
            unit = "cells" if width == 8 else "bytes"
            at = f" at({start//width})" if start is not None else ""
            print(f"workspace A{i}: {unit}({size}){at} align({alignment});", file=source)
    run(TOOL, "--map", report, path)
    observed = json.loads(report.read_bytes())["allocations"]
    assert len(observed) == len(rows)
    for actual, (width, size, alignment, start) in zip(observed, rows):
        length = width * size
        assert actual["fixed"] == (start is not None)
        if start is None:
            start = next(i for i in range(0, len(busy), alignment) if not any(busy[i:i+length]))
            busy[start:start+length] = bytes([1]) * length
        assert actual["startByte"] == start and actual["endByte"] == start + length
        assert actual["alignmentBytes"] == alignment and actual["start"] == start // width


def rejections(work):
    path, report = work / "reject.oil", work / "reject.json"
    for body, message in [
        ("A: bits(1);", "expected bytes or cells"),
        ("A: cells(0);", "positive size"),
        ("A: bytes(33554433);", "exceeds"),
        ("A: cells(1) at(4194304);", "exceeds"),
        ("A: cells(1) align(4);", "alignment"),
        ("A: bytes(5) align(3);", "alignment"),
        ("A: bytes(1) align(16) at(8);", "misaligned"),
        ("A: bytes(1) at(0) at(2);", "duplicate at"),
        ("A: bytes(1)", "expected ';'"),
        ("A: cells(1); const A_SIZE: u64 = 2;", "duplicate"),
        ("A: cells(1); workspace A_SIZE: bytes(1);", "duplicate"),
        ("A: bytes(1); workspace B: cells(A);", "earlier size constant"),
        ("A: bytes(18446744073709551616);", "exceeds u64"),
        ("A: bytes((18446744073709551615 + 1) / 2);", "outside u64"),
        ("A: cells(0 - 1 + 2);", "outside u64"),
        ("A: cells(3 / 0);", "division by zero"),
        ("A: cells(2) at(1); workspace B: bytes(2) at(7);", "overlaps"),
        ("A: bytes(33554432); workspace B: cells(1);", "cannot fit"),
        ("A: bytes(3); fn f() { put_cell((A), 3) }", "expects cells"),
        ("A: cells(3); fn f() { packed_slice(A, 1) }", "expects bytes"),
        ("A: cells(3); fn f() { packed_read(0, A_SIZE) }", "count in bytes"),
        ("A: bytes(4); fn f() { packed_word(A) }", "exceeds A"),
        ("A: bytes(1); fn f() { packed_copy(0, A, 2) }", "exceeds A"),
        ("A: bytes(2); fn f() { packed_slice(A, A_SIZE + 1) }", "exceeds A"),
        ("A: bytes(1); fn f(cell: fn(u64)->u64){cell(A)} fn g(){cell(A)}", "expects cells"),
    ]:
        path.write_text("// λ\nworkspace " + body, encoding="utf-8")
        result = run(TOOL, "--map", report, path, status=1)
        assert not result.stdout and not report.exists()
        assert f"{path}:2:".encode() in result.stderr and message.encode() in result.stderr, result

    other, out = work / "other.oil", work / "new"
    path.write_text("workspace A: bytes(1) at(7);")
    other.write_text("workspace B: cells(1) at(0);")
    assert b"overlaps" in run(TOOL, "--out-dir", out, path, other, status=1).stderr
    assert not out.exists()
    report.write_bytes(b"keep")
    run(TOOL, "--map", report, "--out-dir", out, path, status=1)
    assert report.read_bytes() == b"keep" and not out.exists()
    run(TOOL, "--out-dir", work, path, status=1)
    run(TOOL, "--out-dir", out, path, path, status=2)
    run(TOOL, path, other, status=2)


with tempfile.TemporaryDirectory() as tmp:
    print(f"{OIL} sha256={hashlib.sha256(OIL.read_bytes()).hexdigest()} --checked")
    for test in (examples, syntax, placement, rejections):
        test(Path(tmp))
    ran = f"{HOST} and {GUEST}" if os.environ.get(EMULATOR) else HOST
    print(f"ospace verified layout, diagnostics and programs. Built both Linux targets, ran {ran}.")
