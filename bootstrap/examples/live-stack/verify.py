"""Capture two live Oil stacks and check their statement locations with oaddr."""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
FILES = ("main.oil", "invoice.oil")
SOURCES = ("--source", FILES[0], "--source", FILES[1])
CALLERS = [("checkout", 0, 4, "let total = subtotal(7, 6);"), ("main", 0, 9, "checkout();")]
YIELD = ("subtotal", 1, 3, "yield_cpu();")
RESUME = ("subtotal", 1, 4, "count * price")


def run(work, *args, status=0, error=b"", env=None):
    result = subprocess.run(args, cwd=work, input=b"", capture_output=True, timeout=30, env=env)
    if (result.returncode, result.stderr) != (status, error):
        raise SystemExit(f"Unexpected result for {args}: {result.returncode}\n"
                         + (result.stdout + result.stderr).decode(errors="replace"))
    if error:
        assert not result.stdout, result
    return result.stdout


def build(work, seed, target, name="invoice"):
    run(work, seed, "build", "--strict-borrows", "--must-use", "--map", name + ".map",
        "main.oil", "-o", name, "--target", target)


def pin(work, reader):
    stamp = run(work, reader, "--image", "invoice", *SOURCES, "--snapshot", "invoice.map")
    parts = [(work / name).read_bytes() for name in ("invoice", "invoice.map")]
    parts.append(b"\0".join((work / name).read_bytes() for name in FILES))
    digest = hashlib.sha256(b"".join(hashlib.sha256(p).digest() for p in parts)).hexdigest()
    assert stamp == (digest + "\n").encode()
    (work / "stamp").write_bytes(stamp)
    return digest


def check_stack(work, target, reader, stamp, name, expected, status):
    stack = name + ".stack"
    args = (reader, "--image", "invoice", *SOURCES, "--expect", stamp, "--stack", stack)
    raw = run(work, *args, "--json", "invoice.map", status=status)
    report = json.loads(raw)
    assert report["schema"] == "oil.addr.v1" and report["target"] == target
    assert report["imageChecked"] and report["snapshot"] == stamp
    assert [item["path"] for item in report["files"]] == list(FILES)
    frames = report["frames"]
    rows = (work / stack).read_text(encoding="ascii").splitlines()
    assert len(rows) == len(frames) == len(expected)
    for i, (frame, location) in enumerate(zip(frames, expected)):
        kind = "pc" if i == 0 else "return"
        assert frame["index"] == i and frame["kind"] == kind
        assert rows[i] == f'{kind} {frame["address"]}'
        pc = int(frame["lookup"], 16)
        assert pc == int(frame["address"], 16) - (kind == "return")
        if location is None:
            assert not frame["mapped"] and 0x400000 <= pc < int(frames[1]["functionStart"], 16)
            continue
        fn, file, line, token = location
        assert frame["mapped"] and frame["statement"] and frame["function"] == fn
        first = int(frame["functionStart"], 16)
        assert first <= int(frame["rangeStart"], 16) <= pc < int(frame["rangeEnd"], 16)
        assert int(frame["rangeEnd"], 16) <= int(frame["functionEnd"], 16)
        assert int(frame["offset"], 16) == pc - first
        source = (work / FILES[file]).read_bytes().splitlines(keepends=True)
        start = sum(map(len, source[:line - 1]))
        text = "    " + token
        assert source[line - 1] == (text + "\n").encode()
        assert frame["location"] == dict(fileIndex=file, line=line, column=5, byte=start + 4,
                                         textByte=start, text=text)
    (work / (name + ".json")).write_bytes(raw)
    print(f"{stack} (oaddr exit {status})")
    print(run(work, *args, "invoice.map", status=status).decode(), end="")
    return frames


