"""Generate standalone Oil test callers, using GNU awk and binary64 as oracles."""
from pathlib import Path
import math
import os
import subprocess
import random
import struct
import sys

out = Path(sys.argv[1])
rng = random.Random(4608)


def bits(x):
    return int.from_bytes(struct.pack(">d", x), "big")


def value(n):
    return struct.unpack(">d", n.to_bytes(8, "big"))[0]


def build(name, calls, helpers=''):
    source = [helpers, "fn main()->unit needs {native,stdout} {"]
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


def gawk(program, records):
    values = "\n".join(records) + "\n"
    return subprocess.check_output(["gawk", program], input=values, text=True,
                                   env={**os.environ, "LC_ALL": "C"}).splitlines()


parse_helpers = """
fn parse(s:bytes)->u64 needs {native} {
    let n = len(s);
    for i in range(n) { let stored = put_cell(i,byte_or(s,i,0)); };
    an_parse(0,n)
}
"""


def parsing():
    samples = ["0", "-0", "  +00420 ", ".8", "-.5E3", "2e-10", "7.", ".0", "-442.50",
               "000", "  8.0e+007", "1e-323", "5e-324", "1.1e-325", "1.234567890123456789",
               "2.2250738585072014e-308", "1.7976931348623157e308", "9007199254740993",
               "0.4999999999999999722444243843710864894092082977294921875",
               "0.4999999999999999722444243843710864894092082977294921874",
               "0.4999999999999999722444243843710864894092082977294921876",
               "0." + "0" * 1100 + "1e1100", "16" + "0" * 812 + "1e-813"]
    for _ in range(220):
        digits = str(rng.randrange(1, 10 ** rng.randrange(2, 48)))
        samples.append(f"{rng.choice(['-', '+', ''])}0.{digits}e{rng.randint(-325, 308)}")
    for width in range(1, 21):
        samples.extend(["9" * width, "0" * width, "1" + "0" * (width - 1)])
    prefixes = [("", 0), (" ", 0), ("+", 0), (".", 0), ("e9", 0), ("003x", 3), ("12.e+", 12),
                ("12e-2 s", 0.12), ("+2e", 2), ("-.4x", -0.4), ("3 4", 3), ("0xFF", 0),
                ("  -0xF", 0), ("-0x", 0), ("-00xa", -0.0),
                ("1X23456789012345678", 1), ("999999999999999999x", float("9" * 18)),
                ("99e++12", 99), ("123.45.67", 123.45)]
    values = [(s, float(s)) for s in samples] + prefixes
    flags = gawk('{print (typeof($0) == "strnum")}', [s for s, _ in values])
    for (s, expected), flag in zip(values, flags, strict=True):
        yield f'parse("{s}")', bits(expected)
        yield "an_error()", 0
        yield "an_strnum_as_number()", flag
    for text in ("1e309", "1.8e308", "1e999999999999999999999"):
        yield f'parse("{text}")', 0
        yield "an_error()", 2
    for call in ("an_parse(4194305,0)", "an_parse(4194304,1)", "an_parse(1,18446744073709551615)"):
        yield call, 0
        yield "an_error()", 4


parse_helpers += """
fn an_strnum_as_number()->u64 needs {native} {
    if an_strnum() {1} else {0}
}
"""
build("parse", parsing(), parse_helpers)


