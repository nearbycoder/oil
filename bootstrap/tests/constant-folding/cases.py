"""Generate Oil sources and their independent integer and literal oracles."""
import ast
import itertools
import operator
import random
from pathlib import Path
from typing import NamedTuple

MAX = (1 << 64) - 1
MIN_I, MAX_I = -(1 << 63), (1 << 63) - 1
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.floordiv, ast.Mod: operator.mod, ast.BitAnd: operator.and_,
       ast.BitXor: operator.xor, ast.BitOr: operator.or_}
OVERFLOW = {ast.Add: "possible addition overflow", ast.Sub: "possible underflow",
            ast.Mult: "possible multiplication overflow"}


class Invalid(ArithmeticError):
    """The first failing operation and its byte in an ASCII expression."""


def unsigned(text, names):
    """Parse the actual generated spelling, checking *every* subtree."""
    def visit(node):
        if isinstance(node, ast.Name):
            value = names[node.id]
        elif isinstance(node, ast.Constant):
            value = node.value
        else:
            assert isinstance(node, ast.BinOp), text
            left, right = visit(node.left), visit(node.right)
            op = type(node.op)
            try:
                value = OPS[op](left, right)
            except ZeroDivisionError:
                value = None
            if value is None or not 0 <= value <= MAX:
                between = range(node.left.end_col_offset, node.right.col_offset)
                at, = [i for i in between if text[i] in "+-*/%&^|"]
                message = "possible division by zero" if value is None else OVERFLOW[op]
                raise Invalid(message, at)
        assert type(value) is int, text
        if not 0 <= value <= MAX:
            raise Invalid("integer overflow", node.col_offset)
        return value

    return visit(ast.parse(text, mode="eval").body)


def self_test():
    # Oil and Python share precedence for these eight operators. '/' never
    # goes through a float, even for the largest word.
    assert unsigned("A - 6 - 3 | 7 ^ 5 & 3 + 4 * 2", {"A": 17}) == 14
    assert unsigned(f"{MAX} / 3", {}) == 6148914691236517205
    for marked, message in [(f"{MAX}@+1-1", "possible addition overflow"),
                            ("(1@-2)*0", "possible underflow"),
                            ("4294967296@*4294967296%1", "possible multiplication overflow"),
                            ("0*(1@/(3-3))", "possible division by zero"),
                            ("1@%0", "possible division by zero"),
                            (f"0*(@{MAX+1})", "integer overflow")]:
        try:
            unsigned(marked.replace("@", ""), {})
        except Invalid as error:
            assert error.args == (message, marked.index("@")), error
            continue
        raise AssertionError(marked)


class Program(NamedTuple):
    name: str
    files: dict
    literal: str
    output: list


def main(statements):
    return "fn main()->unit needs{stdout}{\n" + "\n".join(statements) + "\n}"


def graph(seed):
    # The generator splits a word and rotates it. The independent model
    # above must recover the same values from the emitted Oil operators.
    files = {"powers": [], "left": ["use powers;"], "right": ["use powers;"],
             "main": ["use left; use right; use left;"]}
    names, checks, plain, calls, literals, output = {}, [], [], [], [], []

    def add(module, name, expr, value):
        assert name not in names and unsigned(expr, names) == value, (name, expr, value)
        names[name] = value
        files[module].append(f"const {name}:u64[0..={MAX}]={expr};")
        # Put the oracle and the computed endpoint on opposite sides.
        # Any difference makes at least one of these intervals empty.
        width = next(w for w in (8, 16, 32, 64) if value < 1 << w)

        def function(endpoint):
            return (f"fn read{name}(x:u{width}[{endpoint}..={value}])"
                    f"->u{width}[{value}..={endpoint}]{{x}}")

        checks.append(function(expr))
        plain.append(function(value))
        calls.append(f"print(read{name}({name}));")
        literals.append(f"print(read{name}({value}));")
        output.append(value)

    rng = random.Random(seed)
    for bit in range(64):
        add("powers", f"P{bit}", f"P{bit-1}*2" if bit else "1", 1 << bit)
    add("powers", "Full", "P63 + (P63 - 1)", MAX)
    for width in (8, 16, 32):
        add("powers", f"Mask{width}", f"Full % P{width}", (1 << width) - 1)
    for side, tag in [("left", "L"), ("right", "R")]:
        previous = tag + "0"
        start = rng.getrandbits(64)
        add(side, previous, str(start), start)
        for i, k in enumerate(rng.sample(range(1, 64), 63), 1):
            x = names[previous]
            low, high = f"{tag}lo{i}", f"{tag}hi{i}"
            remainder = f"{previous} % P{k}" if i % 2 else f"{previous} & P{k} - 1"
            add(side, low, remainder, x & ((1 << k) - 1))
            add(side, high, f"{previous} / P{k}", x >> k)
            salt = tag + str(rng.randrange(i))
            previous = tag + str(i)
            rotated = ((x >> k) | (x << (64 - k))) & MAX
            add(side, previous, f"({high} | {low} * P{64-k}) ^ {salt}", rotated ^ names[salt])
    for i in range(64):
        add("main", f"M{i}", f"L{i} ^ R{i}", names[f"L{i}"] ^ names[f"R{i}"])
        # Exercise the emitted power-of-two instructions too. Preserve
        # runtime operations in the peer and replace just the constants.
        for expr, literal, value in [
            (f"1 * P{i}", f"1 * {1<<i}", 1 << i),
            (f"Full / P{i}", f"{MAX} / {1<<i}", MAX >> i),
            (f"Full % P{i}", f"{MAX} % {1<<i}", (1 << i) - 1),
        ]:
            assert unsigned(expr, names) == unsigned(literal, {}) == value
            calls.append(f"print({expr});")
            literals.append(f"print({literal});")
            output.append(value)
    files["main"].extend([main(calls), *checks])
    return Program(f"graph-{seed}", {key: "\n".join(lines) for key, lines in files.items()},
                   "\n".join([main(literals), *plain]), output)


