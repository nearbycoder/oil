"""Compare Oil to Python's csv module on byte-preserving Latin-1 text."""
import csv
import io
import random

FORMATS = {"csv": ",", "tsv": "\t", ";": ";", "|": "|", " ": " "}


def encoded(rows, dialect, ending, quote):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=FORMATS[dialect], lineterminator="\r\n",
                        quoting=csv.QUOTE_ALL if quote == "all" else csv.QUOTE_MINIMAL)
    for row in rows:
        writer.writerow(row)
        # Include bare CR among the bytes requiring quotes even with LF
        # output. Only replace the record terminator itself.
        if ending == "lf":
            buf.seek(buf.tell() - 2)
            buf.write("\n")
            buf.truncate()
    return buf.getvalue().encode("latin-1")


def decoded(data, dialect):
    source = io.StringIO(data.decode("latin-1"), newline="")
    return list(csv.reader(source, delimiter=FORMATS[dialect], strict=True))


def records(rng):
    yield []
    yield [""]
    yield ["", "", "a", "", " "]
    yield [bytes(range(256)).decode("latin-1")]
    yield ["世界𝄞🌻".encode().decode("latin-1"), "a\rb\nc\r\nd", "\0"]
    for n in (1, 7, 8, 15, 16, 31, 32, 63, 64, 65, 255, 256, 257):
        yield ['"' * n, "a" * n, "\0" * n, "\r\n" * n]
    alphabet = '\r\n\t\0",;| abc123\xff'
    for _ in range(420):
        row = []
        for _ in range(rng.randrange(10)):
            size = rng.choice([0, 1, 2, 3, 7, 64, rng.randrange(80)])
            if rng.randrange(3) == 0:
                row.append(rng.randbytes(size).decode("latin-1"))
            else:
                row.append("".join(rng.choices(alphabet, k=size)))
        yield row


def cases():
    rng = random.Random(3193021)
    for i, source in enumerate(FORMATS):
        rows = list(records(rng))
        # Keep each logical record intact, including its quoted newlines,
        # and mix physical terminators. Reparse to resolve CR + blank LF.
        raw = b"".join(encoded([row], source, "crlf", rng.choice(["all", "minimal"]))[:-2]
                       + rng.choice([b"\n", b"\r", b"\r\n"]) for row in rows)
        raw += encoded([["last", "", 'a"b']], source, "crlf", "all")[:-2]
        parsed = decoded(raw, source)
        for j, target in enumerate(FORMATS):
            ending = ("lf", "crlf")[(i + j) % 2]
            quote = "all" if (i + 2 * j) % 3 == 0 else "minimal"
            expected = encoded(parsed, target, ending, quote)
            assert decoded(expected, target) == parsed
            yield [source, target, ending, quote], raw, expected, len(parsed)
