"""Valid DEFLATE inputs from zlib and independently constructed edge cases."""
import random
import struct
import zlib


def raw(data, level=6, strategy=zlib.Z_DEFAULT_STRATEGY):
    obj = zlib.compressobj(level, zlib.DEFLATED, -15, 8, strategy)
    return obj.compress(data) + obj.flush()


def success(data, expected, *args):
    return (args or ("raw",), data, expected, 0, b"")


def error(data, code, *args):
    return (args or ("raw",), data, b"", 2, f"inflate {code}\n".encode())


def stored(data, final=True):
    return struct.pack("<BHH", int(final), len(data), 65535 - len(data)) + data


def stored_cases():
    rng = random.Random(1951)
    for n in (0, 1, 3, 255, 65534, 65535, 65536, 131070, 524288):
        data = rng.randbytes(n)
        yield success(raw(data, 0), data)
    yield success(stored(b"a", False) + stored(b"", False) + stored(b"bc"), b"abc", "raw", "small")
    yield success(b"\xf9" + stored(b"abc")[1:], b"abc")
    yield error(stored(b"abcd"), 2, "raw", "small")
    yield error(stored(b"abc", False) + stored(b"x"), 2, "raw", "small")
    for i in range(8):
        yield error(stored(b"abc")[:i], 7)
    yield error(stored(b"abc") + b"\0", 8)
    yield error(b"\x07", 4)
    yield error(b"\x01\x01\x00\xff\xffx", 4)


def zlib_cases():
    for n in (0, 1, 256, 1024):
        data = bytes(range(256)) * n
        yield success(zlib.compress(data, 0), data, "zlib")
    data = zlib.compress(b"abc", 0)
    for cut in range(len(data)):
        yield error(data[:cut], 7, "zlib")
    yield success(data, b"abc", "zlib", "small")
    yield error(data + b"\0", 8, "zlib")
    yield error(data[:-1] + bytes([data[-1] ^ 1]), 5, "zlib")
    yield error(b"\x78\x00" + data[2:], 4, "zlib")
    yield error(b"\x78\x20" + data[2:], 6, "zlib")
    for cmf in (0x79, 0x88):
        header = bytes([cmf, -(cmf * 256) % 31])
        yield error(header + data[2:], 4, "zlib")


def fixed_cases():
    for data in (b"", b"AA", b"a" * 259, b"abc" * 8192, bytes(range(256)) * 64,
                 b"an ordinary sentence repeated twice\n" * 2):
        stream = raw(data, 6, zlib.Z_FIXED)
        assert stream[0] & 6 == 2
        yield success(stream, data)
        yield error(stream[:-1], 7)
        yield error(stream + b"\0", 8)
    yield error(raw(b"abcd", 6, zlib.Z_FIXED), 2, "raw", "small")
    yield error(raw(b"a" * 258, 6, zlib.Z_FIXED), 2, "raw", "small")
    yield success(b"\x03\x00", b"")
    # A length of three and distance one before any literal.
    yield error(b"\x03\x02\x00", 10)


def dynamic_cases():
    rng = random.Random(2026)
    for data in [b"A" * 10000, (b"lorem ipsum 123! " * 700), bytes(range(256)) * 200,
                 bytes(rng.randrange(17) for _ in range(8192))]:
        stream = raw(data)
        assert stream[0] & 6 == 4
        yield success(stream, data)
        yield success(zlib.compress(data), data, "zlib")
        yield error(stream[:-1], 7)
        yield error(stream + b"a", 8)
        yield error(stream, 2, "raw", "small")
    for strategy in (zlib.Z_HUFFMAN_ONLY, zlib.Z_RLE, zlib.Z_FILTERED):
        data = b"abbbbbbcbcbc" * 10000
        yield success(raw(data, 6, strategy), data)
    yield error(bytes.fromhex("fdff7f"), 9)
    yield error(bytes.fromhex("05000000"), 9)


def prefix_cases():
    data = [b"", b"\0"*32768, bytes(range(256)), b"hello", b"a" * 1024]
    sources = [raw(data[0]), raw(data[1]), raw(data[2], 0), raw(data[3], 6, zlib.Z_FIXED),
               raw(data[4], 6, zlib.Z_HUFFMAN_ONLY)]
    expected = b"".join(f"{len(s)}\n{len(d)}\n".encode() + d for s, d in zip(sources, data))
    yield success(b"".join(sources), expected)
    yield ([], b"".join(sources) + b"\x07", expected, 2, b"inflate 4\n")


