"""Differential checks for both code generators and the packed workspace."""
import os
import platform
import random
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def oracle(source):
    rng = random.Random(37)
    data = bytes(rng.choice([0, 10, 31, 32, 97, 127, 128, 255]) for _ in range(128))
    base = 33554432 - len(data)
    statements = [f"let input=packed_read({base},128);"]
    expected = []

    def check(expr, value):
        statements.append(f"print({expr});")
        expected.append(f"{value}\n")

    for offset in range(8):
        start = 1024 + offset
        for word in (0, 2**64-1, rng.getrandbits(64)):
            check(f"packed_set({start-1},123)", 123)
            check(f"packed_set({start+8},45)", 45)
            check(f"packed_put_word(wrap_add({start},0),{word})", word)
            check(f"packed_word({start})", word)
            for i, byte in enumerate(word.to_bytes(8, "little")):
                check(f"packed_get({start+i})", byte)
            check(f"packed_get({start-1})", 123)
            check(f"packed_get({start+8})", 45)
    check("packed_put_word(0,packed_put_word(16,987))", 987)
    check("cell(2)", 987)
    check("cell(0)", 987)
    check("packed_put_word(33554424,packed_word(33554424))", int.from_bytes(data[-8:], "little"))
    for n in [0, 2**64 - 1] + [1 << i for i in range(64)] + [rng.getrandbits(64) for _ in range(64)]:
        check(f"count_ones({n})", bin(n).count("1"))
        check(f"leading_zeros({n})", 64 - n.bit_length())
        check(f"trailing_zeros({n})", (n & -n).bit_length() - 1 if n else 64)
    for size in range(65):
        for start in [128 - size, rng.randrange(64)]:
            part = data[start:start + size]
            for a, b in [(0, 255), (255, 10), (99, 97), (99, 100)]:
                pos = base + start
                check(f"packed_count({pos},{size},{a})", part.count(a))
                check(f"packed_find({pos},{size},{a})",
                      pos + next((i for i, x in enumerate(part) if x == a), size))
                check(f"packed_find2({pos},{size},{a + 256 * b})",
                      pos + next((i for i, x in enumerate(part) if x in (a, b)), size))
                check(f"packed_mask({pos},{size},{a})",
                      sum(1 << i for i, x in enumerate(part) if x == a))
                check(f"packed_find_special({pos},{size},{a + 256 * b})",
                      pos + next((i for i, x in enumerate(part)
                                  if x in (a, b) or x < 32 or x >= 128), size))
                adjacent = min(size, 127 - start) if size else 0
                check(f"packed_find_pair({pos},{adjacent},{a + 256 * b})",
                      pos + next((i for i in range(adjacent)
                                  if data[start+i:start+i+2] == bytes([a, b])), adjacent))
                check(f"packed_pair_mask({pos},{adjacent},{a + 256 * b})",
                      sum(1 << i for i in range(adjacent)
                          if data[start + i:start + i + 2] == bytes([a, b])))
    for n in (0, 15, 16, 31, 32, 47, 48, 63):
        # Exercise the high bits in each of the four SIMD lanes.
        pair = data[n] + 256 * data[n + 1]
        check(f"packed_pair_mask({base},64,{pair})",
              sum(1 << i for i in range(64) if data[i:i+2] == data[n:n+2]))
    # Place the first hit in every bit of a four-register block and cross
    # the block boundary. Retain a second hit to verify first-match order.
    start = 500000
    for position in range(129):
        marker = start + position
        statements.append(f"if true{{let a=packed_set({marker},42);let b=packed_set({marker+1},64);")
        statements.append(f"let c=packed_set({start+135},42);let d=packed_set({start+136},64);")
        check(f"packed_find_pair({start},136,16426)", marker)
        check(f"packed_find2({start},136,16426)", marker)
        check(f"packed_find({start},136,42)", marker)
        statements.append(f"let x=packed_set({marker},0);let y=packed_set({marker+1},0);}};")
    # Unaligned final blocks can end exactly at the last workspace byte.
    # Check a hit at the last valid start as well as no hit on each path.
    statements.append("let z=packed_set(33554431,219);let w=packed_set(33554430,220);")
    for n in range(64, 128):
        pair = 220 + 256 * 219
        check(f"packed_find({33554432-n},{n},219)", 33554431)
        check(f"packed_find2({33554432-n},{n},{pair})", 33554430)
        check(f"packed_find_pair({33554431-n},{n},{pair})", 33554430)
        check(f"packed_find({33554432-n},{n},253)", 33554432)
        check(f"packed_find2({33554432-n},{n},65278)", 33554432)
        check(f"packed_find_pair({33554431-n},{n},65278)", 33554431)
    # A counter batch fits 255 cache lines on SSE2 and 510 on AVX2.
    for blocks in (0, 1, 254, 255, 256, 509, 510, 511, 1019, 1020, 1021):
        for tail in range(64):
            length = 64 * blocks + tail
            check(f"packed_count(700003,{length},0)", length)
            check(f"packed_count(700003,{length},1)", 0)
    check("packed_count(33554304,128,219)", 1)
    # Compare stable in-place compaction against a separate input copy.
    # Include high bytes, non-boolean flags, unaligned starts and both
    # workspace edges. Only the prefix of the returned length is defined.
    for table, start in [(33554432-256, 1), (0, 33554432-129)]:
        block = rng.randbytes(129)
        for step in (1, 3, 19, 257):
            flags = bytes((i % 255 + 1) if i % step == 0 else 0 for i in range(256))
            for i, flag in enumerate(flags):
                check(f"packed_set({table+i},{flag})", flag)
            for length in (*range(10), 31, 64, 127, 129):
                for i, byte in enumerate(block[:length]):
                    check(f"packed_set({start+i},{byte})", byte)
                kept = bytes(b for b in block[:length] if not flags[b])
                check(f"packed_remove({start},{length},{table})", len(kept))
                for i, byte in enumerate(kept):
                    check(f"packed_get({start+i})", byte)
            for i, flag in enumerate(flags):
                check(f"packed_get({table+i})", flag)
    source.write_text("fn main()->unit needs{native,stdin,stdout}{\n" + "\n".join(statements) + "\n}")
    return data, "".join(expected).encode()


