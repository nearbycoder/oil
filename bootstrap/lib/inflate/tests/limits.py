"""Optional exact-capacity and over-capacity unpack command checks."""
import gzip
import zlib

from streams import stored, success


def cases():
    mib = 1024 * 1024
    # 128 five-byte stored-block headers plus these bytes fill 8 MiB.
    plain = bytes(8 * mib - 128 * 5)
    stream = b"".join(stored(plain[i:i+65535], i + 65535 >= len(plain))
                      for i in range(0, len(plain), 65535))
    assert len(stream) == 8 * mib and zlib.decompress(stream, -15) == plain
    yield success(stream, plain, "raw")
    yield (["raw"], stream + b"!", b"", 2, b"input exceeds 8388608\n")
    # Very small compressed inputs may expand past the output limit.
    exact = b"oil\0" * (4 * mib)
    yield success(zlib.compress(exact), exact, "zlib")
    error = b"decoded output exceeds 16 MiB 2\n"
    yield (["zlib"], zlib.compress(exact + b"x"), b"", 2, error)
    half = gzip.compress(exact[:8*mib], mtime=0)
    yield success(half + half, exact, "gzip")
    yield (["gzip"], half + half + gzip.compress(b"!"), b"", 2, error)
