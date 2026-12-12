"""Verify mapped Oil builds on Linux or Apple silicon, including the signed container."""
from bisect import bisect_right
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from struct import pack_into, unpack_from
import subprocess
import tempfile

from verify import expect, verify_image, verify_signature

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
TOOL = BOOT / "tools/oaddr"
MAC = platform.system() == "Darwin"
BASE = 1 << 32
MASK = (1 << 64) - 1


def run(*args, status=0, **kwargs):
    p = subprocess.run(args, timeout=90, capture_output=True, **kwargs)
    if p.returncode != status or (status == 2 and p.stdout) or (status != 2 and p.stderr):
        raise AssertionError((args[:10], p.returncode, p.stdout[:256], p.stderr[:256]))
    return p.stdout


def signed(path, pixels=False):
    if MAC:
        run("/usr/bin/codesign", "--verify", "--strict", path)
    return verify_image(path.read_bytes(), pixels=pixels)


def fingerprint(data):
    h = 14695981039346656037
    for c in data:
        h = ((h ^ c) * 1099511628211) & MASK
    return h


def decode(reader, exe, side, paths, pixels=False):
    """Read map rows independently and compare against actual code and source."""
    code_end, literals = signed(exe, pixels)
    image, raw = exe.read_bytes(), side.read_bytes()
    parts = [p.read_bytes() for p in paths]
    source = b"\0".join(parts)
    magic, cpu, length, digest, size, count, functions, marks, end, constants = unpack_from("<8s9Q", raw)
    expect((magic, cpu, length, digest, size, count, end, constants),
           (b"oil.map2", 0x100000C, len(image), fingerprint(image), len(source),
            len(paths), code_end, len(literals)))
    starts = []
    p = 80
    first = 0
    for path, part in zip(paths, parts):
        starts.append(first)
        finish, n = unpack_from("<QQ", raw, p)
        p += 16
        expect((finish, raw[p:p+n]), (first + len(part), os.fsencode(path)))
        first, p = finish + 1, p + n

    def location(off):
        i = bisect_right(starts, off) - 1
        line = 1 + source.count(b"\n", starts[i], off)
        column = off - max(starts[i] - 1, source.rfind(b"\n", starts[i], off))
        return f"{paths[i]}:{line}:{column}"

    symbols = []
    for i in range(functions):
        start, off, n = unpack_from("<QQQ", raw, p)
        p += 24
        expect(raw[p:p+n], source[off:off+n])
        symbols.append((start, raw[p:p+n].decode("ascii"), off))
        p += n
    points = [unpack_from("<II", raw, p + i * 8) for i in range(marks)]
    p += marks * 8
    bits = bytearray((size + 63) // 64 * 8)
    for off, c in enumerate(source):
        if c == 10:
            bits[off // 8] |= 1 << (off % 8)
    expect(raw[p:], bits)
    funcs, lines = [], []
    j = 0
    for i, (pc, name, off) in enumerate(symbols):
        limit = symbols[i+1][0] if i+1 < functions else end
        expect(image[pc:pc+12], bytes.fromhex("fd7bbfa9fd030091ff0310d1"))
        expect(image[limit-12:limit], bytes.fromhex("bf030091fd7bc1a8c0035fd6"))
        funcs.append((pc, limit, name, location(off)))
        while j < marks and points[j][0] < limit:
            at, next_off = points[j]
            expect(pc < at and at % 4 == 0, True)
            lines.append((pc, at, name, location(off)))
            pc, off = at, next_off
            j += 1
        lines.append((pc, limit, name, location(off)))
    expect(j, marks)
    for option, rows in [("--functions", funcs), ("--lines", lines)]:
        wanted = "".join(f"{BASE+a:#x}\t{BASE+b:#x}\t{name}\t{place}\n" for a, b, name, place in rows)
        expect(run(reader, "--image", exe, option, side), wanted.encode())
    return funcs, lines


def addresses(reader, exe, side, funcs, lines):
    image = exe.read_bytes()
    starts = {name: pc for pc, _, name, _ in funcs}
    expect(list(starts), ["base", "empty", "answer", "main"])
    expect([loc.rsplit(":", 2)[1:] for _, _, _, loc in lines],
           [["3", "4"], ["4", "5"], ["5", "5"], ["2", "4"], ["6", "4"], ["7", "5"],
            ["8", "5"], ["8", "16"], ["8", "40"], ["3", "4"], ["4", "5"], ["4", "18"]])
    # Decode actual ARM64 BLs, including the runtime's call into main.
    for pc, target in [(1024 + 56, "main"), (lines[5][0], "base"), (lines[-1][0], "answer")]:
        word, = unpack_from("<I", image, pc)
        expect(word >> 26, 0b100101)
        expect(pc + ((word & 0x3ffffff) ^ 0x2000000) * 4 - 0x8000000, starts[target])
    args, result = [], []
    for a, b, name, loc in lines:
        for pc in (a, b - 1):
            args.append(str(BASE + pc) if pc == a else hex(BASE + pc))
            result.append(f"{BASE+pc:#x}\t{name}+{pc-starts[name]:#x}\t{loc}\n")
    expect(run(reader, side, *args), "".join(result).encode())
    for base in (0, BASE + 0x9C000, MASK - lines[-1][1]):
        opts = ["--load-address", hex(base), "--image", exe]
        pc = base + funcs[0][0]
        expect(run(reader, *opts, side, str(pc)), f"{pc:#x}\tbase+0x0\t{funcs[0][3]}\n".encode())
        wanted = "".join(f"{base+a:#x}\t{base+b:#x}\t{name}\t{loc}\n" for a, b, name, loc in funcs)
        expect(run(reader, *opts, "--functions", side), wanted.encode())
    for opts in [[str(MASK - lines[-1][1] + 1)], ["0", "--load-address", "0"], ["junk"]]:
        run(reader, "--load-address", *opts, side, "0", status=2)
    # Neither low 32-bit aliases nor __const, padding, __DATA and __LINKEDIT
    # are user code. The last two have the same file offset but different VAs.
    misses = [0, starts["main"], BASE, BASE + 1024, BASE + funcs[0][0] - 1,
              BASE + lines[-1][1], BASE + len(image) - 1, MASK]
    misses += [unpack_from("<Q", image, n)[0] for n in (360, 512)]
    expected = "".join(f"{pc:#x}\t??\t??:0:0\n" for pc in misses) + result[0]
    expect(run(reader, side, *map(hex, misses), args[0], status=1), expected.encode())


def resign(data):
    """Renew the UUID and page hashes so signature checks alone cannot catch bad offsets."""
    text = 16384
    limit = text + 112

    def hashes():
        return b"".join(sha256(data[i:min(i+4096, limit)]).digest() for i in range(0, limit, 4096))

    data[856:872] = bytes(16)
    data[856:872] = sha256(hashes()).digest()[:16]
    data[862] = 0x80 | (data[862] & 15)
    data[864] = 0x80 | (data[864] & 63)
    data[limit+128:] = hashes()
    verify_signature(data, text, limit, len(data) - limit)


def invalid(tmp, reader, exe, side, start):
    raw, image = side.read_bytes(), exe.read_bytes()
    bad_map, bad_exe = tmp / "bad.map", tmp / "bad-image"
    first = 80
    for _ in range(unpack_from("<Q", raw, 40)[0]):
        first += 16 + unpack_from("<Q", raw, first + 8)[0]
    for data in [raw[:79], raw[:-1], raw + b"x"]:
        bad_map.write_bytes(data)
        run(reader, "--lines", bad_map, status=2)
    for offset, value in [(0, 0), (8, 183), (16, MASK), (64, 1024), (64, MASK),
                          (72, 0), (72, MASK), (first, 1024), (first, BASE + start), (first, start + 1)]:
        data = bytearray(raw)
        pack_into("<Q", data, offset, value)
        bad_map.write_bytes(data)
        run(reader, "--functions", bad_map, status=2)
    # Well-formed standalone maps with the wrong function or section boundary.
    for offset, delta in [(first, -4), (64, 4), (72, 1)]:
        data = bytearray(raw)
        pack_into("<Q", data, offset, unpack_from("<Q", raw, offset)[0] + delta)
        bad_map.write_bytes(data)
        run(reader, "--functions", bad_map)
        run(reader, "--image", exe, "--functions", bad_map, status=2)
    for data in [b"", image[:19], image[:1023], image[:-1], image + b"x"]:
        bad_exe.write_bytes(data)
        run(reader, "--image", bad_exe, "--lines", side, status=2)
    # Recompute the map fingerprint too. A valid hash is insufficient for
    # an invalid CPU, load command, file offset, VM range, prologue or signature.
    for offset in [0, 4, 12, 16, 108, 128, 144, 152, 208, 216, 224, 288, 296, 304,
                   360, 376, 384, 440, 456, 512, 528, 536, 776, 880, start, -1]:
        data = bytearray(image)
        data[offset] ^= 4
        if offset >= 0:
            resign(data)
        bad_exe.write_bytes(data)
        mapped = bytearray(raw)
        pack_into("<Q", mapped, 24, fingerprint(data))
        bad_map.write_bytes(mapped)
        run(reader, "--image", bad_exe, "--lines", bad_map, status=2)


def token_budget(tmp, compiler, reader):
    # x(); needs four tokens and one mark. Replace just enough calls
    # with y(0); to hit the shared arena limit and then exceed it by one.
    path = tmp / "budget.oil"
    head = b"fn x()->unit{}fn y(n:u64)->unit{}fn main()->unit{"
    path.write_bytes(head + b"}")
    slots = json.loads(run(compiler, "check", "--json", path))["tokenSlots"]
    calls, extra = divmod(1048576 - slots, 5)
    for i in (0, 1):
        path.write_bytes(head + b"x();" * (calls-extra-i) + b"y(0);" * (extra+i) + b"}")
        exe, side = tmp / f"budget-{i}", tmp / f"budget-{i}.map"
        run(compiler, "build", "--map", side, path, "-o", exe, status=i*2)
        if i == 0:
            expect(unpack_from("<Q", side.read_bytes(), 56)[0], calls)
            run(reader, "--image", exe, "--functions", side)
        else:
            expect((exe.exists(), side.exists()), (False, False))
            run(compiler, "build", path, "-o", exe)
        signed(exe)


def verify(tmp):
    plain, bundle = tmp / "plain", tmp / "mapped"
    run(HERE / "rebuild.sh", plain)
    expect((plain / "oil-macos").read_bytes(), (BOOT / "seeds/oil-macos-arm64").read_bytes())
    run(HERE / "rebuild.sh", "--maps", bundle)
    native = bundle / "oil-macos"
    signed(native)
    compiler = native if MAC else bundle / "oil-cross"
    original = plain / ("oil-macos" if MAC else "oil-cross")
    sources = [bundle / p for p in (bundle / "sources.txt").read_text().splitlines()]
    darwin_reader = tmp / "oaddr-mac"
    run(TOOL / "build.sh", darwin_reader, "macos-arm64", env=dict(os.environ, OIL_SEED=str(compiler)))
    signed(darwin_reader)
    reader = darwin_reader
    if not MAC:
        host = "linux-arm64" if platform.machine() == "aarch64" else "linux-x64"
        reader = tmp / "oaddr"
        run(TOOL / "build.sh", reader, host)

    def build(tag, *paths):
        exe, side = tmp / tag, tmp / (tag + ".map")
        run(compiler, "build", "--map", side, *paths, "-o", exe)
        expect(side.stat().st_mode & 0o111, 0)
        for cc, suffix in [(compiler, ".plain"), (original, ".seed")]:
            out = tmp / (tag + suffix)
            run(cc, "build", *paths, "-o", out)
            expect(exe.read_bytes(), out.read_bytes())
        return exe, side

    # A forward call retries main after write(). The imported function is
    # last in the source and first in code. Columns count UTF-8 bytes.
    dep, app = tmp / "dep.oil", tmp / "app.oil"
    dep.write_text("""const X: u64 = 41;
record Pair<T>(a: T, b: T);
fn base() -> u64 {
    let p = Pair(0, 1);
    Pair(a: X, ..p).a
}
""")
    app.write_bytes("""use dep;
fn empty() -> unit {}
fn main() -> unit needs { stdout } {
    write("λ"); print(answer())
}
fn answer() -> u64 {
    let a = base();
    if a > 0 { wrap_add(a, 1) } else { 1 }
}
""".encode())
    exe, side = build("app", app)
    funcs, lines = decode(reader, exe, side, [app, dep])
    addresses(reader, exe, side, funcs, lines)
    invalid(tmp, reader, exe, side, funcs[0][0])
    run(compiler, app, "-o", tmp / "short")
    expect((tmp / "short").read_bytes(), exe.read_bytes())
    check = run(compiler, "check", "--json", app)
    expect(check, run(original, "check", "--json", app))
    expect(json.loads(check)["imageBytes"], exe.stat().st_size)

    first, last = tmp / "first.oil", tmp / "last part.oil"
    first.write_bytes(b"fn main() -> unit needs { native, stdout } {")
    last.write_bytes(b"\r\n    print(pixel_load(0))\n}")
    pixel, pmap = build("pixel", first, last)
    _, rows = decode(reader, pixel, pmap, [first, last], pixels=True)
    expect(rows[-1][-1], f"{last}:2:5")
    run(reader, "--image", pixel, "--lines", side, status=2)

    # Full source and ADR budgets together. The large image overwrites
    # original source, token and map storage unless the driver saves it.
    large = tmp / "large.oil"
    template = b'fn main() -> unit needs { stdout } {\n    write("")\n}\n'
    large.write_bytes(template)
    run(compiler, large, "-o", tmp / "probe")
    end, pool = signed(tmp / "probe")
    room = 1048576 - end - len(pool)
    body = template.replace(b'""', b'"' + b"x" * room + b'"')
    large.write_bytes(b"//" + b" " * (4194304 - len(body) - 3) + b"\n" + body)
    big, bmap = build("big", large)
    _, rows = decode(reader, big, bmap, [large])
    expect((big.stat().st_size, rows[-1][-1]), (1057040, f"{large}:3:5"))
    large.write_bytes(template.replace(b'""', b'"' + b"x" * (room + 1) + b'"'))
    invalid_source = tmp / "invalid.oil"
    invalid_source.write_bytes(b"fn main()->unit{missing()}")
    denied, denied_map = tmp / "denied", tmp / "denied.map"
    for args in [(denied_map, large), (denied_map, invalid_source), (denied_map,), (denied, app), ("", app)]:
        run(compiler, "build", "--map", *args, "-o", denied, status=2)
        expect((denied.exists(), denied_map.exists()), (False, False))
    run(compiler, "build", "--map", denied_map, app, "-o", exe, status=2)
    expect(denied_map.exists(), False)
    before = side.read_bytes()
    run(compiler, "build", "--map", side, app, "-o", denied, status=2)
    expect((side.read_bytes(), denied.read_bytes()), (before, exe.read_bytes()))

    # Use short relative paths to stay below macOS's process argument limit.
    (tmp / "e").write_bytes(b"")
    (tmp / "blank").write_bytes(b"fn main()->unit{}")
    for count in (2048, 2049):
        output = tmp / f"files-{count}"
        mapping = tmp / f"files-{count}.map"
        run(compiler, "build", "--map", mapping, *(["e"] * (count-1)), "blank", "-o", output,
            cwd=tmp, status=0 if count == 2048 else 2)
        if count == 2048:
            signed(output)
            expect(run(reader, "--image", output, "--functions", mapping).endswith(b"\tmain\tblank:1:4\n"), True)
        else:
            expect((output.exists(), mapping.exists()), (False, False))

    token_budget(tmp, compiler, reader)
    rebuilt, self_map = build("self", *sources)
    expect(rebuilt.read_bytes(), native.read_bytes())
    symbols, rows = decode(reader, rebuilt, self_map, sources)
    print(f"Verified signed Mach-O maps for {len(symbols)} compiler functions and {len(rows)} ranges")
    print("Verified segment offsets, UUID and page hashes, both BSS layouts, corruptions and size limits")

    args = ["--image", exe, "--lines", side]
    listing = run(reader, *args)
    if MAC:
        expect(run(exe), "λ42\n".encode())
        expect(run(pixel), b"0\n")
        run(HERE / "rebuild.sh", "--maps", tmp / "next", env=dict(os.environ, OIL_SEED=str(native)))
        expect((tmp / "next/oil-macos").read_bytes(), native.read_bytes())
        print("Verified Apple silicon execution, codesign and native compiler rebuild")
    else:
        emulator = os.environ.get("QEMU_AARCH64" if host == "linux-x64" else "QEMU_X64")
        other = "linux-arm64" if host == "linux-x64" else "linux-x64"
        if emulator:
            guest = tmp / "other"
            run(BOOT / "seeds" / ("oil-" + host), "build", *sources, "-o", guest, "--target", other)
            run(emulator, guest, "build", "--map", tmp / "other.map", app, "-o", tmp / "other-app")
            expect((tmp / "other.map").read_bytes(), side.read_bytes())
            expect((tmp / "other-app").read_bytes(), exe.read_bytes())
            run(TOOL / "build.sh", tmp / "other-reader", other)
            expect(run(emulator, tmp / "other-reader", *args), listing)
            print("Verified identical cross-compiler and reader results on both Linux CPUs")
        if host == "linux-arm64" or emulator:
            from verify_shared import execute
            runner = [] if host == "linux-arm64" else [emulator]
            prepare = tmp / "darwin-prepare"
            generated = [tmp / name for name in ("before.oil", "after.oil", "macho.oil")]
            # Darwin fstatat is native-only in the syscall adapter. Use
            # the explicit self-build source list for this compiler run.
            for binary, options, output in [
                (plain / "oil-macos", ["build", HERE / "prepare.oil", "-o", prepare], b""),
                (prepare, [BOOT / "oil.oil", *generated[:2], HERE / "macho.oil", generated[2]], b""),
                (native, ["build", "--map", tmp / "darwin.map", *sources, "-o", tmp / "darwin-self"], b""),
                (darwin_reader, args, listing), (exe, [], "λ42\n".encode())
            ]:
                proc = execute(tmp, runner, binary.read_bytes(), args=options)
                expect((proc.returncode, proc.stdout, proc.stderr), (0, output, b""))
            for path in generated:
                expect(path.read_bytes(), (bundle / "src" / path.name).read_bytes())
            expect((tmp / "darwin.map").read_bytes(), self_map.read_bytes())
            expect((tmp / "darwin-self").read_bytes(), native.read_bytes())
            print("Ran Darwin preparation, compiler, oaddr and sample with the Linux ARM64 syscall adapter")
    dep.unlink()
    app.unlink()
    expect(run(reader, "--lines", side), listing)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory).resolve())
