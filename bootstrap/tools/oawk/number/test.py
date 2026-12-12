"""Generate standalone Oil test callers, using GNU awk and binary64 as oracles."""
from pathlib import Path
import math
import random
import struct
import sys

out = Path(sys.argv[1])
rng = random.Random(4608)


def bits(x):
    return int.from_bytes(struct.pack(">d", x), "big")


def value(n):
    return struct.unpack(">d", n.to_bytes(8, "big"))[0]


def build(name, calls):
    source = ["fn main()->unit needs {native,stdout} {"]
    expected = []
    for expr, result in calls:
        source.append(f"    print({expr});")
        expected.append(str(result))
    source.append("}")
    (out / (name + ".oil")).write_text("\n".join(source) + "\n")
    (out / (name + ".expected")).write_text("\n".join(expected) + "\n")
    print(f"{name}: {len(expected)} checks")


def constructors():
    maximum = 2**64 - 1
    for x in [0, 1, 2, 17, 2**32, 2**53 - 1, 2**53, 2**53 + 1, 2**53 + 3, maximum]:
        yield f"an_uint({x})", bits(float(x))
    for _ in range(128):
        x = rng.getrandbits(64)
        yield f"an_uint({x})", bits(float(x))
    numbers = [0.0, -0.0, 5e-324, 1e-308, -0.99, 1.5, -23.75, 123e99, -1.5e-90]
    numbers += [value(rng.randrange(0, bits(math.inf))) * rng.choice((-1, 1)) for _ in range(120)]
    for a, b in zip(numbers, reversed(numbers)):
        yield f"an_cmp({bits(a)},{bits(b)})", 0 if a < b else 1 if a == b else 2
        yield f"an_index({bits(a)})", min(maximum, max(0, int(a)))
        yield f"an_int({bits(a)})", bits(math.copysign(int(a), a))
        yield f"an_abs({bits(a)})", bits(abs(a))
        yield f"an_neg({bits(a)})", bits(-a)


build("conversions", constructors())


def arithmetic(op, operation):
    near = [0.0, -0.0, 5e-324, 1e-307, 2.0**-1022, 1.0, -1.5, 0.1, 1e100, 1.79e308]
    pairs = [(a, b) for a in near for b in near]
    pairs += [(1.0, 2.0**-53), (1.0 + 2.0**-52, 2.0**-53),
              (1.0, -(1.0 - 2.0**-53)), (1.234567891, -1.23456789)]
    for _ in range(400):
        a, b = (value(rng.randrange(bits(math.inf))) * rng.choice((-1, 1)) for i in range(2))
        pairs.append((a, b))
    for a, b in pairs:
        if b == 0 and op in ("div", "mod"):
            continue
        result = operation(a, b)
        yield f"an_{op}({bits(a)},{bits(b)})", bits(result)


build("add", arithmetic("add", lambda a, b: a + b))
build("sub", arithmetic("sub", lambda a, b: a - b))
build("mul", arithmetic("mul", lambda a, b: a * b))
build("div", arithmetic("div", lambda a, b: a / b))
build("mod", arithmetic("mod", math.fmod))
