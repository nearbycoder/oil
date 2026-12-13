"""Independent v1 wire model and shared native/Wasm test vectors."""

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
HEADER = struct.Struct("<4sHHII")
EVENT = struct.Struct("<IIBBHHH")
MODULUS = 2**31 - 1


def generate(seed, count):
    """Address each draw directly by ordinal instead of carrying PRNG state."""
    if not 1 <= seed < MODULUS or not 0 <= count <= 65535:
        raise ValueError((seed, count))
    out = bytearray(HEADER.pack(b"OTRP", 1, 16, seed, count))
    for i in range(count):
        choice, who, x, y = (seed * pow(48271, 4 * i + j, MODULUS) % MODULUS
                             for j in (1, 2, 3, 4))
        if i < 16:
            tick, kind, subject = 0, 1, i
        elif i < 24:
            tick, kind, subject = 0, 2, i - 16
        else:
            group, slot = divmod(i - 24, 3)
            tick = 3 * group + (1, 1, 2)[slot]
            kind = (2, 3, 3, 3, 1, 1, 1, 1, 1, 1)[choice % 10]
            subject = who % (16 if kind == 1 else 8)
        if kind == 1:
            a, b = x % 32, y % 24
        elif kind == 2:
            a = x % 16
            b = (a + 1 + y % 15) % 16
        else:
            a, b = x % 32, 0
        out.extend(EVENT.pack(i + 1, tick, kind, subject, a, b, 0))
    return bytes(out)


def validate(data):
    """Return (count, 0) on success or (first bad slot, reason) on error."""
    if len(data) < HEADER.size:
        return 0, 1
    magic, version, width, seed, count = HEADER.unpack_from(data)
    if magic != b"OTRP":
        return 0, 2
    if version != 1:
        return 0, 3
    if width != EVENT.size:
        return 0, 4
    if not 1 <= seed < MODULUS:
        return 0, 5
    if count > 65535:
        return 0, 6
    size = HEADER.size + EVENT.size * count
    if len(data) != size:
        return 0, 7 if len(data) < size else 8
    stops, routes = set(), set()
    previous = 0
    for slot, record in enumerate(EVENT.iter_unpack(data[HEADER.size:]), 1):
        number, tick, kind, subject, a, b, reserved = record
        if number != slot:
            return slot, 9
        if tick < previous or tick > 65535:
            return slot, 10
        if reserved:
            return slot, 11
        if kind == 1:
            if subject >= 16 or a >= 32 or b >= 24:
                return slot, 13
            stops.add(subject)
        elif kind == 2:
            if subject >= 8 or max(a, b) >= 16 or a == b:
                return slot, 14
            if not {a, b} <= stops:
                return slot, 15
            routes.add(subject)
        elif kind == 3:
            if subject >= 8 or a > 255 or b:
                return slot, 16
            if subject not in routes:
                return slot, 17
        else:
            return slot, 12
        previous = tick
    return count, 0


