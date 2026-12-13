"""Independent OTRP wire fixtures and an absolute-time oracle for valid v2 runs."""
from dataclasses import dataclass
from struct import pack
import sys

from migrate import TRANSIT, digest, require

sys.path.insert(0, str(TRANSIT / "core"))
from oracle import EDIT, HEADER, fnv1a, transcript
sys.path.pop(0)

LEGACY = (TRANSIT / "events/v1.bin").read_bytes()
TRACE = "74c258a618dbafbda442b25612db3e107529a44a20d117eeb7379a89539c0b5b"
STOPS = [(4, 6), (12, 6), (19, 13), (27, 5), (27, 18), (7, 18), (12, 13)]
ROUTES = [(0, 1), (1, 2), (2, 3), (2, 4), (5, 6), (6, 2)]
SETUP = ([(0, 1, i, x, y, 0) for i, (x, y) in enumerate(STOPS)] +
         [(0, 2, i, a, b, 0) for i, (a, b) in enumerate(ROUTES)] + [(0, 3, 0, 12, 0, 0)])
# Keyboard close, pointer rejection at tick 8 (no ID consumed), 5, 16, auto.
SESSION = SETUP + [(7, 2, 0, 0, 1, 1), (8, 2, 0, 0, 1, 6),
                   (9, 2, 0, 0, 1, 17), (10, 2, 0, 0, 1, 0)]
INVALID = SESSION[:15] + [(8, 2, 0, 0, 1, 18)]


def recording(rows, version=2):
    body = b"".join(EDIT.pack(i, *row) for i, row in enumerate(rows, 1))
    return HEADER.pack(b"OTRP", version, 16, 42, len(rows)) + body


@dataclass
class Trip:
    a: int
    b: int
    departure: int
    code: int
    reverse: bool = False
    dwell: int = 0

    def after(self, now):
        speed = self.code - 1 if self.code else 16
        if speed and now == self.departure + (256 + speed - 1) // speed:
            self.reverse = not self.reverse
            self.departure = now + self.dwell
        elapsed = now - self.departure
        return bytes((1, self.a, self.b, self.reverse, max(0, elapsed) * speed,
                      max(0, -elapsed), self.dwell))


def hashes(rows):
    stops, routes = [bytes(3)] * 16, [None] * 8
    applied = 0
    for tick in range(rows[-1][0] + 1):
        while applied < len(rows) and rows[applied][0] == tick:
            _, kind, i, a, b, code = rows[applied]
            applied += 1
            if kind == 1:
                stops[i] = bytes((1, a, b))
            elif kind == 2:
                routes[i] = Trip(a, b, tick, code)
            else:
                routes[i].dwell = a
        state = pack("<II", tick, applied) + b"".join(stops)
        state += b"".join(r.after(tick + 1) if r else bytes(7) for r in routes)
        extension = bytes(r.code if r else 0 for r in routes)
        yield fnv1a(state + (extension if any(extension) else b""))


def trace(rows):
    return b"".join(b"%d\n" % h for h in hashes(rows))


def cases(folder):
    folder.mkdir()
    require(digest(LEGACY) == "836aa908e87032d5a9645c4b5ed67cad2f978c74b0d4a12818ef6b95ea90c38a",
            "v1 events changed")
    frozen = transcript(LEGACY)
    require(digest(frozen) == TRACE and frozen.count(b"\n") == 9977, "v1 oracle drift")
    matrix = SETUP[:2]
    for speed in range(17):
        tick = speed * 300
        slot = speed % 8
        matrix.extend([(tick, 2, slot, 0, 1, speed + 1), (tick, 3, slot, 4, 0, 0)])
    matrix.append((5100, 1, 0, 3, 5, 0))
    valid = {
        "legacy": (LEGACY, frozen), "record": (LEGACY[:4] + b"\x02" + LEGACY[5:], frozen),
        "session": (recording(SESSION), trace(SESSION)),
        "closed": (recording(SESSION[:15]), trace(SESSION[:15])),
        "matrix": (recording(matrix), trace(matrix)),
    }
    invalid = {
        "partial": (recording(SESSION)[:-1], 7),
        "future": (recording(SETUP, 3), 3),
        "v1-limit": (recording(SESSION, 1), 15 * 256 + 11),
        "speed17": (recording(INVALID), 16 * 256 + 11),
        "max": (recording(SETUP + [(7, 2, 0, 0, 1, 65535)]), 15 * 256 + 11),
        "stop": (recording([(0, 1, 0, 0, 1, 1)]), 256 + 11),
        "dwell": (recording(SETUP + [(7, 3, 0, 0, 0, 1)]), 15 * 256 + 11),
    }
    result = {}
    for name, (data, expected) in {**valid, **invalid}.items():
        (folder / (name + ".bin")).write_bytes(data)
        if isinstance(expected, int):
            info = dict(error=expected)
            expected = b"err %d\n" % expected
        else:
            info = dict(ticks=expected.count(b"\n"), final=expected.splitlines()[-1].decode())
        (folder / (name + ".txt")).write_bytes(expected)
        result[name] = dict(info, inputSha256=digest(data), traceSha256=digest(expected))
    return result
