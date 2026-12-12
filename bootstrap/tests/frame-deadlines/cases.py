"""Input calendars and a byte-string oracle independent of the Oil scheduler."""
from typing import NamedTuple, Optional


class Case(NamedTuple):
    name: str
    first: str
    chunks: tuple
    expiry: int = 50
    cancel: Optional[int] = None

    def arguments(self):
        yield str(self.expiry)
        yield "-" if self.cancel is None else str(self.cancel)
        for tick, chunk in self.chunks:
            yield str(tick)
            yield "eof" if chunk is None else chunk.hex()


def frame(payload):
    return len(payload).to_bytes(4, "big") + payload


EMPTY = frame(b"")
BINARY = frame(b"\x00\xff\x80\x01\x7f\x10\xfe\x00")
FIRST = frame(b"A")
REJECT = frame(b"\xff\x00")
FRESH = ((40, b"\0"), (41, frame(b"B")[1:]), (42, None))
# Live mode reuses this fixed-tick control, including the exact wire bytes.
TIE = Case("timeout", "timeout", ((0, BINARY[:6]), (5, BINARY[6:] + EMPTY), (5, None)), 5)


def examples():
    yield TIE
    yield Case("cancel", "cancel", TIE.chunks, 5, 5)
    yield Case("success", "success", TIE.chunks + FRESH, 6)
    yield Case("reject", "reject", ((0, FIRST + REJECT[:3]), (2, REJECT[3:] + EMPTY + FIRST),
                                    (3, None)))
    yield Case("partial", "partial", ((0, FIRST + BINARY[:6]), (3, None)) + FRESH)
    yield Case("malformed", "malformed", ((0, FIRST + b"\0\0"), (3, b"\0\t" + FIRST)) + FRESH)


def cases():
    yield from examples()
    yield Case("empty", "success", ((0, b""), (1, None)) + FRESH)
    yield Case("before-input", "timeout", ((2, FIRST), (3, None)), 0)
    yield Case("before-eof", "cancel", ((0, FIRST), (2, None)), 3, 2)

    # Same bytes, changing the calendar independently of the split. Expire
    # between arrivals, at arrival, or after the entire stream has drained.
    for cut in range(1, len(BINARY)):
        prefix = FIRST + BINARY[:cut]
        tail = BINARY[cut:] + EMPTY
        arrivals = ((0, FIRST[:2]), (1, prefix[2:]), (2, b""), (5, tail), (5, None))
        for name, kind, expiry, cancel in (
                ("on-time", "success", 6, None), ("late-cancel", "timeout", 4, 5),
                ("at-expiry", "timeout", 5, None), ("early-cancel", "cancel", 5, 3),
                ("cancel-tie", "cancel", 5, 5)):
            chunks = arrivals + FRESH if kind == "success" else arrivals
            yield Case(f"{name}-{cut}", kind, chunks, expiry, cancel)
        yield Case(f"truncated-{cut}", "partial", ((0, prefix), (1, b""), (2, None)) + FRESH)

    # A bad message ends at a known boundary. Try each split, including
    # one just after the message, and resume in a new job.
    for cut in range(1, len(REJECT) + 1):
        yield Case(f"reject-{cut}", "reject",
                   ((1, FIRST + REJECT[:cut]), (1, REJECT[cut:] + BINARY + EMPTY), (2, None)))
    for size in (9, 0x80000000, 0xffffffff):
        header = size.to_bytes(4, "big")
        for cut in range(4):
            yield Case(f"oversize-{size}-{cut}", "malformed",
                       ((0, FIRST + header[:cut]), (1, header[cut:] + FIRST)) + FRESH)
    wire = FIRST + EMPTY + BINARY + FIRST
    for stride in (1, 2, 3, 5, 7, 11, 32):
        parts = tuple(wire[i:i + stride] for i in range(0, len(wire), stride)) + (None,)
        for pace in (0, 1):
            yield Case(f"stride-{stride}-{pace}", "success", tuple(
                (i * pace, part) for i, part in enumerate(parts)) + FRESH)


def expected(case, clock=None):
    """Cut whole frames out of concatenated bytes at each arrival."""
    rows = []
    outcomes = []
    prefix = b""
    accepted = 0
    stop = min(case.expiry, case.cancel) if case.cancel is not None else case.expiry

    def row(*fields):
        rows.append(" ".join(map(str, fields)) + "\n")

    def finish(now, kind, status, code):
        nonlocal accepted, prefix
        outcomes.append(kind)
        row("join", now, status, code, accepted, len(prefix), *prefix)
        accepted = 0
        if status != "stopped":
            prefix = b""

    def required(data):
        return 4 if len(data) < 4 else 4 + int.from_bytes(data[:4], "big")

    for index, (tick, chunk) in enumerate(case.chunks):
        if not outcomes and tick >= stop:
            if clock:
                row("clock", *clock)
            when = clock[2] if clock else stop
            if stop == case.cancel:
                finish(when, "cancel", "stopped", 125)
            else:
                finish(when, "timeout", "stopped", 110)
        now = clock[0] + tick if clock else tick
        if clock and outcomes:
            now = max(now, clock[2])
        if chunk is None:
            if prefix:
                row(now, index, 0, "partial", required(prefix) - len(prefix))
                finish(now, "partial", "failure", 61)
            else:
                row(now, index, 0, "eof")
                finish(now, "success", "success", accepted)
            continue

        data = prefix + chunk
        at = 0
        while True:
            total = required(data)
            if total > 4 + 8:
                row(now, index, at, "malformed", total - 4)
                finish(now, "malformed", "failure", 90)
                break  # The next fragment starts an independent stream.
            if total > len(data):
                prefix = data
                row(now, index, at, "pending", total - len(data), len(data), *data)
                break
            payload, data = data[4:total], data[total:]
            prefix = b""
            end = len(chunk) - len(data)
            bad = payload.startswith(b"\xff")
            row(now, index, at, "reject" if bad else "accept", end, len(payload), *payload)
            if bad:
                finish(now, "reject", "failure", 74)
            else:
                accepted += 1
            if not data:
                break
            at = end

    if outcomes != [case.first, "success"] or prefix:
        raise ValueError(f"inconsistent fixture {case.name}: {outcomes}, {prefix!r}")
    return "".join(rows).encode("ascii")
