"""Independent map decoder and end-to-end checks, run by verify.sh."""
from bisect import bisect_right
from pathlib import Path
from struct import pack, unpack_from
import json
import os
import subprocess
import sys

sys.path.insert(0, "tests/targets")
from check_elf import check_elf
from verify_breaks import imported_batch, large_batch, pinned, reject_breaks, verify_breaks
from verify_iteration import ITERATION, verify_iteration
from verify_stack import (ARRAY_GET, BINARY32_OUTPUT, CALL_SOURCE, OPTION_OUTPUT, OPTION_PATHS, PRIVATE_PATHS,
                          SET_OUTPUT, array_set_fixtures, binary32_sources, call_target, fingerprint, frame_limit,
                          invalid_requests, mac_frames, snapshot, source_options, verify_array_get, verify_array_set,
                          verify_binary32, verify_frames, verify_neighbors, verify_options, verify_private)
from verify_wide import layout_fixture, verify_layouts

tmp = Path(sys.argv[1])
host, other, emulator = sys.argv[2:]
runners = {host: []}
if emulator:
    runners[other] = [emulator]
compiler = tmp / f"oil-{host}"
seed = Path("seeds") / f"oil-{host}"
BASE = 0x400000
MASK = (1 << 64) - 1


def run(*args, status=0, data=b"", diagnostic=None, **kwargs):
    p = subprocess.run(args, input=data, capture_output=True, timeout=60, **kwargs)
    assert p.returncode == status, (args[:12], p.returncode, p.stderr[:512], p.stdout[:256])
    if status == 2:
        assert not p.stdout, (args[:12], p.stdout[:256])
        if diagnostic is not None:
            assert p.stderr == diagnostic, (args[:12], p.stderr)
    else:
        assert not p.stderr, (args[:12], p.stderr)
    return p.stdout


def query(*args, status=0, data=b"", diagnostic=None):
    results = [run(*runner, tmp / f"oaddr-{arch}", *args, status=status, data=data, diagnostic=diagnostic)
               for arch, runner in runners.items()]
    assert results[0] == results[-1]
    return results[0]


def build(tag, target, *sources, compare_seed=True):
    """Compare mapped vs ordinary vs seed images, then both compiler CPUs."""
    exe = tmp / f"{tag}-{target}"
    side = exe.with_suffix(".map")
    opts = ["--target", target]
    run(compiler, "build", "--map", side, *sources, "-o", exe, *opts)
    image = exe.read_bytes()
    check_elf(image, target)
    builds = [(compiler, ".plain")]
    if compare_seed:
        builds.append((seed, ".base"))
    for cc, suffix in builds:
        output = exe.with_suffix(suffix)
        run(cc, "build", *sources, "-o", output, *opts)
        assert image == output.read_bytes()
    if emulator:
        guest = exe.with_suffix(".guest")
        second = exe.with_suffix(".second")
        run(emulator, tmp / f"oil-{other}", "build", "--map", second, *sources, "-o", guest, *opts)
        assert image == guest.read_bytes() and side.read_bytes() == second.read_bytes()
    return exe, side


def escape(path):
    return "".join(chr(c) if 32 <= c <= 126 and c != 92 else f"\\x{c:02x}"
                   for c in os.fsencode(path))


