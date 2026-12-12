"""External test oracle using only Python's binary packing and zlib."""
import struct
import subprocess
import sys
import zlib
from pathlib import Path

MAGIC = b"\x89PNG\r\n\x1a\n"
COUNT = 0
MODES = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}


def chunk(kind, data=b""):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def header(w=3, h=2, depth=8, mode=6, compression=0, filtering=0, interlace=0):
    return MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, mode,
                                               compression, filtering, interlace))


def run(args, data, code=0, expected=None):
    global COUNT
    p = subprocess.run([*sys.argv[1:], *args], input=data, capture_output=True, timeout=10)
    assert (p.returncode, p.stderr) == (code, b""), (args, data[:40], p.returncode, code, p.stderr)
    if code or expected is not None:
        assert p.stdout == (expected or b""), (args, p.stdout[:32], (expected or b"")[:32])
    COUNT += 1
    return p.stdout


def headers():
    def check(data, code=0, size=(3, 2)):
        run(["header"], data, code, b"%d\n%d\n" % size if not code else b"")

    run(["span"], b"", 1)
    for n in range(33):
        check(header()[:n], 6)
    for mode, depths in MODES.items():
        for depth in depths:
            check(header(mode=mode, depth=depth, interlace=1))
        check(header(mode=mode, depth=3), 9)
    for w, h in [(8192, 2048), (1, 8192), (1, 1)]:
        check(header(w, h), size=(w, h))
    for w, h in [(0, 1), (1, 0), (8193, 1), (1, 8193), (8192, 2049), (0xFFFFFFFF, 1)]:
        check(header(w, h), 4)
    for opt in [dict(mode=1), dict(depth=4), dict(compression=1), dict(filtering=1), dict(interlace=2)]:
        check(header(**opt), 9)
    for pos, code in [(0, 5), (7, 5), (11, 7), (12, 7), (23, 8), (32, 8)]:
        bad = bytearray(header())
        bad[pos] ^= 1
        check(bad, code)


END = chunk(b"IEND")


def validate(data, code=0):
    run(["validate"], data, code, b"3\n2\n" if not code else b"")


def chunks():
    body = chunk(b"IDAT", b"compressed bytes")
    note = chunk(b"otEs", b"skipped")
    good = header() + body + END
    validate(good)
    validate(header() + note + body + body + note + END)
    validate(header() + chunk(b"IDAT") + body + chunk(b"IDAT") + END)
    validate(header() + chunk(b"IDAT", b"z" * 524288) + END)
    run(["overlap"], good, 3)
    run(["misaligned"], good, 1)
    for i in range(33, len(good)):
        validate(good[:i], 6)
    for c in [b"f1Us", b"abcd", b"abcD", b"Ab@D", b"abC!"]:
        validate(header() + chunk(c) + body + END, 7)
    for c in [b"acTL", b"fcTL", b"fdAT", b"AbCD"]:
        validate(header() + chunk(c) + body + END, 16)
    for bad in [END, chunk(b"IDAT") + END, body + note + body + END,
                body + END + note, body + END + END, body + chunk(b"IEND", b"1"),
                header()[8:] + body + END]:
        validate(header() + bad, 7)
    for size in [0x7FFFFFFF, 0x80000000, 0xFFFFFFFF]:
        validate(header() + struct.pack(">I", size) + body[4:] + END, 6)
    for off in [41, 55, -1]:
        bad = bytearray(good)
        bad[off] ^= 1
        validate(bad, 8)
    corrupt = note[:-1] + bytes([note[-1] ^ 1])
    validate(header() + corrupt + body + END, 8)


def palettes():
    table = chunk(b"PLTE", b"rgb" * 2)
    alpha = chunk(b"tRNS", b"X")
    body = chunk(b"IDAT", b"compressed bytes")
    indexed = header(depth=1, mode=3)
    validate(indexed + table + body + END)
    validate(indexed + table + alpha + body + END)
    validate(indexed + table + chunk(b"tRNS", b"xy") + body + END)
    validate(header() + table + body + END)
    validate(header(mode=0) + chunk(b"tRNS", b"12") + body + END)
    validate(header(mode=2) + table + chunk(b"tRNS", b"123456") + body + END)
    for bad in [b"", table * 2, chunk(b"PLTE", b"X"), chunk(b"PLTE"),
                chunk(b"PLTE", b"rgb" * 3), chunk(b"PLTE", b"rgb" * 257)]:
        validate(indexed + bad + body + END, 10)
    for mode in (0, 4):
        validate(header(mode=mode) + table + body + END, 10)
    validate(indexed + body + table + END, 10)
    validate(header(mode=2) + chunk(b"tRNS", b"123456") + table + body + END, 10)
    validate(indexed + alpha + table + body + END, 11)
    validate(indexed + table + alpha * 2 + body + END, 11)
    validate(indexed + table + chunk(b"tRNS", b"xyz") + body + END, 11)
    validate(indexed + table + body + alpha + END, 11)
    for mode in (0, 2, 4, 6):
        validate(header(mode=mode) + alpha + body + END, 11)


CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
ADAM7 = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
         (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]


def passes(w, h, interlace):
    for x, y, dx, dy in ADAM7 if interlace else [(0, 0, 1, 1)]:
        xs, ys = range(x, w, dx), range(y, h, dy)
        if xs and ys:
            yield xs, ys


def estimates():
    for mode, depths in MODES.items():
        for depth in depths:
            bits = depth * CHANNELS[mode]
            for w, h in [(1, 1), (2, 1), (1, 3), (13, 27), (8192, 2048)]:
                interlace = int(w != 2)
                raw = sum(len(ys) * (1 + (len(xs) * bits + 7) // 8)
                          for xs, ys in passes(w, h, interlace))
                data = header(w, h, depth, mode, interlace=interlace)
                if mode == 3:
                    data += chunk(b"PLTE", b"rgb")
                data += chunk(b"IDAT", b"zlib")
                split = w == 13
                if split:
                    data += chunk(b"IDAT", b"bytes")
                count = 33024 + (9 if split else 0) + raw
                run(["size"], data + END, expected=b"%d\n" % count)


def compressed():
    raw = bytes(range(26))
    stream = zlib.compress(raw, 0)

    def image(*parts):
        return header() + b"".join(chunk(b"IDAT", part) for part in parts) + END

    run(["raw"], image(stream), expected=raw)
    for i in range(len(stream) + 1):
        run(["raw"], image(stream[:i], b"", stream[i:]), expected=raw)
    run(["raw"], image(*[bytes([v]) for v in stream]), expected=raw)
    run(["raw", "short"], image(stream), 2)
    run(["raw", "short"], image(stream[:3], stream[3:]), 2)
    run(["raw"], image(zlib.compress(raw[:-1], 0)), 12)
    run(["raw"], image(zlib.compress(raw + b"1", 0)), 12)
    run(["raw"], image(b"XX" + stream[2:]), 104)
    run(["raw"], image(stream[:-1] + bytes([stream[-1] ^ 1])), 105)
    run(["raw"], image(stream[:-1]), 107)
    run(["raw"], image(stream, b"junk"), 108)


def filter_row(row, previous, step, method):
    out = bytearray([method])
    for i, byte in enumerate(row):
        a = row[i - step] if i >= step else 0
        b = previous[i] if previous else 0
        c = previous[i - step] if previous and i >= step else 0
        estimate = a + b - c
        paeth = min((a, b, c), key=lambda v: abs(v - estimate))
        prediction = [0, a, b, (a + b) // 2, paeth][method]
        out.append((byte - prediction) % 256)
    return bytes(out)


def filters():
    for mode, depths in MODES.items():
        for depth in depths:
            for interlace in (0, 1):
                w, h = 19, 22
                data = header(w, h, depth, mode, interlace=interlace)
                if mode == 3:
                    data += chunk(b"PLTE", b"rgb")
                filtered, expected = bytearray(), bytearray()
                bits = CHANNELS[mode] * depth
                for xs, ys in passes(w, h, interlace):
                    prev = b""
                    for y in ys:
                        row = bytes(((i * 71 + y * 31) ^ (y * 53 + 19)) % 256
                                    for i in range((len(xs) * bits + 7) // 8))
                        method = (y + 4) % 5
                        filtered.extend(filter_row(row, prev, (bits + 7) // 8, method))
                        expected.extend(bytes([method]) + row)
                        prev = row
                data += chunk(b"IDAT", zlib.compress(filtered, 0)) + END
                run(["raw", "unfilter"], data, expected=expected)
    for pos in (0, 13):
        invalid = bytearray(26)
        invalid[pos] = 5 if pos else 255
        run(["raw", "unfilter"], header() + chunk(b"IDAT", zlib.compress(invalid, 0)) + END, 13)


def sample_rows(w, h, depth, mode, interlace, samples):
    filtered = bytearray()
    for xs, ys in passes(w, h, interlace):
        previous = b""
        for j, y in enumerate(ys):
            row = bytearray()
            if depth < 8:
                # Nonzero row padding must neither bleed nor become samples.
                bits = "".join(f"{samples[y * w + x][0]:0{depth}b}" for x in xs)
                bits += "1" * (-len(bits) % 8)
                row.extend(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
            else:
                for x in xs:
                    for channel in samples[y * w + x]:
                        row.extend(channel.to_bytes(depth // 8, "big"))
            step = (CHANNELS[mode] * depth + 7) // 8
            filtered.extend(filter_row(row, previous, step, (j + 4) % 5))
            previous = row
    return filtered


def asset(w, h, depth, mode, interlace, samples, extra=b"", strategy=zlib.Z_DEFAULT_STRATEGY):
    raw = sample_rows(w, h, depth, mode, interlace, samples)
    compressor = zlib.compressobj(6, zlib.DEFLATED, 15, 8, strategy)
    stream = compressor.compress(raw) + compressor.flush()
    return (header(w, h, depth, mode, interlace=interlace) + extra
            + chunk(b"IDAT", stream[:1]) + chunk(b"IDAT", stream[1:]) + END)


def scaled(n, depth):
    maximum = (1 << depth) - 1
    return (n * 255 + maximum // 2) // maximum


def truecolor():
    for mode in (2, 6):
        for depth in (8, 16):
            for interlace in (0, 1):
                for w, h in [(1, 1), (1, 7), (5, 1), (9, 11), (127, 64)]:
                    samples = [tuple((i * 523 + k * 275 + (i % 37) * 53) % (1 << depth)
                                     for k in range(CHANNELS[mode])) for i in range(w * h)]
                    expected = bytearray()
                    for px in samples:
                        expected.extend(scaled(n, depth) for n in px)
                        if mode == 2:
                            expected.append(255)
                    data = asset(w, h, depth, mode, interlace, samples)
                    run(["decode"], data, expected=expected)
                    if w == 9:
                        fixed = asset(w, h, depth, mode, interlace, samples, strategy=zlib.Z_FIXED)
                        run(["decode"], fixed, expected=expected)
    data = asset(3, 2, 8, 6, 0, [(1, 2, 3, 4)] * 6)
    for option, code in [("small", 2), ("overlap", 3), ("wrong", 4)]:
        run(["decode", option], data, code)
    invalid = bytearray(26)
    invalid[13] = 5
    run(["decode"], header() + chunk(b"IDAT", zlib.compress(invalid)) + END, 13)


def grayscale():
    w, h = 25, 17
    for mode in (0, 4):
        for depth in MODES[mode]:
            samples = [tuple((i * 137 + j * 3571 + i // 17) % (1 << depth)
                             for j in range(CHANNELS[mode])) for i in range(w * h)]
            expected = bytearray()
            for px in samples:
                gray = scaled(px[0], depth)
                expected.extend((gray, gray, gray, scaled(px[1], depth) if mode == 4 else 255))
            for interlace in (0, 1):
                run(["decode"], asset(w, h, depth, mode, interlace, samples), expected=expected)


def indexed():
    w, h = 37, 10
    for depth in MODES[3]:
        for entries in (1 << depth, (1 << depth) - 1):
            table = [bytes(((j * 235 + 18) % 256, j, 255 - j)) for j in range(entries)]
            alpha = bytes((j * 71) % 256 for j in range(max(entries // 2, 1)))
            palette = chunk(b"PLTE", b"".join(table))
            samples = [((i * 37 + i // 5) % entries,) for i in range(w * h)]
            for extra, transparency in [(palette, b""), (palette + chunk(b"tRNS", alpha), alpha)]:
                expected = bytearray()
                for idx, in samples:
                    expected.extend(table[idx])
                    expected.append(transparency[idx] if idx < len(transparency) else 255)
                for interlace in (0, 1):
                    data = asset(w, h, depth, 3, interlace, samples, extra)
                    run(["decode"], data, expected=expected)
            if entries < 1 << depth:
                # The final pixel of the final pass is invalid. No
                # preceding pixels may be committed on that failure.
                samples[-1] = (entries,)
                for interlace in (0, 1):
                    run(["decode"], asset(w, h, depth, 3, interlace, samples, palette), 14)


def transparency_keys():
    for mode in (0, 2):
        for depth in MODES[mode]:
            mask = (1 << depth) - 1
            key = tuple((0xAB32 + j * 13) & mask for j in range(CHANNELS[mode]))
            samples = [key] + [tuple(n ^ (i == j) for j, n in enumerate(key))
                               for i in range(CHANNELS[mode])]
            expected = bytearray()
            for px in samples:
                expected.extend(scaled(n, depth) for n in (px * 3 if mode == 0 else px))
                expected.append(0 if px == key else 255)
            for extra in (0, 65535 ^ mask):
                trns = chunk(b"tRNS", b"".join((n | extra).to_bytes(2, "big") for n in key))
                data = asset(len(samples), 1, depth, mode, 1, samples, trns)
                run(["decode"], data, expected=expected)


def encoded_image(w, h, mode, method, rgba, raw):
    data = run(["encode", str(mode), str(method)], struct.pack(">HH", w, h) + rgba)
    assert data.startswith(header(w, h, 8, mode))
    length = struct.unpack_from(">I", data, 33)[0]
    payload = data[41:41 + length]
    assert data[33:] == chunk(b"IDAT", payload) + END
    result = zlib.decompress(payload)
    assert result == raw
    run(["decode"], data, expected=rgba)


def encode():
    for w, h in [(1, 1), (12, 7), (256, 65), (321, 137)]:
        rgba = bytes((i * 43 + i // 5) % 256 for i in range(w * h * 4))
        raw = b"".join(b"\0" + rgba[i:i + w * 4] for i in range(0, len(rgba), w * 4))
        encoded_image(w, h, 6, 0, rgba, raw)
    tiny = struct.pack(">HH", 2, 2) + bytes(16)
    for reason, code in [("short", 2), ("scratch", 2), ("unaligned", 1), ("alias", 3)]:
        run(["encode", "6", "0", reason], tiny, code)
    run(["encode", "6", "5"], tiny, 13)
    run(["encode", "3", "0"], tiny, 9)


def encoding_filters():
    for w, h in [(1, 1), (1, 17), (21, 1), (43, 11)]:
        rgba = bytes((i * 243 + i // 7) % 256 for i in range(w * h * 4))
        rows = [rgba[i:i + w * 4] for i in range(0, len(rgba), w * 4)]
        for method in (1, 2, 3, 4):
            raw = b"".join(filter_row(row, rows[j - 1] if j else b"", 4, method)
                           for j, row in enumerate(rows))
            encoded_image(w, h, 6, method, rgba, raw)


def lossless_modes():
    w, h = 19, 16
    for mode in (0, 2, 4):
        rgba = bytearray()
        wire = bytearray()
        for i in range(w * h):
            rgb = bytes([(i * 239) % 256]) * 3 if mode != 2 else bytes((i % 256, i % 253, 173))
            a = i % 256 if mode == 4 else 255
            rgba.extend(rgb + bytes([a]))
            wire.extend(rgb if mode == 2 else rgb[:1])
            if mode == 4:
                wire.append(a)
        step = CHANNELS[mode]
        stride = w * step
        rows = [wire[i:i + stride] for i in range(0, len(wire), stride)]
        for method in range(5):
            raw = b"".join(filter_row(row, rows[j - 1] if j else b"", step, method)
                           for j, row in enumerate(rows))
            encoded_image(w, h, mode, method, rgba, raw)
        if mode in (0, 2):
            bad = rgba[:-1] + b"\xfe"
            run(["encode", str(mode), "4"], struct.pack(">HH", w, h) + bad, 15)
        if mode in (0, 4):
            rgba[-3] ^= 1
            run(["encode", str(mode), "0"], struct.pack(">HH", w, h) + rgba, 15)


def main():
    headers()
    chunks()
    palettes()
    estimates()
    compressed()
    filters()
    truecolor()
    grayscale()
    indexed()
    transparency_keys()
    encode()
    encoding_filters()
    lossless_modes()
    print(f"{Path(sys.argv[-1]).name} passed {COUNT} PNG comparisons")


if __name__ == "__main__":
    main()
