"""Compare Oil bit patterns, scale, output text and errors to Python Decimal."""

from decimal import (
    Decimal, ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_EVEN,
    ROUND_HALF_UP, localcontext,
)
from itertools import permutations, product
from random import Random
import re
import subprocess
import sys


MIN = -(1 << 63)
MAX = (1 << 63) - 1
MASK = (1 << 64) - 1
BIAS = 10**12
SCALES = range(19)
MODES = (None, ROUND_DOWN, ROUND_FLOOR, ROUND_CEILING, ROUND_HALF_UP, ROUND_HALF_EVEN)


def spelling(units, scale):
    return format(Decimal(units).scaleb(-scale), "f")


def encoded(value):
    # An exact operation on Decimals preserves the larger operand scale.
    scale = max(0, -value.as_tuple().exponent)
    if scale > 18:
        return f"scale{scale}"
    units = value.scaleb(scale)
    if not MIN <= units <= MAX:
        return f"overflow{scale}"
    if not units:
        value = abs(value)
    return f"{int(units) & MASK}/{scale}/{value:.{scale}f}"


def parse(text):
    raw = text.encode()
    if len(raw) > 64:
        return [f"length{len(raw)}"]
    whole = re.match(rb"[+-]?[0-9]+", raw)
    if not whole:
        return ["syntax1" if raw.startswith((b"+", b"-")) else "syntax0"]
    end = whole.end()
    if raw[end:end + 1] == b".":
        end += 1
        fraction = re.match(rb"[0-9]+", raw[end:])
        if not fraction:
            return [f"syntax{end}"]
        end += fraction.end()
    if end != len(raw):
        return [f"syntax{end}"]
    value = Decimal(text)
    result = encoded(value)
    if result.startswith(("scale", "overflow")):
        return [result]
    return [result, encoded(value.normalize())]


def parts(n, scale):
    if scale > 18:
        return [f"scale{scale}"] * 3
    signed = n if n <= MAX else n - (1 << 64)
    return [encoded(Decimal(x).scaleb(-scale)) for x in (signed, n, -n)]


def pair(left, right):
    a, b = Decimal(left), Decimal(right)
    return [str(int(a.compare(b)) + 1), encoded(a + b), encoded(a - b)]


def total(*terms):
    return [encoded(sum(map(Decimal, terms)))]


def rounded(text, scale, fixed=False):
    if scale > 18:
        return [f"scale{scale}"] * len(MODES)
    value = Decimal(text)
    quantum = Decimal(1).scaleb(-scale)
    results = []
    for mode in MODES:
        answer = value.quantize(quantum, rounding=mode or ROUND_DOWN)
        if mode is None and answer != value:
            result = f"inexact{scale}"
        elif fixed:
            code = BIAS + int(answer.scaleb(6))
            result = str(code) if 0 <= code <= 2 * BIAS else "overflow6"
        else:
            result = encoded(answer)
        results.append(result)
    return results


def from_fixed(code):
    if code > 2 * BIAS:
        return [f"fixed{code}"]
    return [encoded(Decimal(code - BIAS).scaleb(-6))]


def texts(rng):
    yield from ("", "+", "-", ".", ".0", "+.1", "-.0", "1.", "-0.", "1..0",
                "1.2.3", "++1", "-+1", "0-0", " 1", "0 ", "3\n", "2\t3",
                "١", "−2", "00.５", "4,000", "0x1", "_7", "1e3", "NaN",
                "inf", "0" * 64, "0" * 65, "9" * 64, "1" * 63 + "!", "9" * 65,
                "0." + "0" * 19, "+" + "0" * 43 + "1." + "9" * 18,
                "1." + "0" * 60 + "x", "-" + "0" * 43 + "9.223372036854775808")
    for sign, whole, fraction in product(
        ("", "-", "+"), ("0", "000", "1", "010", "9999999999999999999"),
        ("", ".00", ".01", ".123456", "." + "0" * 17 + "1", "." + "1" * 19),
    ):
        yield sign + whole + fraction
    for scale, n in product(SCALES, (MIN - 1, MIN, MIN + 1, -1, 0, 1, MAX - 1, MAX, MAX + 1, MASK, MASK + 1)):
        yield spelling(n, scale)
    for _ in range(1200):
        value = spelling(rng.randint(MIN, MAX), rng.choice(SCALES))
        yield value
        at = rng.randrange(len(value) + 1)
        yield value[:at] + rng.choice(("0", "+", ".", "-", " ", "e", "é")) + value[at:]


def operand(rng):
    return spelling(rng.randint(MIN, MAX), rng.choice(SCALES))