def verify():
    host = {"aarch64": "arm64", "x86_64": "x64"}[platform.machine()]
    runners = {host: []}
    if host == "x64" and os.environ.get("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        generated = folder / "oracle.oil"
        data, expected = oracle(generated)
        images = {}
        for arch, runner in runners.items():
            compiler = [*runner, ROOT / "seeds" / f"oil-linux-{arch}"]
            for effects, expr, reason in [
                ("native", "packed_write(0,1)", b"missing effect"),
                ("native", "packed_read(0,1)", b"missing effect"),
                ("stdin", "packed_read(0,1)", b"missing effect"),
                ("stdout", "packed_set(0,1)", b"missing effect"),
                ("stdout", "packed_put_word(0,1)", b"missing effect"),
                ("native", "packed_put_word(7,true)", b"invalid arguments"),
                ("stdout", "packed_copy(0,0,1)", b"missing effect"),
                ("stdin", "yield_cpu()", b"missing effect"),
                ("native", "yield_cpu(1)", b"invalid arguments"),
                ("stdout", "packed_remove(0,0,0)", b"missing effect"),
                ("native", "packed_remove(0,0,true)", b"invalid arguments"),
                ("native", "packed_get(false)", b"invalid arguments"),
                ("native", "packed_mask(0,true,1)", b"invalid arguments"),
                ("native", "leading_zeros(false)", b"invalid arguments"),
            ]:
                bad = folder / "bad.oil"
                bad.write_text(f"fn main()->unit needs{{{effects}}}{{let x={expr};}}")
                r = subprocess.run([*compiler, "check", bad], capture_output=True, timeout=10)
                assert r.returncode == 2 and reason in r.stderr, r
            for source in (HERE / "bytes.oil", generated):
                exe = folder / f"{arch}-{source.stem}"
                subprocess.run([*compiler, "build", source, "-o", exe], check=True, timeout=15)
                other = folder / f"{arch}-{source.stem}-other"
                target = "arm64" if arch == "x64" else "x64"
                subprocess.run([*compiler, "build", source, "-o", other,
                                "--target", f"linux-{target}"], check=True, timeout=15)
                for cpu, binary in ((arch, exe), (target, other)):
                    blob = binary.read_bytes()
                    assert images.setdefault((cpu, source), blob) == blob
                if source == generated:
                    output = subprocess.check_output([*runner, exe], input=data, timeout=15)
                    assert output == expected
                    if arch == "x64" and (emulator := os.environ.get("QEMU_X86_64")):
                        for cpu in ("qemu64", "max,-avx2", "max"):
                            args = [emulator, "-cpu", cpu, exe]
                            assert subprocess.check_output(args, input=data, timeout=30) == expected, cpu
                    continue
                for case in ("get word put-end put-wrap set value dynamic dest src count find pair "
                             "mask byte tail last last-pair invalid-pair count-end bad-byte "
                             "wide-overlap wide-overrun wide-byte wide-value wide-mask "
                             "wide-count wide-symbol remove-past remove-wrap remove-table "
                             "remove-left remove-right remove-alias").split():
                    r = subprocess.run([*runner, exe, case], capture_output=True, timeout=5)
                    assert (r.returncode, r.stdout) == (2, b""), (case, r)
                small = bytes(range(8))
                assert subprocess.check_output([*runner, exe], input=small, timeout=5) == small[:7] + b"\xff"
                stream = bytes(range(256)) * 8192 + b"\x00short"
                assert subprocess.check_output([*runner, exe, "stream"], input=stream, timeout=15) == stream
            print(f"Verified packed I/O, bounds, overlap and {expected.count(bytes([10]))} values on linux-{arch}")


if __name__ == "__main__":
    verify()