def formatting():
    corpus = ["0", "-0", "-0.125", "0.000099999995", "0.0001", "0.00001", "9.999999",
              "9.999995", "999999.7", "-2.675", "12.015625", "5e-324", "1e-100",
              "0.3333333333333333", "0.5", "1.5", "2.5", "3.5", "1e20",
              "9007199254740993", "1.7976931348623157e308"]
    for _ in range(50):
        corpus.append(f"{rng.uniform(-1, 1):.16g}e{rng.randint(-309, 308)}")
    corpus.extend(["-1", "255", "-2.5", "65535", "123456789", "9223372036854775808",
                   "-9223372036854775808", "18446744073709551616"])
    calls, lines = [], []
    directives = [("d", 1), ("d", 0), ("d", 5), ("f", 0), ("f", 2), ("f", 18),
                  ("E", 6), ("e", 0), ("e", 17), ("G", 4), ("g", 0), ("g", 6), ("g", 17)]
    directives += [("u", 1), ("u", 0), ("o", 3), ("x", 0), ("x", 6), ("X", 16)]
    directives += [("#f", 0), ("#F", 2), ("#e", 0), ("#E", 4), ("#g", 0), ("#g", 3), ("#G", 6)]
    directives += [("a", 19), ("A", 19), ("a", 0), ("a", 3), ("A", 13), ("A", 18),
                   ("#a", 0), ("#a", 19), ("#A", 2)]
    for specifier, precision in directives + [("", 0)]:
        kind = specifier.lstrip("#")
        alt = kind != specifier
        fmt = ('%#.' if alt else '%.') + str(precision) + kind
        if precision == 19:
            fmt = '%' + specifier
        default = not kind
        native = '{print $1+0}' if default else '{printf "' + fmt + '\\n", $1}'
        inputs = list(corpus)
        if default or kind in ("d", "i"):
            for k in range(1, 21):
                ten = 10.0 ** k
                inputs.extend([str(math.nextafter(ten, 0)), str(ten), str(-ten), str(math.nextafter(ten, math.inf))])
            inputs.extend([str(2**64 - 2048), str(2**64), str(1 - 2**64)])
        expected = gawk(native, inputs)
        for s, line in zip(inputs, expected, strict=True):
            x = bits(float(s))
            func = "an_render_alt" if alt else "an_render"
            api = f"an_format({x},0)" if default else f"{func}({x},0,{ord(kind)},{precision})"
            calls.append(f"show({api});")
            lines.append(line)
    header = """
fn show(n:u64)->unit needs {native,stdout} {
    if an_error()!=0 { let stopped=fault("format error",an_error()); };
    let written=write_cells(0,n);
    let lf=emit_byte(10);
}
fn main()->unit needs {native,stdout} {
"""
    (out / "format.oil").write_text(header + "\n".join(calls) + "\n}\n")
    (out / "format.expected").write_text("\n".join(lines) + "\n")
    print(f"format: {len(calls)} native comparisons")


formatting()


def roots():
    samples = [0.0, -0.0, 5e-324, 2.0**-1022, 1, 2, 3, 4, 1.7976931348623157e308]
    samples += [value(rng.randrange(bits(math.inf))) for _ in range(500)]
    for v in samples:
        yield f"an_math(113,{bits(v)})", bits(math.sqrt(v))


def operators():
    for op, a, b, c in [("+", 7, -4, 3), ("-", 1, 2, -1), ("*", -1.25, 2, -2.5),
                         ("/", 5, 3, 5/3), ("%", -5, 3, -2), ("^", -3, 3, -27),
                         ("^", 2, -3, 0.125), ("^", 0, 0, 1), ("^", 0.5, 1074, 5e-324),
                         ("^", 0, 3, 0), ("^", -2, -4, 1/16)]:
        yield f"an_binary({ord(op)},{bits(a)},{bits(b)})", bits(c)
        yield "an_error()", 0
    for op, a, b, error in [("/", 1, 0, 1), ("%", 1, -0.0, 1), ("^", 0, -2, 1),
                             ("*", 1e300, 1e20, 2), ("^", 2, 1024, 2), ("?", 1, 1, 3)]:
        yield f"an_binary({ord(op)},{bits(a)},{bits(b)})", 0
        yield "an_error()", error
    yield f"an_math(113,{bits(-1)})", 0
    yield "an_error()", 3
    yield f"an_math(105,{bits(-3.5)})", bits(-3)
    yield "an_error()", 0


build("roots", roots())
build("operators", operators())


def native_numeric(name, rows):
    instructions, expected = [], []
    for program, samples, operation in rows:
        lines = gawk('{printf "%.10g\\n",' + program + '}', samples)
        for sample, line in zip(samples, lines, strict=True):
            args = [bits(float(n)) for n in sample.split()]
            instructions.append(f"show({operation(*args)});")
            expected.append(line)
    helper = """
fn show(x:u64)->unit needs {native,stdout} {
    if an_error()!=0 { let ignored=fault("number error",an_error()); };
    let count=an_render(x,0,103,10);
    let written=write_cells(0,count);
    let lf=emit_byte(10);
}
fn main()->unit needs {native,stdout} {
"""
    (out / (name + ".oil")).write_text(helper + "\n".join(instructions) + "\n}\n")
    (out / (name + ".expected")).write_text("\n".join(expected) + "\n")
    print(f"{name}: {len(expected)} native comparisons")


