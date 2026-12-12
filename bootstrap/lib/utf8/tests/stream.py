"""Compare every chunk boundary with Python's strict UTF-8 decoder."""
import itertools
import tempfile
from pathlib import Path

from verify import check_program, inputs


def samples():
    yield from inputs()
    # Both ends of each width and the surrogate gap. Include a BOM, NUL,
    # noncharacters, a combining sequence and a multi-scalar emoji.
    yield "".join(map(chr, [0, 127, 128, 2047, 2048, 0xd7ff, 0xe000,
                            0xfeff, 0xffff, 65536, 0x10ffff])).encode()
    yield "e\u0301👩🏽‍💻\r\n".encode()
    for bad in ("80", "c0 80", "c1 bf", "e0 9f bf", "ed a0", "ed bf bf",
                "f0 8f bf bf", "f4 90", "f5 80 80 80", "ff", "e2 82 41",
                "f0 90 80 c2 80"):
        yield "é\0雪".encode() + bytes.fromhex(bad) + b"Z\xff"


def prefix(raw):
    # Decode as final to distinguish impossible prefixes (even ED A0)
    # from incomplete ones. Some incremental codecs buffer both.
    try:
        return raw.decode("utf-8", "strict"), False
    except UnicodeDecodeError as error:
        return raw[:error.start].decode(), error.reason != "unexpected end of data"


def fixture(folder):
    data = bytearray()
    cases = splits = 0
    for raw in samples():
        assert len(raw) <= 127
        data.append(len(raw))
        data.extend(raw)
        for end in range(len(raw) + 1):
            text, malformed = prefix(raw[:end])
            data.append(len(text) | (128 if malformed else 0))
        # Byte boundary, scalar (little-endian u24), next boundary, ...
        data.append(0)
        offset = 0
        for char in text:
            offset += len(char.encode())
            data.extend(ord(char).to_bytes(3, "little"))
            data.append(offset)
        cases += 1
        splits += len(raw) + 1
    assert len(data) < 4194304 - 512
    path = folder / "stream.bin"
    path.write_bytes(data)
    return path, cases, splits


def chunk_cases(folder):
    numbers = itertools.count()

    def case(parts, expected, error=b""):
        paths = []
        for part in parts:
            path = folder / f"part-{next(numbers)}"
            path.write_bytes(part)
            paths.append(path)
        return paths, expected, b"", 2 if error else 0, error

    first = b"A\xf0\x9f"
    last = b"\x99\x82\0"
    return [
        case([], b""),
        case([first, b"", last], b"0 65\n1 128578\n5 0\n"),
        case([first], b"0 65\n", b"truncated UTF-8 at byte 1\n"),
        case([first, b"\x99!", last], b"0 65\n", b"malformed UTF-8 at byte 1\n"),
        case([b"x" * 4097], b"", b"chunk read error 27\n"),
    ]


def main():
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        path, cases, splits = fixture(folder)
        libraries = ["codec", "buffers", "stream"]
        check_program(folder, "stream", libraries + ["tests/assertions"],
                      [([path], b"", b"", 0, b"")])
        print(f"Checked {splits:,} splits and bytewise decoding of {cases:,} streams")
        check_program(folder, "chunks", libraries, chunk_cases(folder), "examples")


if __name__ == "__main__":
    main()
