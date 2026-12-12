"""Script the expected wire bytes at each call independently of the reader."""
from typing import NamedTuple


class Call(NamedTuple):
    outcome: str
    wire: bytes = b""  # Delivered frame, retained prefix on error, or empty at EOF
    send: bytes = b""
    capacity: int = 264
    limit: int = 260
    closed: bool = False  # Close after the write and before calling Oil
    pipe: int = 0


def frame(payload):
    return len(payload).to_bytes(4, "big") + payload


EMPTY = frame(b"")
SMALL = frame(b"\xff\0\x80\nZ")
WIDE = frame(bytes(range(256)))
MAX = (1 << 64) - 1


def rotations():
    # Change every payload byte between iterations. Reusing a stale
    # buffer after reading the right number of bytes must also fail.
    payload = bytes(range(256))
    for cut in range(len(WIDE) + 1):
        shift = cut % len(payload)
        yield cut, frame(payload[shift:] + payload[:shift])


def bytewise():
    # Keep the same writer open. Every idle retry must leave the prefix alone.
    for message in (WIDE, EMPTY, SMALL, EMPTY):
        for cut in range(len(message)):
            prefix = message[:cut]
            yield Call("again", prefix, prefix[-1:])
            yield Call("again", prefix)
        yield Call("some", message, message[-1:])
    yield Call("none", closed=True)
    yield Call("none", closed=True)


def splits():
    # Resume directly from each possible split with two more frames queued.
    for cut, wire in rotations():
        prefix = wire[:cut]
        if cut < len(wire):
            yield Call("again", prefix, prefix)
            yield Call("again", prefix)
            yield Call("some", wire, wire[cut:] + EMPTY + SMALL)
        else:
            yield Call("some", wire, wire + EMPTY + SMALL)
        yield Call("some", EMPTY, capacity=4, limit=0)
        yield Call("some", SMALL)
    yield Call("none", closed=True)


def corrections():
    for cut, wire in rotations():
        if cut == 0 or cut == len(wire):
            continue
        prefix = wire[:cut]
        # Alternate EOF in the original call and EOF after a would-block.
        if cut % 2:
            yield Call("again", prefix, prefix)
        yield Call("truncated", prefix, b"" if cut % 2 else prefix, closed=True)
        yield Call("truncated", prefix, closed=True)
        yield Call("again", prefix)  # Reopen the same pipe without writing.

        # Even with the entire suffix queued, none of these failures can
        # take payload bytes. Only completing a short header is permissible.
        yield Call("invalid", prefix, wire[cut:] + EMPTY, capacity=cut - 1)
        if cut < 4:
            yield Call("room", prefix, capacity=3)
        held = wire[:max(cut, 4)]
        yield Call("large", held, capacity=259, limit=255)
        yield Call("room", held, capacity=259, limit=256)
        yield Call("large", held, capacity=260, limit=0)
        yield Call("some", wire, capacity=260, limit=256)
        yield Call("some", EMPTY, capacity=4, limit=0)
    yield Call("none", closed=True)


def interruptions():
    # Recover twice from EOF on the same frame, with fresh short reads
    # after fixing the header and payload capacities separately.
    yield Call("room", send=SMALL[:2], capacity=0)
    yield Call("again", SMALL[:2], capacity=4)
    yield Call("truncated", SMALL[:3], SMALL[2:3], closed=True)
    yield Call("room", SMALL[:4], SMALL[3:6], capacity=5)
    yield Call("again", SMALL[:6], capacity=len(SMALL))
    yield Call("truncated", SMALL[:7], SMALL[6:7], closed=True)
    yield Call("room", SMALL[:7], SMALL[7:8], capacity=8)
    yield Call("again", SMALL[:8])
    yield Call("some", SMALL, SMALL[8:] + EMPTY * 2, closed=True)
    yield Call("some", EMPTY, capacity=4, limit=0, closed=True)
    yield Call("some", EMPTY, capacity=4, limit=0, closed=True)
    yield Call("none", closed=True)


def interleaved():
    # Two independent pipes and control-cell pairs. Both prefixes are live
    # while we change limits, finish a frame and deliver another on one side.
    yield Call("again", SMALL[:2], SMALL[:2])
    yield Call("truncated", WIDE[:177], WIDE[:177], closed=True, pipe=1)
    yield Call("again", SMALL[:6], SMALL[2:6])
    yield Call("room", WIDE[:177], WIDE[177:] + EMPTY, capacity=180, closed=True, pipe=1)
    yield Call("large", SMALL[:6], SMALL[6:] + EMPTY + WIDE[:3], limit=4)
    yield Call("some", WIDE, closed=True, pipe=1)
    yield Call("some", EMPTY, closed=True, pipe=1)
    yield Call("truncated", EMPTY[:3], EMPTY[:3], closed=True, pipe=1)
    yield Call("some", SMALL)
    yield Call("some", EMPTY)
    yield Call("truncated", WIDE[:3], closed=True)
    yield Call("some", EMPTY, EMPTY[3:] + SMALL, closed=True, pipe=1)
    yield Call("some", WIDE, WIDE[3:], closed=True)
    yield Call("none", closed=True)
    yield Call("some", SMALL, closed=True, pipe=1)
    yield Call("none", closed=True, pipe=1)


def bounds():
    # Nonzero high header bytes. At the workspace maximum the capacity
    # fails, one byte beyond it the length fails, even at a u64 limit.
    for number, outcome, pipe in ((33554428, "room", 0), (33554429, "large", 1)):
        header = number.to_bytes(4, "big")
        closed = bool(pipe)
        yield Call("truncated" if closed else "again", header[:3], header[:3],
                   closed=closed, pipe=pipe)
        yield Call("invalid", header[:3], header[3:] + SMALL, capacity=MAX,
                   closed=closed, pipe=pipe)
        yield Call(outcome, header, limit=MAX, closed=closed, pipe=pipe)
        yield Call(outcome, header, limit=MAX, closed=True, pipe=pipe)


CASES = (interruptions, bytewise, splits, corrections, interleaved, bounds)