def check_mismatches(work, seed, target, reader, stamp):
    # Keep all edits in a disposable copy, with the same relative source paths.
    with tempfile.TemporaryDirectory(dir=work) as folder:
        other = Path(folder)
        for name in FILES:
            shutil.copyfile(work / name, other / name)
        stack = ("--stack", work / "resume.stack", "--json")
        pinned = (*SOURCES, "--expect", stamp)
        image = (reader, "--image", work / "invoice")
        (other / "short.map").write_bytes((work / "invoice.map").read_bytes()[:-1])
        run(other, *image, *stack, *pinned, "short.map",
            status=2, error=b"oaddr: invalid or truncated map\n")

        invoice = other / "invoice.oil"
        original = invoice.read_bytes()
        invoice.write_bytes(original.replace(b"    count * price", b"      count*price"))
        build(other, seed, target, "old")
        invoice.write_bytes(original)
        assert (other / "old").read_bytes() == (work / "invoice").read_bytes()
        stale = json.loads(run(other, *image, *stack, "old.map"))
        assert stale["imageChecked"] and stale["frames"][0]["location"]["column"] == 7
        run(other, *image, *stack, *pinned, "old.map", status=2, error=b"oaddr: snapshot mismatch\n")

        main = other / "main.oil"
        main.write_bytes(main.read_bytes().replace(b"7, 6", b"7, 8"))
        build(other, seed, target, "different")
        run(other, reader, "--image", "different", *stack, work / "invoice.map",
            status=2, error=b"oaddr: image does not match map\n")
        run(other, *image, *stack, *pinned, work / "invoice.map",
            status=2, error=b"oaddr: snapshot mismatch\n")
    print("Rejected a truncated map, a stale map with identical code, a wrong image and edited source.")


def check_guest(work, seed, target, reader, emulator):
    # This is an execution history, so every address is a PC, never a saved return.
    with tempfile.TemporaryDirectory(dir=work) as folder:
        guest = Path(folder)
        for name in FILES:
            shutil.copyfile(work / name, guest / name)
        build(guest, seed, target)
        stamp = pin(guest, reader)
        output = run(guest, emulator, "-one-insn-per-tb", "-d", "exec,nochain", "-D", "exec.log",
                     "./invoice")
        assert output == b"42\npaid\n"
        log = (guest / "exec.log").read_bytes()
        pcs = [hex(int(pc, 16)) for pc in re.findall(rb"\[[^/\n]+/([0-9a-f]+)/", log)]
        assert pcs and len(pcs) == log.count(b"Trace ")
        raw = run(guest, reader, "--image", "invoice", *SOURCES, "--expect", stamp,
                  "--json", "invoice.map", *pcs, status=1)
        report = json.loads(raw)
        assert report["target"] == target and report["imageChecked"] and report["snapshot"] == stamp
        frames = report["frames"]
        assert [f["address"] for f in frames] == pcs and not frames[0]["mapped"]
        statements = [f["location"]["text"].strip() for f in frames if f.get("statement")]
        assert [text for text, _ in itertools.groupby(statements)] == [
            "checkout();", "let total = subtotal(7, 6);", "yield_cpu();", "count * price",
            "let total = subtotal(7, 6);", "print(total)", 'print("paid")']
        print(f"{target} verified {len(pcs)} executed guest PCs in order.")


def verify(work, target):
    seed = BOOT / "seeds" / f"oil-{target}"
    reader = work / "oaddr"
    run(work, BOOT / "tools/oaddr/build.sh", reader, target, env=dict(os.environ, OIL_SEED=str(seed)))
    for name in FILES:
        shutil.copyfile(HERE / name, work / name)
    build(work, seed, target)
    stamp = pin(work, reader)
    log = run(work, "gdb", "-nx", "-q", "-batch", "-iex", "set auto-load off",
              "-x", HERE / "capture.gdb", env=dict(os.environ, DEBUGINFOD_URLS="", LC_ALL="C"))
    (work / "gdb.log").write_bytes(log)
    assert b"42\npaid\n" in log and log.endswith(b"invoice exit 0\n"), log
    before = check_stack(work, target, reader, stamp, "yield", [None, YIELD, *CALLERS], 1)
    after = check_stack(work, target, reader, stamp, "resume", [RESUME, *CALLERS], 0)
    assert before[1]["address"] == before[1]["rangeEnd"] == after[0]["address"]
    assert after[0]["address"] == after[0]["rangeStart"]
    assert before[2:] == [dict(frame, index=i) for i, frame in enumerate(after[1:], 2)]
    check_mismatches(work, seed, target, reader, stamp)
    guest, key = (("linux-arm64", "QEMU_AARCH64") if target == "linux-x64"
                  else ("linux-x64", "QEMU_X86_64"))
    if os.getenv(key):
        check_guest(work, seed, guest, reader, os.environ[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="retain the native build and captures in a new directory")
    out = parser.parse_args().out
    target = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not target or not shutil.which("gdb"):
        parser.error("need native Linux x64 or ARM64 with GNU GDB on PATH")
    if not __debug__:
        parser.error("run without -O to enable verification")
    if out:
        try:
            out.mkdir(mode=0o700)
        except FileExistsError:
            parser.error(f"--out requires a new directory: {out}")
        verify(out.resolve(), target)
    else:
        with tempfile.TemporaryDirectory() as folder:
            verify(Path(folder).resolve(), target)


if __name__ == "__main__":
    main()