def pairs(rng):
    edges = [spelling(n, scale) for n, scale in product((MIN, -1, 0, 1, MAX), (0, 2, 6, 18))]
    yield from product(edges, repeat=2)
    # Aligning the first coefficient alone would overflow the signed word.
    for a, b in product((10**18, MASK // 10, MASK // 10 + 1), (MIN, MAX)):
        for sign in (1, -1):
            yield spelling(a * sign, 0), spelling(b, 1)
    for i, j in product(SCALES, repeat=2):
        yield spelling(10**i, i), spelling(10**j, j)
        yield spelling(-10**i, i), spelling(-10**j, j)
        yield spelling(rng.randint(MIN, MAX), i), spelling(rng.randint(MIN, MAX), j)
    for _ in range(1600):
        yield operand(rng), operand(rng)


def roundings(rng):
    for source, target in product(SCALES, repeat=2):
        for n in (MIN, -1, 0, 1, MAX, rng.randint(MIN, MAX)):
            yield spelling(n, source), target
        if target < source:
            factor = 10 ** (source - target)
            # Both signs, both parities, immediately below/at/above half.
            for sign, whole, extra in product((-1, 1), (0, 1, 2, 3), (-1, 0, 1)):
                n = sign * (whole * factor + factor // 2 + extra)
                yield spelling(n, source), target
        elif target > source:
            limit = MAX // 10 ** (target - source)
            for n in (limit, limit + 1, -limit, -limit - 1):
                yield spelling(n, source), target
    for text in ("0", "-0.00", "9.995", "-9.995", "1.24501", "-1.25499", "-2.5000"):
        for scale in (0, 2, 19, MASK):
            yield text, scale


def sums(rng):
    for terms in (
        (str(MIN), str(MAX), "0.000000000000000001"),
        (str(MAX), str(MAX), str(-MAX)),
        (str(MIN), str(MIN), str(MAX)),
        ("922337203685477580.7", "0.1", "-0.1"),
        ("-0.9999", "-0.0001", "1.00000"),
    ):
        yield from permutations(terms)
    for _ in range(600):
        a = rng.randint(-MAX, MAX)
        terms = [str(a), str(-a), operand(rng)]
        rng.shuffle(terms)
        yield tuple(terms)
        yield operand(rng), operand(rng), operand(rng)


def long_sums(rng):
    for n in (MIN, MAX):
        yield (str(n),) * 16
    for _ in range(300):
        terms = []
        for _ in range(7):
            n = rng.randint(-MAX, MAX)
            scale = rng.choice(SCALES)
            terms.extend((spelling(n, scale), spelling(-n, scale)))
        terms.extend((operand(rng), operand(rng)))
        rng.shuffle(terms)
        yield tuple(terms)


def coordinates(rng):
    for sign, ticks, extra in product((-1, 1), (0, 1, BIAS - 1, BIAS, BIAS + 1), (0, 4, 5, 6, 9)):
        yield spelling(sign * (ticks * 10 + extra), 7)
    yield from (spelling(MIN, 0), spelling(MAX, 0))
    for _ in range(500):
        yield operand(rng)


def check(command, op, oracle, inputs):
    cases = list(inputs)
    stride = len(cases[0])
    count = 0
    for offset in range(0, len(cases), 128):
        batch = cases[offset:offset + 128]
        args = [str(v) for case in batch for v in case]
        proc = subprocess.run([*command, op, str(stride), *args], text=True,
                              capture_output=True, timeout=30)
        lines = proc.stdout.splitlines()
        if proc.returncode or proc.stderr or len(lines) != len(batch):
            raise AssertionError(f"{op} batch {offset}: exit {proc.returncode}, "
                                 f"{len(lines)} rows for {len(batch)} cases, {proc.stderr!r}")
        for case, line in zip(batch, lines):
            expected = oracle(*case)
            if line.split() != expected:
                raise AssertionError(f"{op}{case!r} gave {line!r}, expected {expected!r}")
            count += len(expected)
    print(f"  {op:10} {len(cases):5} cases  {count:6} results")
    return count


def verify(command):
    rng = Random(82730)
    words = (0, 1, 10, MAX - 1, MAX, MAX + 1, MAX + 2, MASK - 1, MASK)
    codes = [0, 1, BIAS - 1, BIAS, BIAS + 1, 2 * BIAS, 2 * BIAS + 1, MASK]
    codes.extend(rng.randint(0, 2 * BIAS) for _ in range(500))
    count = check(command, "parse", parse, ((x,) for x in texts(rng)))
    count += check(command, "parts", parts, product(words, (*SCALES, 19, MASK)))
    count += check(command, "pair", pair, pairs(rng))
    count += check(command, "round", rounded, roundings(rng))
    count += check(command, "sum", total, sums(rng))
    count += check(command, "sum", total, long_sums(rng))
    count += check(command, "to_fixed", lambda x: rounded(x, 6, True), ((x,) for x in coordinates(rng)))
    count += check(command, "from_fixed", from_fixed, ((n,) for n in codes))
    print(f"Verified {count:,} decimal results")


if __name__ == "__main__":
    with localcontext() as context:
        # Covers every 64-byte input and exact alignment of all summands.
        context.prec = 100
        verify(sys.argv[1:])
