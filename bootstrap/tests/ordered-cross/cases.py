"""Small Oil programs with independent output and diagnostic expectations."""
import operator
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX = (1 << 64) - 1
VALUES = (0, 1, (1 << 63) - 1, 1 << 63, MAX - 1, MAX)
OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
UNDERFLOW = "possible underflow"
ZERO = "possible division by zero"
BACKENDS = ("native", "wasm", "wasm-runtime", "pe")
PAIR = "record Pair(x:u64,y:u64);\n"
TAP = "fn tap(n:u64)->u64 needs{stdout}{print(n);n}\n"


@dataclass
class Case:
    name: str
    source: str
    output: bytes = b""
    # @ marks the diagnostic byte. A backend may specify a different marker.
    errors: dict = field(default_factory=dict)


def guards():
    for (x, y), (op, compare) in product(("ab", "ba"), OPS.items()):
        high, low = (y, x) if op.startswith("<") else (x, y)
        yield f"{x}{op}{y}", high, low, compare


def matrix():
    # Two record words + 59 pads + a and b leave one slot. Both arms of
    # every expression release and reuse that slot for the next difference.
    lines = [PAIR, "fn show(p:Pair)->unit needs{stdout}{"]
    lines.extend(f"let pad{i}=0;" for i in range(59))
    lines.append("let a=p.x;let b=p.y;")
    for guard, hi, lo, _ in guards():
        lines.append(f'print(if {guard}{{write("T");let d={hi}-{lo};d}}'
                     f'else{{write("F");let d={lo}-{hi};d}});')
    lines += ["}", "fn main()->unit needs{stdout}{"]
    output = []
    for a, b in product(VALUES, repeat=2):
        lines.append(f"show(Pair({a},{b}));")
        for guard, _, _, compare in guards():
            taken = compare(a, b) if guard[0] == "a" else compare(b, a)
            output.append(("T" if taken else "F") + str(abs(a - b)) + "\n")
    return Case("matrix", "\n".join(lines + ["}"]), "".join(output).encode())


def reject(name, body, reason=UNDERFLOW, *, prefix="", args="a:u64,b:u64,c:u64", result="u64"):
    source = f"{prefix}fn f({args})->{result}{{{body}}}\nfn main()->unit{{}}"
    return Case(name, source, errors=dict.fromkeys(BACKENDS, reason))


def failures():
    for i, (guard, hi, lo, _) in enumerate(guards()):
        yield reject(f"reverse-then-{i}", f"if {guard}{{{lo}@-{hi}}}else{{{lo}-{hi}}}")
        yield reject(f"reverse-else-{i}", f"if {guard}{{{hi}-{lo}}}else{{{hi}@-{lo}}}")
        # The arm that includes equality must allow zero in the result.
        then, other = f"{hi}-{lo}", f"{lo}-{hi}"
        if "=" in guard:
            then = f"1@/({then})"
        else:
            other = f"1@/({other})"
        yield reject(f"zero-{i}", f"if {guard}{{{then}}}else{{{other}}}", ZERO)

    for name, body in {
        "after-join": "let d=if a>b{a-b}else{b-a};a@-b",
        "after-statement": "if a>b{let d=a-b;};b@-a",
        "after-inner": "if a>b{if b>c{let d=b-c;};b@-c}else{0}",
        "sibling": "if a>b{let d=a-b;};if true{a@-b}else{0}",
        "rebind": ("if true{let n=a;if n>b{let d=n-b;};};"
                   "if true{let n=c;n@-b}else{0}"),
        "other-operand": "if a>b{a@-c}else{0}",
        "copy": "if a>b{let n=a;n@-b}else{0}",
        "composite": "if a>b || a==0{a@-b}else{0}",
        "left-product": "if a>b{0*a@-b}else{0}",
        "left-join": "if a>b{(if c>0{c}else{a})@-b}else{0}",
        "right-join": "if a>b{a@-if c>0{c}else{b}}else{0}",
        "weak-decrement": "if a>=b{a-b@-1}else{0}",
    }.items():
        yield reject(name, body)
    yield reject("statement-reuse", "if a>b{let d=a-b;};if true{let d=a@-b;}", result="unit")
    yield reject("match-reuse", "match N.V(a){N.V(n) if n>b{0} N.V(n){n@-b}}",
                 prefix="enum N{V(u64)}\n")
    yield reject("weak-after-strict", "if a>=b{if a>b{let d=a-b;};1@/(a-b)}else{0}", ZERO)
    yield reject("next-function", "a@-b", prefix="fn g(a:u64,b:u64)->u64{if a>b{a-b}else{b-a}}\n")
    yield reject("width", "if a>b{let @d:u8[0..=253]=a-b;d}else{0}",
                 "binding outside declared range", args="a:u8[1..=255],b:u8[1..=255]")
    yield reject("overflow", "if a>b{a-b@+1}else{0}", "possible addition overflow")
    for name, body in {
        "other-record": "if p.x>p.y{q.x@-p.y}else{0}",
        "other-field": "if p.x>b{p.y@-b}else{0}",
        "field-reverse": "if p.x>b{0}else{p.x@-b}",
        "field-copy": "let a=p.x;if a>b{p.x@-b}else{0}",
        "updated": "if p.x>b{let r=Pair(x:p.y,..p);r.x@-b}else{0}",
        "field-reuse": ("if true{let r=p;if r.x>b{let d=r.x;};};"
                        "if true{let r=q;r.x@-b}else{0}"),
    }.items():
        yield reject(name, body, prefix=PAIR, args="p:Pair,q:Pair,b:u64")
    for name, body in {
        "call-guard": "if tap(a)>b{a@-b}else{0}",
        "call-left": "if a>b{tap(a)@-b}else{0}",
        "call-right": "if a>b{a@-tap(b)}else{0}",
    }.items():
        yield reject(name, body, prefix=TAP, result="u64 needs{stdout}")
    missing = reject("missing-effect", "if a<=b{0}else{@tap(~a-b)}", "missing effect", prefix=TAP)
    missing.errors["pe"] = ("missing effect for helper call", "~")
    yield missing