def gzip_cases():
    import gzip
    for raw_data in (b"", b"abc", bytes(range(256)) * 1024, b"Hello" * 10000):
        yield success(gzip.compress(raw_data, mtime=0), raw_data, "gzip")
    basic = gzip.compress(b"abc", mtime=0)
    for i in range(len(basic)):
        yield error(basic[:i], 7, "gzip")
    header = basic[:3] + b"\x1f" + basic[4:10]
    header += b"\x03\0xyz" + b"../file\0" + b"hello" * 1024 + b"\0"
    check = struct.pack("<H", zlib.crc32(header) & 65535)
    member = header + check + basic[10:]
    assert gzip.decompress(member) == b"abc"
    yield success(member, b"abc", "gzip", "small")
    yield error(member + b"x", 8, "gzip")
    yield error(member + basic, 8, "gzip")
    yield error(header[:-1], 7, "gzip")
    yield error(header[:13], 7, "gzip")
    for index in (0, 2, 3, len(header), -1, -8):
        changed = bytearray(member)
        changed[index] ^= 128
        yield error(changed, 4 if index in (0, 2, 3) else 5, "gzip")
    yield error(gzip.compress(b"abcd"), 2, "gzip", "small")


def member_cases():
    import gzip
    one = gzip.compress(b"a")
    two = gzip.compress(b"bc")
    empty = gzip.compress(b"")
    yield success(one + empty + two + empty, b"abc", "members", "small")
    yield success(empty * 200, b"", "members")
    yield error(b"", 7, "members")
    yield error(one + two + one, 2, "members", "small")
    yield error(one + two[:-1], 7, "members")
    yield error(one + two[:-1] + b"z", 5, "members")
    # A fresh member cannot refer back to an earlier member's bytes.
    bad = one[:10] + b"\x03\x02\x00" + b"\0" * 8
    yield error(one + bad, 10, "members")
    parts = [b"abcde" * 20000, bytes(range(256)), b"fruit" * 7777, bytes(47115)]
    compressed = b"".join(gzip.compress(part, compresslevel=i) for i, part in enumerate(parts))
    yield success(compressed, gzip.decompress(compressed), "members")


def multiblock_cases():
    # Four empty, non-final fixed blocks consume exactly five bytes.
    zeros = sum(2 << (10 * j) for j in range(4)).to_bytes(5, "little")
    stream = zeros * 8192 + raw(b"after empty blocks", strategy=zlib.Z_FIXED)
    assert zlib.decompress(stream, -15) == b"after empty blocks"
    yield success(stream, b"after empty blocks")
    # Fixed to dynamic to fixed. Z_SYNC_FLUSH aligns independent prefixes.
    parts = [b"fixed" * 100, b"letters123" * 4096, b"after"]
    stream = bytearray()
    for i, part in enumerate(parts):
        obj = zlib.compressobj(6, zlib.DEFLATED, -15, 8,
                               zlib.Z_DEFAULT_STRATEGY if i == 1 else zlib.Z_FIXED)
        stream.extend(obj.compress(part) + obj.flush(zlib.Z_FINISH if i == 2 else zlib.Z_SYNC_FLUSH))
    assert zlib.decompress(stream, -15) == b"".join(parts)
    yield success(stream, b"".join(parts))
    # A later match is allowed to refer to history across a stored flush.
    obj = zlib.compressobj(9, zlib.DEFLATED, -15)
    part = random.Random(7).randbytes(12000)
    stream = obj.compress(part) + obj.flush(zlib.Z_SYNC_FLUSH)
    stream += obj.compress(part) + obj.flush()
    yield success(stream, part * 2)


def command_cases():
    import gzip
    text = bytes(range(256)) * 257
    yield success(raw(text), text, "raw")
    yield success(zlib.compress(text), text, "zlib")
    yield success(gzip.compress(text) + gzip.compress(text), text * 2, "gzip")
    for args in ([], ["bad"], ["raw", "extra"]):
        yield args, b"", b"", 2, b"usage: unpack raw|zlib|gzip\n"
    yield ["gzip"], gzip.compress(text) + b"\x1f", b"", 2, b"truncated input 7\n"
    yield ["raw"], raw(text) + b"x", b"", 2, b"trailing data 8\n"
    yield ["raw"], b"\x03\x02\0", b"", 2, b"invalid match distance 10\n"
    yield ["zlib"], zlib.compress(text)[:-1] + b"\0", b"", 2, b"checksum or size mismatch 5\n"


def dictionary_cases():
    rng = random.Random(1950)
    for dictionary in [b"repeated prefix " * 128, rng.randbytes(80000), b"a" * 4096]:
        framed = struct.pack("<Q", len(dictionary)) + dictionary
        plain = dictionary[-512:] * 8
        for mode, wbits in (("raw-dict", -15), ("zlib-dict", 15)):
            obj = zlib.compressobj(9, zlib.DEFLATED, wbits, zdict=dictionary)
            compressed = obj.compress(plain) + obj.flush()
            ref = zlib.decompressobj(wbits, zdict=dictionary)
            assert ref.decompress(compressed) == plain and ref.eof
            yield success(framed + compressed, plain, mode)
            yield error(framed + compressed, 2, mode, "small")
            yield error(framed + compressed[:-1], 7, mode)
            if wbits == 15:
                yield error(compressed, 6, "zlib")
                wrong = bytearray(framed)
                wrong[8] ^= 1
                yield error(wrong + compressed, 5, mode)
                yield success(framed + zlib.compress(b"unrelated"), b"unrelated", mode)