def small_pairs():
    for op in "+-*/%&^|":
        for x, y in itertools.product(range(8), repeat=2):
            text = f"{x}{op}{y}"
            try:
                value = unsigned(text, {})
            except Invalid as error:
                message, at = error.args
                assert at == 1 and ((op == "-" and x < y) or (op in "/%" and not y))
                yield op, text[:at] + "@" + text[at:], None, message
            else:
                yield op, text, value, None


def singletons():
    constants, rows, plain, calls, values = [], [], [], [], []
    for _, expr, n, error in small_pairs():
        if error:
            continue
        i = len(constants)
        constants.append(f"const C{i}:u64[{n}..={n}]={expr};")
        rows.append(f"fn f{i}()->u64[{expr}..={expr}]{{C{i}}}")
        plain.append(f"fn f{i}()->u64[{n}..={n}]{{{n}}}")
        # Prove the inline result against Python's answer. The peer runs
        # the same operation without relying on an exact return proof.
        rows.append(f"fn g{i}()->u64[{n}..={n}]{{{expr}}}")
        plain.append(f"fn g{i}()->u64{{{expr}}}")
        calls.append(f"print(g{i}()); print(f{i}());")
        values.extend([n, n])
    assert len(constants) == 8 * 64 - 28 - 2 * 8  # underflows and zero divisors
    return Program("singletons", {"main": "\n".join(constants + rows + [main(calls)])},
                   "\n".join(plain + [main(calls)]), values)


def signed_pairs():
    for x, y in itertools.product([MIN_I, MIN_I+1, -7, -1, 0, 1, 7, MAX_I],
                                  [MIN_I, -3, -1, 1, 3, MAX_I]):
        results = [("+", x + y), ("-", x - y), ("*", x * y)]
        if (x, y) == (MIN_I, -1):
            results.extend([("/", None), ("%", None)])
        else:
            q = abs(x) // abs(y) * (-1 if (x < 0) != (y < 0) else 1)
            r = x - q * y
            assert abs(r) < abs(y) and (not r or (r < 0) == (x < 0))
            results.extend([("/", q), ("%", r)])
        for op, value in results:
            if value is not None and not MIN_I <= value <= MAX_I:
                value = None
            yield x, op, y, value


def signed():
    # i64 endpoints are decimals only. Give the same signed context to
    # both spellings, including -0 and the asymmetric minimum.
    rows, plain, calls, values = [], [], [], []
    for x, op, y, value in signed_pairs():
        if value is None:
            continue
        name = f"s{len(values)}"
        digits = ("-" if value <= 0 else "") + "000" + str(abs(value))
        assert int(digits) == value
        body = f"{{{x} {op} {y}}}"
        rows.append(f"fn {name}()->i64[{digits}..={digits}]{body}")
        plain.append(f"fn {name}()->i64[{value}..={value}]{body}")
        calls.append(f"print({name}());")
        values.append(value)
    return Program("signed", {"main": "\n".join(rows + [main(calls)])},
                   "\n".join(plain + [main(calls)]), values)


def chain():
    # Expanding both references recursively would take exponential work.
    return "const D0:u64=" + nested("1") + "-256;\n" + "".join(
        f"const D{i}:u64=(D{i-1}+D{i-1})%65521;\n" for i in range(1, 2048))


def nested(center):
    return "1+(" * 256 + center + ")" * 256


