"""Pipe scripts and a reference decoder using whole Python byte strings."""
from typing import NamedTuple


class Case(NamedTuple):
    name: str
    writes: tuple
    status: int = 0
    mode: str = "run"


def frame(payload):
    return len(payload).to_bytes(4, "big") + payload


EMPTY = frame(b"")
FIRST = frame(b"A")
BINARY = frame(b"\x00\xff\x80\n \x01\x7f\xfe")
REJECT = frame(b"\xff\x00\n")
STOPS = {"timeout": 110, "cancel": 125}


def cases():
    yield Case("empty-pipe", ())
    yield Case("full-read", (BINARY + EMPTY * 2 + BINARY,))
    stream = FIRST + EMPTY + REJECT + BINARY + EMPTY
    yield Case("bytewise", tuple(bytes([v]) for v in stream))
    yield Case("repeated-rejection", (FIRST + REJECT * 2 + BINARY, EMPTY))
    yield Case("reject-at-eof", (FIRST + REJECT,))
    yield Case("reject-then-partial", (REJECT + FIRST + BINARY[:-1],), 61)
    yield Case("malformed-in-read", (FIRST + b"\0\0\0\t" + EMPTY,), 90)
    for cut in range(1, len(REJECT) + 1):
        yield Case(f"reject-{cut}", (FIRST + REJECT[:cut], REJECT[cut:] + EMPTY + BINARY))

    for cut in range(1, len(BINARY)):
        prefix = FIRST + BINARY[:cut]
        tail = BINARY[cut:] + EMPTY + FIRST
        yield Case(f"split-{cut}", (prefix, tail))
        yield Case(f"partial-{cut}", (prefix,), 61)
        for mode in STOPS:
            yield Case(f"{mode}-resume-{cut}", (prefix, tail), 0, mode)

    for size in (9, 0x80000000, 0xffffffff):
        header = size.to_bytes(4, "big")
        for cut in range(4):
            # The valid-looking suffix must never cause another delivery.
            yield Case(f"malformed-{size}-{cut}", (FIRST + header[:cut], header[cut:] + FIRST), 90)

    for mode, code in STOPS.items():
        yield Case(f"{mode}-exit", (FIRST + BINARY[:6],), code, mode)
        yield Case(f"{mode}-eof", (FIRST,), 0, mode)
        yield Case(f"{mode}-partial", (BINARY[:3],), 61, mode)
        yield Case(f"{mode}-malformed", (b"\0\0", b"\0\t" + FIRST), 90, mode)
        yield Case(f"{mode}-reject", (REJECT[:5], REJECT[5:] + BINARY), 0, mode)


def join(kind, code, count, prefix):
    return f"{kind} {code} {count} {len(prefix)} ".encode() + prefix + b"\n"


def required(data):
    return 4 if len(data) < 4 else 4 + int.from_bytes(data[:4], "big")


def script(case):
    """Expect exact stdout between writes. Only the clock row varies."""
    prefix = b""
    for index, chunk in enumerate((*case.writes, None)):
        if index == 1 and case.mode in STOPS:
            code = STOPS[case.mode]
            yield "expect", b"stall\n"
            yield "clock", None
            yield "expect", join("stopped", code, 0, prefix)
            if case.status == code:
                return  # The writer stays open until the process exits.

        yield "expect", b"wait\n"
        if chunk is None:
            yield "close", None
            if prefix:
                yield "expect", f"partial {required(prefix) - len(prefix)}\n".encode()
                yield "expect", join("failure", 61, 0, prefix)
            else:
                yield "expect", b"eof\n"
                yield "expect", join("success", 0, 0, b"")
            return

        yield "write", chunk
        accepted = 0
        data = prefix + chunk
        while data:
            end = required(data)
            if end > 12:
                yield "expect", f"malformed {end - 4}\n".encode()
                yield "expect", join("failure", 90, accepted, prefix)
                return
            if end > len(data):
                yield "expect", f"pending {end - len(data)}\n".encode()
                prefix = data
                yield "expect", join("success", 0, accepted, prefix)
                break
            wire, data = data[:end], data[end:]
            prefix = b""
            next_at = len(chunk) - len(data)
            bad = wire[4:5] == b"\xff"
            kind = "reject" if bad else "accept"
            yield "expect", f"{kind} {next_at} ".encode() + wire + b"\n"
            if bad:
                yield "expect", join("failure", 74, accepted, prefix)
                accepted = 0
            else:
                accepted += 1
                if not data:
                    yield "expect", join("success", 0, accepted, prefix)
