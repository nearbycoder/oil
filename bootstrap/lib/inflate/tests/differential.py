"""Compare validity and exact decoded bytes with Python's zlib binding."""
import gzip
import random
import struct
import zlib

from streams import raw, success


def reference(mode, data):
    obj = zlib.decompressobj((-15, 15, 31)[mode])
    try:
        result = obj.decompress(data, 262145)
    except zlib.error:
        return None
    if len(result) > 262144 or not obj.eof or obj.unused_data or obj.unconsumed_tail:
        return None
    return result


def mutations():
    rng = random.Random(0x1951)
    for i in range(32):
        n = rng.randrange(48, 1024)
        plain = bytes(rng.randrange(1 << (1 + i % 8)) for _ in range(n))
        level = i % 10
        for mode, stream in enumerate((raw(plain, level), zlib.compress(plain, level),
                                       gzip.compress(plain, compresslevel=level, mtime=0))):
            yield mode, stream
            for _ in range(12):
                at = rng.randrange(len(stream))
                yield mode, stream[:at]
                yield mode, stream[:at] + stream[at+1:]
                yield mode, stream[:at] + bytes([stream[at] ^ (1 << rng.randrange(8))]) + stream[at+1:]
                yield mode, stream[:at] + rng.randbytes(1) + stream[at:]
    for _ in range(1000):
        yield 0, rng.randbytes(rng.randrange(64))


def batches(inputs):
    records = bytearray()
    answers = bytearray()
    accepted = 0
    rejected = 0
    for mode, data in inputs:
        result = reference(mode, data)
        length = 0xffffffff if result is None else len(result)
        if len(records) + len(data) + 8 >= 8388608 or len(answers) + (len(result) if result else 0) > 23000000:
            yield success(records, answers)
            records = bytearray()
            answers = bytearray()
        records.extend(struct.pack("<II", len(data) | (mode << 24), length))
        records.extend(data)
        if result is None:
            rejected += 1
        else:
            accepted += 1
            answers.extend(result)
    if records:
        yield success(records, answers)
    print(f"Reference streams accepted {accepted:,}, rejected {rejected:,}", flush=True)