def deep():
    last = pow(2, 2047, 65521)
    n = last + 256
    expr = nested("D2047")

    def uses(endpoint, value):
        return (f"record R(v:u16[{endpoint}..={n}]);\n" +
                main([f"let r=R({n}); let x:u16[{n}..={endpoint}]=r.v; print(x); print({value});"]))

    return Program("deep", {"main": chain() + uses(expr, "D2047")}, uses(n, last), [n, last])


# Reserve 23 source tokens outside the additions and one EOF. A final
# semicolon uses the last slot when an extra two-token addition won't fit.
BUILTINS = (Path(__file__).resolve().parents[2] / "oil.oil").read_bytes().count(b'builtin("')
ADDS, SEMICOLON = divmod(1048576 - BUILTINS - 23 - 1, 2)


def flat(count):
    return "const N:u64=1" + "+1" * count + ";fn main()->unit needs{stdout}{print(N)" + ";" * SEMICOLON + "}"


class Failure(NamedTuple):
    marked: str
    message: str
    code: str = "range"
    imported: bool = False


SITES = [
    "const X:u64=$;",
    "const Y:u64[Zero..=$]=Zero;",
    "record R(v:u32[$..=Zero]);",
    "fn take(x:u8[Zero..=$])->u64{x}",
    "fn g()->u64{f()} fn f()->u16[$..=Zero]{Zero}",
    "fn localTest()->unit{let x:u64[Zero..=$]=Zero;}",
]


def prelude():
    names, declarations = {}, ["// µ\r\n"]
    for name, text in [("One", "1"), ("Top", "9223372036854775808"),
                       ("Full", "Top+(Top-One)"), ("Zero", "Top^(Full/2+One)")]:
        names[name] = unsigned(text, names)
        declarations.append(f"const {name}:u64={text};\n")
    assert names == dict(One=1, Top=1 << 63, Full=MAX, Zero=0)
    return "".join(declarations), names


def controls():
    # Exercise the same declaration templates with a known good operand.
    prefix, names = prelude()
    expr = "Full / Top - One"
    assert unsigned(expr, names) == 0
    forms = "\n".join(SITES)

    def calls(x, y, divisor):
        return main([f"localTest(); let r=R({x}); print(take({y}));",
                     f"print(g()); print(r.v); print(1/{divisor}); print(1/(3%2));"])

    plain = "\n".join(SITES[2:]).replace("$", "0").replace("Zero", "0")
    return Program("controls", {"main": "use good;\nconst N:u64=3%2;\n" + calls("X", "Y", "N"),
                                "good": prefix + forms.replace("$", expr)},
                   plain + "\n" + calls(0, 0, 1), [0, 0, 0, 1, 1])


def operands():
    # Exact intervals can come from calls, parameters and locals. Both
    # sides of the remainder must still run once, in source order.
    prefix, names = prelude()
    body = """fn left()->u64[Full..=Full] needs{stdout}{print(11); Full}
fn right()->u64[Top..=Top] needs{stdout}{print(22); Top}
fn mix(x:u64[Full..=Full])->u64[Full..=Full] needs{stdout}{
    let low:u64[0..=Full]=left()%right();
    print(low);
    (x & low) | (x ^ low)
}
fn main()->unit needs{stdout}{print(mix(Full))}"""
    literal = body.replace("Full", str(names["Full"])).replace("Top", str(names["Top"]))
    return Program("operands", {"main": prefix + body}, literal, [11, 22, MAX >> 1, MAX])


def programs(graph_seed):
    self_test()
    yield graph(graph_seed)
    yield singletons()
    yield signed()
    yield controls()
    yield operands()
    yield deep()
    yield Program("flat", {"main": flat(ADDS)}, main([f"print({ADDS+1});"]), [ADDS + 1])


def intermediates():
    prefix, names = prelude()
    for text in [
        "Full + One - One", "Zero * (One - Top)", "(Top * 2) & Zero",
        "(Full / 3 + 1) * 3 % 1", "Zero * (Full / (Top - Top))",
        "(Full % Zero) * Zero", f"({MAX+1} - One) & Zero",
        "(Zero - One) + (Full / Zero)", "Full + One * (Full + One)",
    ]:
        try:
            unsigned(text, names)
        except Invalid as error:
            message, at = error.args
        else:
            raise AssertionError(f"invalid generator produced valid expression {text}")
        marked = text[:at] + "@" + text[at:]
        for site in SITES:
            yield Failure(prefix + site.replace("$", marked), message, imported=True)