def cases():
    # Independent live edits. Co-located stops, same-tick dependencies,
    # an endpoint reversal, a large gap and both timetable extremes are legal.
    rows = [
        (1, 0, 1, 0, 31, 23, 0),
        (2, 0, 1, 15, 31, 23, 0),
        (3, 0, 2, 7, 0, 15, 0),
        (4, 1, 3, 7, 255, 0, 0),
        (5, 1, 2, 7, 15, 0, 0),
        (6, 65535, 3, 7, 0, 0, 0),
    ]
    header = HEADER.pack(b"OTRP", 1, 16, 9, len(rows))
    sample = header + b"".join(EVENT.pack(*row) for row in rows)
    yield "live", sample, (6, 0)
    for n in range(16):
        yield f"header-{n}", sample[:n], (0, 1)
        yield f"tail-{n}", sample[:-16 + n], (0, 7)
    yield "extra-byte", sample + b"\0", (0, 8)
    yield "extra-record", sample + sample[-16:], (0, 8)
    for index, value, reason in [
        (0, b"PRTO", 2), (1, 0, 3), (1, 2, 3), (2, 15, 4), (2, 272, 4),
        (3, 0, 5), (3, MODULUS, 5), (3, 2**32 - 1, 5), (4, 65536, 6),
    ]:
        fields = list(HEADER.unpack(header))
        fields[index] = value
        yield f"field-{index}-{value}", HEADER.pack(*fields) + sample[16:], (0, reason)
    for slot, field, value, reason in [
        (1, 0, 0, 9), (2, 0, 1, 9), (3, 0, 4, 9), (6, 0, 2**32 - 1, 9),
        (5, 1, 0, 10), (6, 1, 65536, 10), (6, 1, 2**32 - 1, 10),
        (1, 6, 1, 11), (3, 6, 1, 11), (4, 6, 256, 11),
        (1, 2, 0, 12), (3, 2, 4, 12), (4, 2, 255, 12),
        (1, 3, 16, 13), (1, 4, 32, 13), (1, 5, 24, 13),
        (3, 3, 8, 14), (3, 4, 16, 14), (3, 5, 16, 14), (3, 4, 15, 14),
        (3, 4, 1, 15), (3, 5, 1, 15),
        (4, 3, 8, 16), (4, 4, 256, 16), (4, 5, 1, 16), (4, 3, 6, 17),
    ]:
        fields = list(rows[slot - 1])
        fields[field] = value
        data = bytearray(sample)
        EVENT.pack_into(data, 16 * slot, *fields)
        yield f"event-{slot}-{field}-{value}", bytes(data), (slot, reason)
    # A later valid record cannot supply an earlier missing stop or hide
    # a bad ID. The first fault wins even across several errors.
    bad = bytearray(sample)
    EVENT.pack_into(bad, 32, 2, 0, 2, 7, 0, 15, 0)
    EVENT.pack_into(bad, 48, 3, 0, 1, 15, 0, 0, 0)
    yield "forward-reference", bytes(bad), (2, 15)
    EVENT.pack_into(bad, 16, 0, 65536, 255, 255, 0, 0, 255)
    yield "first-fault", bytes(bad), (1, 9)


def prepare(directory):
    directory.mkdir()
    fixture = (HERE / "v1.bin").read_bytes()
    digest = hashlib.sha256(fixture).hexdigest()
    if (HERE / "SHA256SUMS").read_text() != f"{digest}  v1.bin\n":
        raise AssertionError("fixture hash changed")
    if fixture != generate(42, 10000):
        raise AssertionError("fixture differs from independent generation")
    tests = []

    def add(name, data, expected, seed=None):
        actual = validate(data)
        if actual != expected:
            raise AssertionError((name, expected, actual))
        path = f"{len(tests)}.bin"
        (directory / path).write_bytes(data)
        number, reason = actual
        tests.append(dict(name=name, path=path, number=number, reason=reason, seed=seed))

    add("fixture", fixture, (10000, 0), 42)
    add("repeat", fixture, (10000, 0), 42)
    for seed, count in [(1, 0), (1, 1), (42, 24), (MODULUS - 1, 25)]:
        add(f"seed-{seed}-{count}", generate(seed, count), (count, 0), seed)
    full = generate(777, 65535)
    add("capacity", full, (65535, 0), 777)
    add("over-capacity", full + b"\0", (0, 8))
    add("last-reserved", full[:-1] + b"\x80", (65535, 11))
    for case in cases():
        add(*case)
    (directory / "cases.json").write_text(json.dumps(tests))
    print(f"v1.bin  {len(fixture)} bytes  {digest}")


def native(directory, command):
    def check(name, args, expected, status=0, source=None):
        proc = subprocess.run([*command, *args], stdin=source or subprocess.DEVNULL,
                              stdout=subprocess.PIPE, timeout=60)
        if (proc.returncode, proc.stdout) != (status, expected):
            raise AssertionError((name, args, proc.returncode, proc.stdout[:80],
                                  status, expected[:80]))

    tests = json.loads((directory / "cases.json").read_text())
    for test in tests:
        path = directory / test["path"]
        name, number, reason = test["name"], test["number"], test["reason"]
        if test["seed"] is not None:
            check(name, ["generate", str(test["seed"]), str(number)], path.read_bytes())
        line = f"err {number} {reason}\n" if reason else f"ok {number}\n"
        with path.open("rb") as source:
            check(name, ["check"], line.encode(), int(bool(reason)), source)
    for args in [[], ["check", "extra"], ["generate", "42"],
                 ["generate", "", "0"], ["generate", "42", "1x"],
                 ["generate", "0", "0"], ["generate", "2147483647", "1"],
                 ["generate", "42", "65536"], ["generate", "1", "00000000001"]]:
        check("arguments", args, b"", 2)
    print(f"{command[-1]} passed {len(tests)} replay cases and CLI checks")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        prepare(Path(sys.argv[1]))
    else:
        native(Path(sys.argv[1]), sys.argv[2:])