def specials():
    for kind, v, code in [("l", 0, 3), ("l", -1, 3), ("e", 1e3, 2), ("e", 710, 2),
                          ("e", -99999, 0), ("?", 1, 3)]:
        yield f"an_math({ord(kind)},{bits(v)})", 0
        yield "an_error()", code
    for a, b, code in [(-1, 0.5, 3), (0, 0.5, 0), (0, -0.5, 1)]:
        yield f"an_binary(94,{bits(a)},{bits(b)})", 0
        yield "an_error()", code


build("specials", specials())
log_samples = ["1", "5e-324", "1.7976931348623157e308", "1.0000000000000002", "0.9999999999999999",
               "0.5", "1.41", "2", "10", "42", "123.456"]
log_samples += [str(10 ** rng.uniform(-306, 307)) for _ in range(70)]
exp_samples = ["0", "-1", "1", "0.5", "-0.5", "-745", "-744", "709.7", "4.5e-10"]
exp_samples += [str(rng.uniform(-740, 709)) for _ in range(70)]
powers = ["-3 2", "3 -5", "9 0.5", "0.5 -1.5", "27 0.3333333333333333",
          "2 10.5", "2 -1023", "2 -1024", "2 -1074", "0.5 1074", "3 0", "0 0", "0 0.5", "1 -9.3"]
powers += [f"{rng.uniform(.1, 100)} {rng.uniform(-60, 60)}" for _ in range(100)]
native_numeric("math", [
    ("log($1)", log_samples, lambda x: f"an_math(108,{x})"),
    ("exp($1)", exp_samples, lambda x: f"an_math(101,{x})"),
    ("$1 ^ $2", powers, lambda x, y: f"an_binary(94,{x},{y})"),
])


def phase_limbs():
    """Independently regenerate the fixed-point constant by Machin's identity."""
    from decimal import Decimal, localcontext
    import re

    with localcontext() as context:
        context.prec = 448

        def inverse_tangent(n):
            x = Decimal(1) / n
            total = term = x
            k = 3
            while True:
                term *= -(x * x)
                new = total + term / k
                if new == total:
                    return total
                total = new
                k += 2

        pi = 16 * inverse_tangent(5) - 4 * inverse_tangent(239)
        constant = int((1 << 1281) / pi)
    module = Path(__file__).resolve().parent.parent / "number.oil"
    limbs = re.findall(r"an_set\((34030\d\d), (\d+)\);", module.read_text())
    assert len(limbs) == 40
    for index, (address, limb) in enumerate(limbs):
        assert int(address) == 3403000 + index
        assert int(limb) == (constant >> (index * 32)) & 0xffffffff


phase_limbs()
angles = ["0", "-0", "5e-324", "-1e-308", "0.3", "1.3", "-1.5", "1e15", "1e34", "1e59", "1.7976931348623157e308"]
for k in (1, 2, 3, 7, 16, 100, 1 << 30, 1 << 60, 1 << 256, 1 << 1022):
    angle = math.pi * k / 2
    angles.extend(map(str, [angle, -angle, math.nextafter(angle, 0), math.nextafter(angle, math.inf)]))
for _ in range(140):
    angles.append(str(value(rng.randrange(bits(math.inf))) * rng.choice((-1, 1))))
points = [f"{y} {x}" for y in (-1, "-0", 0, 1) for x in (-1, "-0", 0, 1)]
points += [f"{rng.uniform(-50,50)} {rng.uniform(-50,50)}" for _ in range(90)]
native_numeric("trig", [
    ("sin($1)", angles, lambda x: f"an_math(115,{x})"),
    ("cos($1)", angles, lambda x: f"an_math(99,{x})"),
    ("atan2($1,$2)", points, lambda y, x: f"an_atan2({y},{x})"),
])