def failures():
    yield from intermediates()
    for _, text, _, error in small_pairs():
        if error:
            yield Failure(f"const X:u64=0*({text});", error)
            yield Failure(f"fn f()->u64{{0*({text})}}", error)
    for expr in ["2%2", "1&2", "3^3", "0|0"]:
        yield Failure(f"fn @f()->u64[1..=1]{{{expr}}}", "return outside declared range")
        for op in "/%":
            yield Failure(f"fn f()->u64{{1@{op}({expr})}}", "possible division by zero")
    yield Failure("const N:u64=2%2; fn f()->u64{1@/N}", "possible division by zero")
    yield Failure(f"fn f()->u64{{(({MAX}|1)@+1)&0}}", "possible addition overflow")
    yield Failure("fn f()->u64{(0@-(3%2))*0}", "possible underflow")
    yield Failure(f"fn f()->u64{{(({1<<63}^1)@*2)%1}}", "possible multiplication overflow")
    # With either operand varying, the result at x=1 is not the only
    # possible value. In particular, some divisors can still be zero.
    for op in "%&^|":
        for expr in (f"x{op}2", f"2{op}x"):
            n = unsigned(expr, {"x": 1})
            assert any(unsigned(expr, {"x": x}) != n for x in (2, 3))
            yield Failure(f"fn @f(x:u8[1..=3])->u64[{n}..={n}]{{{expr}}}",
                          "return outside declared range")
    for expr in ["x%2", "1&x", "x^2"]:
        yield Failure(f"fn f(x:u8[1..=3])->u64{{1@/({expr})}}", "possible division by zero")
    yield Failure("fn f(x:u8[0..=1])->u64{1@/(x|0)}", "possible division by zero")
    yield Failure(f"fn f(x:u64[{MAX-1}..={MAX}])->u64{{(x|0)@+1}}", "possible addition overflow")
    for x, op, y, value in signed_pairs():
        if value is None:
            yield Failure(f"fn f()->i64{{({x}@{op}{y})*0}}", "possible i64 overflow")
    # Shifts are outside the native grammar, including counts below 64.
    for op, count in itertools.product(["<<", ">>"], ["0", "63", "64", "-1"]):
        yield Failure(f"fn f()->u64{{1{op[0]}@{op[1]}{count}}}", "expected expression", "check")
        for site in ["const X:u64=$;", "fn f()->u64[0..=$]{0}"]:
            yield Failure(site.replace("$", f"1@{op}{count}"), "expected unsigned constant operator", "check")
        yield Failure(f"const X:u64=0*(1@{op}{count});", ")", "check")
    for width in (8, 16, 32):
        for bounds in ["0..=@(N+1)", "@N+1..=N"]:
            yield Failure(f"const N:u64={(1<<width)-1}; fn f(x:u{width}[{bounds}])->unit{{}}",
                          "integer bound exceeds type")
    yield Failure("const A:u64=2; const @B:u64[A-1..=A*A]=A+A+1;", "constant outside declared range")
    yield Failure("const N:u64=2; record R(v:u8[N+1..=@N*N-2]);", "empty integer range")
    yield Failure("const A:u64=1; const B:u64=A+@C; const C:u64=B;", "unknown constant", "name")
    yield Failure("const A:u64[0..=@A]=0;", "expected integer bound", "check")
    yield Failure("const A:@i64=-1;", "expected u64 constant", "check")
    yield Failure("const N:u64=@-1;", "expected constant expression", "check")
    yield Failure("const N:u64=1; fn f()->i64[0..=@N]{0}", "expected i64 decimal literal", "check")
    yield Failure("fn f()->i64[-1@-1..=0]{0}", "expected ..=", "check")
    yield Failure("fn f()->i64[0..=1@+1]{0}", "]", "check")
    yield Failure("const N:u64=1; fn @f()->i64{N}", "return type mismatch", "check")
    # The current body diagnostic points one token past the large decimal.
    yield Failure(f"const X:u64=@{MAX+1};", "integer overflow")
    yield Failure(f"fn f()->u64{{{MAX+1}@}}", "integer overflow")
    yield Failure(f"fn f()->i64[-@{1+(1<<63)}..=0]{{0}}", "i64 literal out of range")
    yield Failure(f"fn f()->i64[0..=@{1<<63}]{{0}}", "i64 literal out of range")
    for expr in [f"({MAX_I}@+1)-1", f"({MIN_I}@-1)+1", f"@-({MIN_I})"]:
        yield Failure(f"fn f()->i64{{{expr}}}", "possible i64 overflow")
    for op in "/%":
        yield Failure(f"fn f()->i64{{0*(-7@{op}(-1+1))}}", "possible division by zero")
    yield Failure(chain() + "const @More:u64=D2047;", "too many constants", "check")
    for site in ["const X:u64=$;", "fn f()->u64[0..=$]{0}"]:
        for center in ["1@+1", "@(1)"]:
            yield Failure(site.replace("$", nested(center)), "constant expression nesting limit", "check")
        last = "(" * 511 + "1@/0" + ")" * 511
        yield Failure(site.replace("$", last), "possible division by zero")
    # With two more tokens, the final brace itself no longer fits.
    yield Failure(flat(ADDS+1)[:-1] + "@}", "too many tokens", "check")