def differences():
    # One marked operation per program. Execute every accepting backend,
    # including both outcomes and the equality boundary.
    pe_only = dict.fromkeys(("native", "wasm", "wasm-runtime"), UNDERFLOW)

    def probe(name, body, errors, output=b"7\n0\n0\n", prefix=""):
        source = (prefix + "fn f(a:u64,b:u64)->u64{" + body + "}\n"
                  "fn main()->unit needs{stdout}{print(f(9,2));print(f(2,9));print(f(7,7))}")
        return Case(name, source, output, errors)

    yield probe("fields", "let p=Pair(a,b);if p.x>p.y{p.x@-p.y}else{0}", pe_only, prefix=PAIR)
    yield probe("mixed-else", "let p=Pair(a,b);if b>p.x{0}else{p.x@-b}", pe_only, prefix=PAIR)
    yield probe("strict-divisor", "if a<=b{0}else{42@/(a-b)}",
                dict.fromkeys(("wasm", "wasm-runtime"), ZERO), b"6\n0\n0\n")
    yield probe("decrement-first", "if a>b{a@-1-b}else{0}",
                {"native": UNDERFLOW, "pe": UNDERFLOW}, b"6\n0\n0\n")
    yield probe("match", "match N.V(a){N.V(n) if n>b{n@-b} _{0}}",
                {"native": UNDERFLOW}, prefix="enum N{V(u64)}\n")
    yield probe("fold", "fold i in range(2) with n=a{if n>b{n@-b}else{0}}",
                {"native": UNDERFLOW}, b"5\n0\n0\n")
    yield Case("while", "fn f(a:u64,b:u64)->unit needs{stdout}{while ~a>b{print(a@-b);break}}\n"
               "fn main()->unit needs{stdout}{f(9,2);f(2,9);f(7,7)}", b"7\n",
               {"native": UNDERFLOW, "wasm": ("while requires --runtime", "~")})

    # In both programs the strict arm is unreachable. Only the lower
    # bound of b changes, moving max(a) - min(b) from zero to negative.
    for name, low, errors in (("touching", 1, {"pe": UNDERFLOW}),
                              ("disjoint", 2, {"native": UNDERFLOW, "pe": UNDERFLOW})):
        source = (f"fn f(a:u8[0..=1],b:u8[{low}..=3])->u64"
                  "{if a>b{a@-b}else{b-a}}\n"
                  f"fn main()->unit needs{{stdout}}{{print(f(0,3));print(f(1,{low}))}}")
        yield Case(name, source, f"3\n{low-1}\n".encode(), errors)


def cases():
    yield matrix()
    yield Case("effects", (HERE / "effects.oil").read_text(), (HERE / "effects.out").read_bytes())
    yield Case("narrow", "fn f(a:u8[4..=10],b:u8[6..=13])->u8[0..=9]{if a<b{b-a}else{a-b}}\n"
               "fn main()->unit needs{stdout}{print(f(4,13));print(f(10,6));print(f(7,7))}",
               b"9\n4\n0\n")
    yield from failures()
    yield from differences()