def output_bounds():
    for call, code in [
        ("an_format(0,4193920)", 0),
        ("an_format(0,3399616)", 0),
        ("an_format(0,3399617)", 4),
        ("an_format(0,3409999)", 4),
        ("an_format(0,3410000)", 0),
        ("an_render(0,18446744073709551615,111,1)", 4),
        ("an_format(0,4193921)", 4),
        ("an_format(0,3399999)", 4),
        ("an_render(0,3400000,120,1)", 4),
        ("an_render(0,0,106,1)", 3),
        ("an_render(0,0,102,19)", 3),
        ("an_render(0,0,120,19)", 3),
        ("an_render(0,0,97,20)", 3),
        ("an_render_alt(0,3400000,65,0)", 4),
        (f"an_render({bits(math.inf)},0,97,0)", 2),
        ("an_render(0,0,103,6)", 0),
    ]:
        yield call, 0 if code else 1
        yield "an_error()", code


    for start, length, error in [
        (4194304, 0, 0), (3400000, 0, 0), (3400100, 0, 0), (3399999, 1, 0),
        (3399999, 2, 4), (0, 3410000, 4), (3409999, 1, 4), (3410000, 1, 0),
        (18446744073709551615, 2, 4),
    ]:
        yield f"an_parse({start},{length})", 0
        yield "an_error()", error
        yield "an_strnum_as_number()", int(start == 3410000)  # The formatter wrote a zero here.


build("bounds", output_bounds(), parse_helpers)


def bitwise():
    operands = [0, -0.0, 0.5, 1.9, 3, 7, 255, 2**53 - 1, 2**53, 2**63, 2**64, 1e100]
    pairs = [(x, y) for x in operands for y in (0, 1, 2, 3, 56.5, 63, 64, 65)]
    pairs += [(rng.getrandbits(64), rng.getrandbits(64)) for _ in range(48)]
    records = [f"{x} {y}" for x, y in pairs]
    for symbol, expression in [("&", "and($1,$2)"), ("|", "or($1,$2)"), ("^", "xor($1,$2)"),
                               ("<", "lshift($1,$2)"), (">", "rshift($1,$2)"), ("~", "compl($1)")]:
        lines = gawk('{printf "%.17g\\n",' + expression + '}', records)
        for (x, y), line in zip(pairs, lines, strict=True):
            yield f"an_bits({ord(symbol)},{bits(x)},{bits(y)})", bits(float(line))
    for symbol, x, y in [("&", -0.1, 2), ("|", 1, -2), ("^", -2, 4), ("~", -1, 0),
                         ("<", 1, -3), (">", -5, 2), ("?", 5, 7)]:
        yield f"an_bits({ord(symbol)},{bits(x)},{bits(y)})", 0
        yield "an_error()", 3
    yield f"an_bits(126,0,{bits(-1)})", bits(2**53 - 1)
    yield "an_error()", 0


build("bitwise", bitwise())


def strtonum():
    samples = ["", "0", "010", " 010", "010 ", "-010", "+010", "009", "078", "077.2",
               "012e2", "0xff", "0xg", "0x-1", "0XcaFE", "077bad", "0123x9", "  0xff",
               "-0xff", "+0xff", "0xff ", "10e-1a", "0xFFFFFFFFFFFFFFFFFF", "0x10000000000000000",
               "00312", "00x10", "010.", "010psi", "010ex", "010e", "010p", "010x9", "017 .5",
               "077a99", "077b", "00e5", "012_3", "007e+1x", "012.3hours", "07778a", "0X"]
    for _ in range(128):
        n = rng.getrandbits(rng.randrange(1, 1023))
        samples += [f"0{n:o}", f"0x{n:X}"]
    samples += ["0x1p2", "0xA.p0", "0x.1p+8", "0x1.23p-4", "0x1p", "0x1.8p+", "0xp4",
                "0x1.8p+9suffix", "0x1p-1074", "0X1.8P-1075", "0x1p-1075", "0x1p-8500",
                "0x1.fffffffffffffp1023", "0x1.00000000000008p0", "0x1.00000000000018p0",
                "0x1.0000000000000800000000000001p0", "0x" + "A" * 900 + "p-3600",
                "0x." + "0" * 1000 + "8p4003"]
    for _ in range(120):
        n = rng.getrandbits(rng.randrange(1, 200))
        samples.append(f"0x{n:x}.{rng.getrandbits(64):016x}p{rng.randint(-1200, 800)}")
    expected = gawk('{printf "%.17g\\n",strtonum($0 "")}', samples)
    for sample, line in zip(samples, expected, strict=True):
        yield f'parse_radix("{sample}")', bits(float(line))
        yield "an_error()", 0
    for sample in ("0x1.8", "0xA.", "0X1.23Z"):
        yield f'parse_radix("{sample}")', 0
        yield "an_error()", 3
    for sample in ["0x" + "F" * 266, "0" + "7" * 355, "0x1p1024", "0x1.8p99999999999999"]:
        yield f'parse_radix("{sample}")', 0
        yield "an_error()", 2
    for start, size, error in [(4194304, 0, 0), (3400000, 1, 4), (4194303, 2, 4)]:
        yield f"an_strtonum({start},{size})", 0
        yield "an_error()", error


