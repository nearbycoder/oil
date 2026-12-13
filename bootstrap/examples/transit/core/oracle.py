"""Independent v1 oracle for valid OTRP files. Model absolute departure times."""

from dataclasses import dataclass
from struct import Struct, pack


HEADER = Struct("<4sHHII")
EDIT = Struct("<IIBBHHH")


@dataclass
class Shuttle:
    a: int
    b: int
    departure: int
    reverse: bool = False
    dwell: int = 0

    def state_after(self, tick):
        now = tick + 1
        if now == self.departure + 16:
            self.reverse = not self.reverse
            self.departure = now + self.dwell
        elapsed = now - self.departure
        return bytes((1, self.a, self.b, self.reverse, max(0, elapsed) * 16,
                      max(0, -elapsed), self.dwell))


def fnv1a(state):
    h = 0xcbf29ce484222325
    for byte in state:
        h = ((h ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return h


def replay(data):
    magic, version, width, seed, count = HEADER.unpack_from(data)
    if (magic, version, width) != (b"OTRP", 1, EDIT.size) or not 1 <= seed < 2147483647:
        raise ValueError("invalid v1 header")
    if len(data) != HEADER.size + count * EDIT.size:
        raise ValueError("wrong v1 length")
    edits = {}
    last = -1
    for i, row in enumerate(EDIT.iter_unpack(data[HEADER.size:]), 1):
        number, tick, kind, subject, a, b, reserved = row
        if number != i or not last <= tick <= 65535 or reserved:
            raise ValueError(f"invalid record {i}")
        edits.setdefault(tick, []).append((kind, subject, a, b))
        last = tick

    stops = [bytes(3)] * 16
    routes = [None] * 8
    applied = 0
    for tick in range(last + 1):
        for kind, subject, a, b in edits.get(tick, ()):
            applied += 1
            if kind == 1:
                stops[subject] = bytes((1, a, b))
            elif kind == 2:
                routes[subject] = Shuttle(a, b, tick)
            elif kind == 3:
                routes[subject].dwell = a
            else:
                raise ValueError(f"bad kind at {applied}")
        state = pack("<II", tick, applied) + b"".join(stops)
        state += b"".join(r.state_after(tick) if r else bytes(7) for r in routes)
        yield fnv1a(state)


def transcript(data):
    return b"".join(b"%d\n" % h for h in replay(data))