def decode(target, exe, side, paths):
    image, raw = exe.read_bytes(), side.read_bytes()
    parts = [path.read_bytes() for path in paths]
    src = b"\0".join(parts)
    magic, machine, length, digest, size, files, funcs, points = unpack_from("<8s7Q", raw)
    assert magic == b"oil.map1" and machine == unpack_from("<H", image, 18)[0]
    assert (length, size, files) == (len(image), len(src), len(paths))
    assert fingerprint(image) == digest
    p, start = 64, 0
    starts = []
    for path, part in zip(paths, parts):
        starts.append(start)
        end, n = unpack_from("<QQ", raw, p)
        p += 16
        assert end == start + len(part) and raw[p:p+n] == os.fsencode(path)
        start, p = end + 1, p + n

    def where(off):
        i = bisect_right(starts, off) - 1
        line = 1 + src.count(b"\n", starts[i], off)
        column = off - max(starts[i] - 1, src.rfind(b"\n", starts[i], off))
        return f"{escape(paths[i])}:{line}:{column}"

    symbols = []
    for _ in range(funcs):
        pc, off, n = unpack_from("<QQQ", raw, p)
        p += 24
        name = raw[p:p+n]
        assert src[off:off+n] == name
        symbols.append((pc, name.decode("ascii"), off))
        p += n
    marks = [unpack_from("<II", raw, p + 8*i) for i in range(points)]
    p += 8 * points
    bits = bytearray(8 * ((size + 63) // 64))
    for off, c in enumerate(src):
        if c == 10:
            bits[off // 8] |= 1 << (off % 8)
    assert bits == raw[p:]
    # Every symbol must start and end in actual function code.
    arm = target == "linux-arm64"
    prologue = bytes.fromhex("fd7bbfa9fd030091ff0310d1" if arm else "554889e54881ec00020000")
    epilogue = bytes.fromhex("bf030091fd7bc1a8c0035fd6" if arm else "c9c3")
    functions, lines = [], []
    j = 0
    for i, (pc, name, off) in enumerate(symbols):
        end = symbols[i+1][0] if i+1 < funcs else BASE + length
        assert image.startswith(prologue, pc - BASE)
        assert image[:end-BASE].endswith(epilogue)
        functions.append((pc, end, name, where(off)))
        while j < points and marks[j][0] < end:
            at, source = marks[j]
            assert pc < at and (not arm or at % 4 == 0)
            lines.append((pc, at, name, where(off)))
            pc, off = at, source
            j += 1
        lines.append((pc, end, name, where(off)))
    assert j == points
    for mode, rows in [("--functions", functions), ("--lines", lines)]:
        expected = "".join(f"{a:#x}\t{b:#x}\t{name}\t{loc}\n" for a, b, name, loc in rows)
        assert query(mode, "--image", exe, side) == expected.encode(), (exe.name, mode)
    return functions, lines


def boundaries(side, functions, lines):
    starts = [pc for pc, *_ in functions]
    addresses, expected = [], []
    for begin, end, name, loc in lines:
        start = starts[bisect_right(starts, begin) - 1]
        for pc in (begin, end - 1):
            addresses.append(str(pc) if pc == begin else hex(pc).upper())
            expected.append(f"{pc:#x}\t{name}+{pc-start:#x}\t{loc}\n")
    assert query(side, *addresses) == "".join(expected).encode()
    for pc in (0, BASE, BASE + 176, lines[0][0] - 1, lines[-1][1], MASK):
        # A miss must neither suppress later answers nor borrow a neighboring row.
        assert query(side, str(pc), addresses[0], status=1) == (
            f"{pc:#x}\t??\t??:0:0\n" + expected[0]).encode()


def source(name, data):
    path = tmp / name
    path.write_bytes(data)
    return path


def reject_bad_maps(exe, side):
    raw = side.read_bytes()
    f = 80 + unpack_from("<Q", raw, 72)[0]
    m = f + 24 + len("main")
    broken = tmp / "corrupt.map"
    for data in (b"", raw[:63], raw[:f-1], raw[:m-1], raw[:-1], raw + b"!"):
        broken.write_bytes(data)
        query("--lines", broken, status=2)
    for offset, value in [(0, 0), (8, 7), (16, 0), (32, 4194305), (40, 2049), (48, 16385),
                          (56, MASK), (64, MASK), (72, MASK), (f, BASE), (f+8, MASK),
                          (f+16, MASK), (m, BASE), (m+8, unpack_from("<Q", raw, m)[0])]:
        broken.write_bytes(raw[:offset] + pack("<Q", value) + raw[offset+8:])
        query("--functions", broken, status=2)
    image = exe.read_bytes()
    for data in (image[:-1], image + b"x", image[:-1] + bytes([image[-1] ^ 1])):
        broken.write_bytes(data)
        query("--image", broken, "--lines", side, status=2)
    for bad in ("", "-1", "0x", "0xg", "junk", "1.0", "0x10000000000000000", str(MASK+1)):
        query(side, "0", bad, status=2)
    for opts in ((), (side,), ("--lines", side, "0"), ("--functions", "--lines", side),
                 ("--image",), ("--bad", side), (tmp / "missing", "0")):
        query(*opts, status=2)


# A retry after already emitting code in main must discard its first set
# of rows. The import is physically last in the input but first in code.
dep = source("dependency.oil", b"""// imported
record Pair(left: u64, right: u64);
fn base() -> u64 {
    let p = Pair(8, 3);
    Pair(left: 20, ..p).left
}""")
app = source("app.oil", """use dependency;
fn idle() -> unit {}
fn main() -> unit needs { stdout } {
    let label = "λ"; write(label);
    print(answer())
}
fn answer() -> u64 {
    let a = base();
    if a > 0 {
        wrap_add(a, 22)
    } else {
        0
    }
}
""".encode())
# Empty files, a function split across inputs, unusual path bytes, CRLF
# and LFs on either side of the 64-byte index boundary.
empty = source("empty.oil", b"")
first = source("part 1.oil", b"//" + b"x"*61 + b"\n\nfn main()->unit needs { stdout } {")
last = source("part:\t2\n\\λ.oil", b"\tprint(1);\r\n" + b" "*130 + b"print(2) }")
blank = source("blank.oil", b"fn main()->unit{}")
simple = source("simple.oil", b"fn main()->unit needs{stdout}{print(1);print(2)}")
calls = source("calls.oil", CALL_SOURCE)
sets = array_set_fixtures(tmp)
layouts, layout_output = layout_fixture(tmp)
binary32, native = binary32_sources(tmp)
for target in [host, other]:
    for tag, flags in [("private", []), ("private-reachable", ["--reachable"])]:
        exe, side = build(tag, target, *flags, PRIVATE_PATHS[0])
        if target in runners:
            assert run(*runners[target], exe) == b"21\n22\n11\n12\n"
        rows = decode(target, exe, side, PRIVATE_PATHS)
        boundaries(side, *rows)
        verify_private(query, target, exe, side, rows)
        verify_breaks(query, exe, side, PRIVATE_PATHS, rows, escape)
    print(f"{target} verified same-named private functions in ordinary and reachable builds")
    exe, side = build("generic-options", target, "--must-use", "--strict-borrows", OPTION_PATHS[0],
                      compare_seed=False)
    if target in runners:
        assert run(*runners[target], exe) == OPTION_OUTPUT
    verify_options(query, target, exe, side, decode(target, exe, side, OPTION_PATHS))
    exe, side = build("layouts", target, "--must-use", "--strict-borrows", layouts)
    if target in runners:
        assert run(*runners[target], exe) == layout_output
    verify_layouts(query, target, exe, side, layouts, decode(target, exe, side, [layouts]))
    exe, side = build("binary32", target, "--must-use", "--strict-borrows", *binary32, compare_seed=False)
    if target in runners:
        assert run(*runners[target], exe) == BINARY32_OUTPUT
    verify_binary32(query, target, exe, side, binary32, decode(target, exe, side, binary32), native)
    exe, side = build("calls", target, calls)
    verify_neighbors(query, target, exe, side, calls, decode(target, exe, side, [calls]))
    exe, side = build("array-get", target, ARRAY_GET, compare_seed=False)
    if target in runners:
        assert run(*runners[target], exe) == b"42\n7\n"
    verify_array_get(query, target, exe, side, decode(target, exe, side, [ARRAY_GET]))
    exe, side = build("iteration", target, "--checked", ITERATION)
    if target in runners:
        assert run(*runners[target], exe) == b"255\n" + b"12\n7\n00\n1-\n195\n169\n255\n0\n"*3 + b"42\n"
    rows = decode(target, exe, side, [ITERATION])
    verify_iteration(query, target, exe, side, rows)
    verify_breaks(query, exe, side, [ITERATION], rows, escape)
    for path in sets:
        exe, side = build(path.stem, target, "--must-use", "--strict-borrows", path, compare_seed=False)
        if target in runners:
            assert run(*runners[target], exe) == SET_OUTPUT
        verify_array_set(query, target, exe, side, path, decode(target, exe, side, [path]))
    exe, side = build("app", target, app)
    if target in runners:
        assert run(*runners[target], exe) == "λ42\n".encode()
    functions, rows = decode(target, exe, side, [app, dep])
    boundaries(side, functions, rows)
    assert [r[2] for r in functions] == ["base", "idle", "answer", "main"]
    assert [r[3].rsplit(":", 2)[1:] for r in rows] == [
        ["3", "4"], ["4", "5"], ["5", "5"], ["2", "4"], ["7", "4"], ["8", "5"],
        ["9", "5"], ["10", "9"], ["12", "9"], ["3", "4"], ["4", "5"], ["4", "23"], ["5", "5"]]
    assert call_target(target, exe.read_bytes(), rows[5][0]) == functions[0][0]
    assert call_target(target, exe.read_bytes(), rows[-1][0]) == functions[2][0]
    # Start in the imported function and unwind through the two decoded
    # direct calls. Tag only the saved PCs, using the actual instruction widths.
    width = 5 if target == "linux-x64" else 4
    stack = f"pc {rows[1][0]}\nreturn {rows[5][0]+width}\nreturn {rows[-1][0]+width}\n"
    trace = json.loads(query("--stack", "-", "--json", "--image", exe, side, data=stack.encode()))
    assert [(f["function"], f["location"]["fileIndex"], f["location"]["line"])
            for f in trace["frames"]] == [("base", 1, 4), ("answer", 0, 8), ("main", 0, 5)]
    verify_frames(query, target, exe, side, [app, dep], (functions, rows), escape)
    verify_breaks(query, exe, side, [app, dep], (functions, rows), escape)
    reject_breaks(query, run, compiler, target, exe, side, [app, dep], (functions, rows))
    invalid_requests(query, exe, side, [app, dep], (functions, rows))
    if target == host:
        frame_limit(query, exe, side, (functions, rows))
    for tag, files in [("parts", [empty, first, empty, last, empty]),
                       ("empty", [blank]), ("two", [simple])]:
        exe, side = build(tag, target, *files)
        functions, rows = decode(target, exe, side, files)
        boundaries(side, functions, rows)
        verify_frames(query, target, exe, side, files, (functions, rows), escape)
        verify_breaks(query, exe, side, files, (functions, rows), escape)
    reject_bad_maps(exe, side)
    # Exercise statements inside a generic update and guarded match arms.
    for feature, fixture in (("generic-records", "updates"), ("match-guards", "order")):
        path = Path("tests") / feature / "pass" / f"{fixture}.oil"
        exe, side = build(feature, target, path)
        functions, rows = decode(target, exe, side, [path])
        boundaries(side, functions, rows)
    exe, side = build("self", target, Path("oil.oil"))
    assert exe.read_bytes() == (tmp / f"oil-{target}").read_bytes()
    functions, rows = decode(target, exe, side, [Path("oil.oil")])
    # Query the first and last real compiler statements, in reverse.
    entries = {pc for pc, *_ in functions}
    statements = [r for r in rows if r[0] not in entries]
    ends = [statements[-1], statements[0]]
    opts = pinned(exe, side, [Path("oil.oil")])
    pcs = query(*opts, "--break", "oil.oil", ends[0][3].split(":", 1)[1],
                "--break", "oil.oil", ends[1][3].split(":", 1)[1], side)
    assert [int(line.split()[0], 16) for line in pcs.splitlines()] == [r[0] for r in ends]
    query("--image", exe, "--neighbors", "--json", side, *(hex(r[0]) for r in ends))
    print(f"{target} verified {len(functions)} compiler functions and {len(rows)} source ranges")

query("--image", tmp / f"app-{host}", "--lines", tmp / f"app-{other}.map", status=2)
query("--load-address", "0", "--lines", tmp / f"app-{host}.map", status=2)
exe, side, rows = mac_frames(tmp, host, runners, run, query, app, dep, calls, sets, layouts, layout_output)
for base in (None, 0, 0x10009c000, MASK - 3 - rows[1][-1][1]):
    verify_breaks(query, exe, side, [app, dep], rows, escape, base)
for base in (1, MASK - rows[1][-1][1] + 1):
    query(*pinned(exe, side, [app, dep]), "--break", dep, "4", "--load-address", hex(base), side, status=2)
print("Verified exact and line breakpoints, stale builds, duplicate paths and Mach-O slides")
imported_batch(tmp, compiler, [host, other], runners, run, query, call_target, escape)
# The reader must not need to reopen any source.
app.unlink()
dep.unlink()
query("--lines", tmp / f"app-{host}.map")
query("--stack", "-", "--json", "--image", tmp / f"app-{host}", tmp / f"app-{host}.map", data=b"0", status=1)

# Normal stdin and check modes and exclusive file creation.
assert run(compiler, data=blank.read_bytes()) == run(seed, data=blank.read_bytes())
assert run(compiler, "check", "--json", blank) == run(seed, "check", "--json", blank)
bad = source("error.oil", b"fn main()->unit{missing()}")
out = tmp / "should-not-exist"
side = tmp / "should-not-exist.map"
for args in [(side, bad), (side,), (out, blank), ("", blank)]:
    run(compiler, "build", "--map", *args, "-o", out, status=2)
    assert not out.exists() and not side.exists()
run(compiler, "build", "--map", side, blank, "-o", blank, status=2)
assert not side.exists()
run(compiler, "build", "--map", blank, blank, "-o", out, status=2)
assert out.exists() and blank.read_bytes() == b"fn main()->unit{}"
print("Verified forward calls, imports, source boundaries, split functions, malformed maps and image mismatches")

# Exercise actual compiler and reader budgets without printing 200k rows.
# A mapped build shares the token arena with one row per statement.

head = b"fn x()->unit{}fn y(n:u64)->unit{}fn main()->unit{"
budget = source("budget.oil", head + b"}")
slots = json.loads(run(compiler, "check", "--json", budget))["tokenSlots"]
calls, extra = divmod(1048576 - slots, 5)
for i in (0, 1):
    payload = b"x();"*(calls-extra-i) + b"y(0);"*(extra+i)
    budget.write_bytes(head + payload + b"}")
    image, side = tmp / f"budget-{i}", tmp / f"budget-{i}.map"
    run(compiler, "build", "--map", side, budget, "-o", image, status=i*2)
    if i:
        assert not image.exists() and not side.exists()
        run(compiler, "build", budget, "-o", image)
    else:
        assert unpack_from("<Q", side.read_bytes(), 56)[0] == calls
        query("--image", image, "--functions", side)
        large_batch(query, image, side, budget, calls)

# Empty inputs still contribute separators. Check the last legal module
# ID, then one past it. The second probe must fail before any output.
for count in (2048, 2049):
    image, side = tmp / f"files-{count}", tmp / f"files-{count}.map"
    run(compiler, "build", "--map", side, *([empty]*(count-1)), blank, "-o", image,
        status=0 if count == 2048 else 2)
    if count == 2048:
        assert query("--functions", side).endswith(f"{escape(blank)}:1:4\n".encode())
        files = [empty] * (count-1) + [blank]
        assert query("--image", image, "--snapshot", *source_options(files), side) == (
            snapshot(image, side, files) + "\n").encode()
        assert query(*pinned(image, side, files), "--break", empty, "1", side, status=1).startswith(
            b"??\tambiguous-path\t2047\t")
    else:
        assert not image.exists() and not side.exists()

tail = b"fn main()->unit needs{stdout}{\nprint(1)}\n"
full = source("full.oil", b"\n"*(4194304-len(tail)) + tail)
image, side = tmp / "full", tmp / "full.map"
run(compiler, "build", "--map", side, full, "-o", image)
assert query("--functions", side).endswith(f"{escape(full)}:{4194305-len(tail)}:4\n".encode())
assert query("--snapshot", "--source", full, "--image", image, side) == (snapshot(image, side, [full]) + "\n").encode()
hit = query(*pinned(image, side, [full]), "--break", full, f"{4194306-len(tail)}:1", side)
assert hit.split()[0] == query("--lines", side).splitlines()[-1].split()[0]
print("Verified 4 MiB input, 2,048 files and the exact 1,048,576-slot token plus statement budget")

# Linux byte paths and even comment bytes need not be UTF-8. Reject no
# valid frames and make both fields round-trip without lossy replacement.
odd = source(os.fsdecode(b'bad-"\xff.oil'), b"fn main()->unit needs{stdout}{print(1)} // \xff")
image, side = build("bytes", host, odd)
pc = query("--functions", side).split()[0]
report = json.loads(query("--image", image, "--source", odd, "--expect", snapshot(image, side, [odd]),
                          "--json", side, pc))
file = report["files"][0]
loc = report["frames"][0]["location"]
assert file["path"] is None and bytes.fromhex(file["pathHex"]) == os.fsencode(odd)
assert loc["text"] is None and bytes.fromhex(loc["textHex"]) == odd.read_bytes()
hit = json.loads(query(*pinned(image, side, [odd]), "--json", "--break", odd, "1", side))["breakpoints"][0]
assert hit["request"] == dict(path=None, pathHex=file["pathHex"], line=1, column=None)
assert hit["location"]["text"] is None and hit["location"]["textHex"] == loc["textHex"]
assert hit["statement"] and hit["address"] == hit["rangeStart"] != pc.decode()
print("Verified batch lookup through real calls, 8,192 frames, exact input digests and lossless JSON")