build("radix", strtonum(), parse_helpers.replace("fn parse(", "fn parse_radix(")
                                      .replace("an_parse(0,n)", "an_strtonum(0,n)"))


def calculations():
    # Exercise the public functions together. Source values reach Oil as
    # decimal strings, bypassing Python's conversion to the test bit pattern.
    records = ["2 3", "-0.125 -2", "0 5.25", "45.6 .5", "-42 -1", "003 05",
               "-2e-42 3.1e70", "9007199254740993 0.25", "1.0000000000000002 1"]
    for _ in range(100):
        records.append(f"{rng.uniform(-100, 100):.15g}e{rng.randint(-140, 140)} "
                       f"{rng.uniform(-100, 100):.15g}e{rng.randint(-140, 140)}")
    powers = ["0 0", "0.5 20", "-0.5 9", "-2 -6", "2.5 20", "7.75 -3", "9 0.5", "6.3 4.02"]
    calls, expected = [], []
    for op in "+-*/%^":
        samples = powers if op == "^" else records
        lines = gawk("{print $1 " + op + " $2}", samples)
        for record, line in zip(samples, lines, strict=True):
            x, y = record.split()
            calls.append(f'    calculate("{x}",{ord(op)},"{y}");')
            expected.append(line)
    driver = parse_helpers + """
fn calculate(left: bytes, op: u64, right: bytes) -> unit needs { native, stdout } {
    let a = parse(left);
    if an_error() != 0 || !an_strnum() { let bad = fault("left argument", an_error()); };
    let b = parse(right);
    if an_error() != 0 || !an_strnum() { let bad = fault("right argument", an_error()); };
    let answer = an_binary(op, a, b);
    if an_error() != 0 { let bad = fault("calculation", an_error()); };
    let n = an_format(answer, 0);
    if an_error() != 0 { let bad = fault("format", an_error()); };
    let count = write_cells(0, n);
    let newline = emit_byte(10);
}
fn main() -> unit needs { native, stdout } {
"""
    (out / "calculate.oil").write_text(driver + "\n".join(calls) + "\n}\n")
    (out / "calculate.expected").write_text("\n".join(expected) + "\n")
    print(f"calculate: {len(expected)} native comparisons")


calculations()


def roundtrips():
    numbers = [0, -0.0, 5e-324, 2.0**-1022, 1.7976931348623157e308, -1.7976931348623157e308]
    for power in (-300, -120, -15, -4, 0, 5, 7, 15, 17, 110, 307):
        n = 10.0**power
        numbers.extend([n, -n, math.nextafter(n, 0), math.nextafter(n, math.inf)])
    numbers.extend(value(rng.randrange(bits(math.inf))) * rng.choice((-1, 1)) for _ in range(250))
    for n in numbers:
        yield f"roundtrip({bits(n)})", bits(n)


build("roundtrip", roundtrips(), """
fn roundtrip(v: u64) -> u64 needs { native } {
    let left = put_cell(3399615, 111);
    let right = put_cell(3410384, 222);
    let n = an_render(v, 3399616, 103, 17);
    if an_error() != 0 || n == 0 || n > 384 { let bad = fault("render", an_error()); };
    let parsed = an_parse(3399616, n);
    if an_error() != 0 || !an_strnum() { let bad = fault("parse", an_error()); };
    let size = an_render(parsed, 3410000, 103, 17);
    if an_error() != 0 || size != n { let bad = fault("re-render", an_error()); };
    for i in range(size) {
        if cell(wrap_add(3399616, i)) != cell(wrap_add(3410000, i)) {
            let bad = fault("unstable byte", i);
        }
    };
    if cell(3399615) != 111 || cell(3410384) != 222 { let bad = fault("span", n); };
    parsed
}
""")
