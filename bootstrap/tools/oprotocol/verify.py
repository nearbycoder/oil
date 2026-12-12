"""Run from verify.sh. The executable does all parsing and substitution."""
import json
from pathlib import Path
import subprocess
import sys

tmp, host, other, emulator = sys.argv[1:]
work = Path(tmp)
here = Path(__file__).parent
runners = {host: []}
if emulator:
    runners[other] = [emulator]
compilers = [run + [work / f"oil-{cpu}"] for cpu, run in runners.items()]


def execute(args, data=b"", status=0):
    p = subprocess.run(args, input=data, capture_output=True, timeout=45)
    assert p.returncode == status, (args, p.returncode, p.stdout[:300], p.stderr[:300])
    return p.stdout, p.stderr


def lower(data=b"", *args, error=None, at=None):
    results = [execute(run + [work / cpu, *args], data, 2 if error else 0)
               for cpu, run in runners.items()]
    assert results[0] == results[-1], (args, error)
    output, err = results[0]
    if error:
        assert not output, (error, output[:100])
        code, offset = err.rstrip(b"\n").rsplit(b" ", 1)
        assert code.decode() == error and offset.isdigit(), (error, err)
        if at is not None:
            assert int(offset) == at, (error, at, offset)
    else:
        assert not err, err
    return output


def program(name, raw, expected, manual=None):
    lowered = lower(raw)
    assert lower(lowered) == lowered, name
    path = work / f"{name}.oil"
    path.write_bytes(lowered)
    images = {}
    for i, compiler in enumerate(compilers):
        report, err = execute(compiler + ["check", "--json", path])
        assert not err and json.loads(report)["ok"]
        for target in (host, other):
            image = work / f"{name}-{i}-{target}"
            options = ["-o", image, "--target", target]
            assert execute(compiler + ["build", path, *options]) == (b"", b"")
            assert images.setdefault(target, image.read_bytes()) == image.read_bytes()
            if target in runners:
                assert execute(runners[target] + [image]) == (expected, b""), (name, target)
    if manual:
        direct = work / "direct.oil"
        direct.write_bytes(manual)
        for target in (host, other):
            image = work / f"direct-{target}"
            execute(compilers[0] + ["build", direct, "-o", image, "--target", target])
            assert images[target] == image.read_bytes()
            mapped = work / f"mapped-{target}"
            table = work / f"{target}.map"
            execute(compilers[0] + ["build", "--map", table, path, "-o", mapped, "--target", target])
            assert images[target] == mapped.read_bytes()
            assert all(word in table.read_bytes() for word in (b"best_bid", b"best_route", bytes(path)))
    return lowered


ranking = here / "ranking.oprotocol"
example = ranking.read_bytes()
# Same algorithm written by hand, deliberately using other formal names.
direct = example.split(b"protocol Ranked")[0] + b"""
fn best_bid(x: Bid, y: Bid, z: Bid) -> Bid needs { stdout } {
    let p = if higher_bid(y, x) { y } else { x };
    let q = if higher_bid(z, p) { z } else { p };
    show_bid(q);
    q
}
fn best_route(x: Route, y: Route, z: Route) -> Route needs { stdout } {
    let p = if faster_open_route(y, x) { y } else { x };
    let q = if faster_open_route(z, p) { z } else { p };
    show_route(q);
    q
}
""" + example[example.index(b"fn higher_bid"):]
concrete = program("ranking", example, b"High bid 42\nOpen route in minutes 9\n", direct)
assert lower(b"", ranking) == concrete
assert b"let winner: Route =" in concrete and b"best_of_three" not in concrete
assert lower(b"", "--help") == b"usage: oprotocol [FILE]\n"
lower(b"", work / "missing", error="open", at=2)
lower(b"", "a", "b", error="expected at most one file, got", at=2)
nested = (here / "tests/nested.oprotocol").read_bytes()
output = program("nested", nested, b"44\n42\n")
assert b"add(add(first, 0), by,)" in output and b"// Item::step" in output
for original in ("oil.oil", "tests/generic-records/pass/pairs.oil", "tests/updates/pass/effects.oil"):
    src = Path(original).read_bytes()
    assert lower(src) == src

base = b"""record A(n: u64);
record B(n: u64);
protocol P { fn get(a: Self, b: u8) -> u64; }
impl P for A { get = take; }
fn take(a: A, b: u8) -> u64 { wrap_add(a.n, b) }
fn value<T: P>(v: T) -> u64 { T::get(v, 1) }
instantiate value<A> as read_a;
fn main() -> unit needs { stdout } { print(read_a(A(3))) }
"""


def changed(old, new):
    assert base.count(old) == 1, old
    return base.replace(old, new)


# A literal, label, comment, ordinary call and qualified method can share
# spellings. Only the qualified name and explicit type occurrences change.
literal = b'write("T::get(v, 1) // \\"T\\" "); // T::get\n'
trivia = b"record Flag(get: u8);\n" + changed(
    b"T::get(v, 1)", literal + b"T // dispatch\n :: get(v, Flag(get: get(1)).get)")
trivia = trivia.replace(b"(v: T) -> u64 {", b"(v: T) -> u64 needs { stdout } {")
trivia += b"fn get(x: u8) -> u8 { x }\n"
trivia = trivia.replace(b"\n", b"\r\n")
out = program("trivia", trivia, b'T::get(v, 1) // "T" 4\n')
assert literal.replace(b"\n", b"\r\n") in out and b"// dispatch\r\n" in out
assert b"take(v, Flag(get: get(1)).get)" in out

# Both names have FNV-1a bucket 12192 in the shared declaration table.
collision = base.replace(b"record A(", b"record Cell575(").replace(b"record B(", b"record Cell940(")
collision = collision.replace(b"for A ", b"for Cell575 ").replace(b"a: A", b"a: Cell575")
collision = collision.replace(b"value<A>", b"value<Cell575>").replace(b"read_a(A(", b"read_a(Cell575(")
program("collision", collision, b"4\n")
lower(collision.replace(b"value<Cell575>", b"value<Cell940>"), error="missing_impl")


cases = [
    ("missing_impl", b"impl P for A { get = take; }", b""),
    ("missing_impl", b"value<A>", b"value<B>"),
    ("duplicate_impl", b"fn main", b"impl P for A { get = take; } fn main"),
    ("duplicate_mapping", b"get = take;", b"get = take; get = take;"),
    ("missing_method", b"get = take;", b""),
    ("unknown_method", b"get = take;", b"other = take;"),
    ("expected_method_function", b"get = take;", b"get = absent;"),
    ("expected_method_function", b"get = take;", b"get = read_a;"),
    ("expected_assignment", b"get = take;", b"get: take;"),
    ("expected_semicolon", b"get = take;", b"get = take"),
    ("expected_for", b"impl P for", b"impl P on"),
    ("unknown_protocol", b"impl P", b"impl Q"),
    ("unknown_protocol", b"<T: P>", b"<T: Missing>"),
    ("empty_protocol", b"fn get(a: Self, b: u8) -> u64;", b""),
    ("duplicate_method", b"u64; }", b"u64; fn get(x: Self)->u64; }"),
    ("expected_self_parameter", b"a: Self", b"a: A"),
    ("unsupported_contract_type", b"b: u8) -> u64;", b"b: Missing) -> u64;"),
    ("unsupported_signature", b"b: u8) -> u64;", b"b: u8[0..=5]) -> u64;"),
    ("unsupported_signature", b"b: u8) -> u64 {", b"b: u8[0..=5]) -> u64 {"),
    ("unsupported_signature", b"fn take(", b"fn take<U>("),
    ("unsupported_signature", b"take(a: A, b: u8", b"take(a: A, borrow b: slice"),
    ("unsupported_signature", b"(v: T)", b"(v: result<T, u64>)"),
    ("method_arity_mismatch", b"take(a: A, b: u8)", b"take(a: A)"),
    ("method_parameter_mismatch", b"take(a: A", b"take(a: B"),
    ("method_parameter_mismatch", b"take(a: A, b: u8", b"take(a: A, b: u64"),
    ("method_return_mismatch", b"u64 { wrap_add", b"bool { wrap_add"),
    ("method_effect_mismatch", b"u64 { wrap_add", b"u64 needs { stdout } { wrap_add"),
    ("method_effect_mismatch", b"u64; }", b"u64 needs { stdout }; }"),
    ("duplicate_effect", b"u64; }", b"u64 needs { fs, fs }; }"),
    ("unknown_effect", b"u64; }", b"u64 needs { disk }; }"),
    ("duplicate_parameter", b"a: Self, b:", b"a: Self, a:"),
    ("duplicate_declaration", b"as read_a", b"as take"),
    ("duplicate_declaration", b"fn main", b"fn read_a()->unit{} fn main"),
    ("reserved_function", b"as read_a", b"as print"),
    ("reserved_function", b"get = take", b"get = try"),
    ("reserved_function", b"get = take", b"get = range"),
    ("reserved_self", b"record B", b"record Self"),
    ("duplicate_instance", b"fn main", b"instantiate value<A> as also; fn main"),
    ("unknown_template", b"instantiate value", b"instantiate take"),
    ("expected_concrete_record", b"value<A>", b"value<Missing>"),
    ("expected_concrete_record", b"record A(n: u64)", b"record A<U>(n: U)"),
    ("expected_concrete_record", b"record A(n: u64);", b"enum A { N(u64) }"),
    ("expected_uppercase_name", b"value<A>", b"value<u64>"),
    ("expected_type_close", b"value<A>", b"value<A, B>"),
    ("expected_constraint_close", b"<T: P>", b"<T: P, U: P>"),
    ("unused_type_parameter", b"(v: T)", b"(v: A)"),
    ("ambiguous_type_parameter", b"record B", b"record T"),
    ("ambiguous_type_use", b"(v: T)", b"(T: T)"),
    ("ambiguous_type_use", b"T::get(v, 1)", b"let T = v; T::get(v, 1)"),
    ("ambiguous_type_use", b"T::get(v, 1)", b"let a: Box<T> = Box(v); 1"),
    ("ambiguous_type_use", b"T::get(v, 1)", b"v.T"),
    ("ambiguous_type_use", b"T::get(v, 1)", b"T(n: 0).n"),
    ("ambiguous_type_use", b"T::get(v, 1)", b"T.get(v, 1)"),
    ("unknown_qualifier", b"T::get", b"P::get"),
    ("unknown_qualifier", b"read_a(A(3))", b"T::get(A(3), 0)"),
    ("unknown_method", b"T::get", b"T::other"),
    ("expected_method_call", b"T::get(v, 1)", b"T::get"),
    ("empty_argument", b"T::get(v, 1)", b"T::get(v,,1)"),
    ("call_arity_mismatch", b"T::get(v, 1)", b"T::get(v)"),
    ("call_arity_mismatch", b"T::get(v, 1)", b"T::get(v, 1, 2)"),
    ("use_named_instance", b"read_a(A(3))", b"value(A(3))"),
    ("use_named_instance", b"read_a(A(3))", b"value<A>(A(3))"),
    ("use_named_instance", b"read_a(A(3))", b"B(n: value(A(3))).n"),
    ("missing_instantiation", b"instantiate value<A> as read_a;", b""),
    ("mismatched_delimiter", b"T::get(v, 1)", b"T::get(v, 1]"),
    ("unclosed_group", b"print(read_a(A(3))) }", b"print(0)"),
]
for code, old, new in cases:
    lower(changed(old, new), error=code)
missing = changed(b"value<A>", b"value<B>")
lower(missing, error="missing_impl", at=missing.index(b"B>"))
lower(nested.replace(b"needs { stdout, native }", b"needs { native }", 1),
      error="missing_method_effect", at=nested.index(b"show(last)") - len(b"stdout, "))
lower(base + b"impl P for B { get = take; }", error="method_parameter_mismatch")
lower(b'use other;\n' + base, error="unsupported_import", at=0)
lower(base + b'model Simulation {}', error="unsupported_model", at=len(base))
lower(b'//\0', error="nul", at=2)
lower(b'"bad', error="unterminated_string", at=4)
print(f"{len(cases)} declaration and dispatch mutations rejected")

# Use every published capability in reverse order on the target. Each
# omission must be caught both on the mapping and at the dispatch site.
caps = json.loads(Path("agent/builtins.json").read_bytes())["capabilities"]


def effects(target, template):
    def clause(names):
        return b" needs {" + ",".join(names).encode() + b"}"

    src = changed(b"u64; }", b"u64" + clause(caps) + b"; }")
    src = src.replace(b"u64 { wrap_add", b"u64" + clause(target) + b" { wrap_add")
    src = src.replace(b"u64 { T::", b"u64" + clause(template) + b" { T::")
    return src.replace(b" needs { stdout }", clause(caps))


program("effects", effects(reversed(caps), caps), b"4\n")
for i in range(len(caps)):
    missing = caps[:i] + caps[i+1:]
    lower(effects(missing, caps), error="method_effect_mismatch")
    lower(effects(caps, missing), error="missing_method_effect")

# The lowerer checks declarations, dispatch and substitution. Always check
# the concrete bodies with Oil, even after a successful lowering.
for old, new, diagnostic in [
    (b"wrap_add(a.n, b)", b'write("oops"); wrap_add(a.n, b)', "missing effect"),
    (b"get(v, 1)", b"get(0, 1)", "record argument mismatch"),
    (b"read_a(A(3))", b"read_a(B(3))", "record argument mismatch"),
    (b"get(v, 1)", b"get(v, 256)", "argument outside declared range"),
]:
    invalid = work / "invalid.oil"
    invalid.write_bytes(lower(changed(old, new)))
    for compiler in compilers:
        report, _ = execute(compiler + ["check", "--json", invalid], status=2)
        info = json.loads(report)
        assert not info["ok"] and info["diagnostics"][0]["message"] == diagnostic, info
        absent = work / "invalid"
        execute(compiler + ["build", invalid, "-o", absent], status=2)
        assert not absent.exists()


def many(count):
    records = "".join(f"record R{i}(n:u64);\n" for i in range(count))
    contracts = """protocol Measure { fn size(x:Self)->u64; }
fn measure<X:Measure>(x:X)->u64{X::size(x)}
"""
    impls = "".join(f"""impl Measure for R{i} {{ size = read{i}; }}
fn read{i}(v:R{i})->u64{{wrap_add(v.n,{i})}}
instantiate measure<R{i}> as m{i};
""" for i in reversed(range(count)))
    main = f"fn main()->unit needs{{stdout}}{{print(m0(R0(3)));print(m{count-1}(R{count-1}(4)))}}\n"
    return (records + contracts + impls + main).encode()


full = many(256)
program("full", full, b"3\n259\n")
lower(full + b"protocol Q{fn size(x:Self)->u64;} impl Q for R0{size=read0;}", error="impl_limit")
lower(full + b"fn alt<X:Measure>(x:X)->X{x} instantiate alt<R0> as extra;", error="instance_limit")

# The final slot has 16 arguments. Check both slot and call boundaries.
args = "".join(f", x{i}:u64" for i in range(1, 16))
methods = "".join(f"fn f{i}(x:Self{args})->u64;" for i in range(16))
mapping = "".join(f"f{i} = project;" for i in reversed(range(16)))
wide = f"""record R(n:u64);
protocol Wide {{ {methods} }}
impl Wide for R {{ {mapping} }}
fn project(x:R{args})->u64{{wrap_add(x.n,x15)}}
fn last<T:Wide>(x:T)->u64{{ T::f15(x, {", ".join(map(str, range(1, 16)))}) }}
instantiate last<R> as call_last;
fn main()->unit needs{{stdout}}{{print(call_last(R(27)))}}
""".encode()
program("wide", wide, b"42\n")
lower(wide.replace(b"fn f0", b"fn more(x:Self)->u64; fn f0"), error="method_limit")
lower(wide.replace(b"x15:u64", b"x15:u64,x16:u64", 1), error="parameter_limit")

# Sizes below exercise the lowerer's own limits, independent of the
# compiler's token, parser-frame, signature and executable budgets.
source = b"//" + b"x" * (2**21 - 2)
assert lower(source) == source
lower(source + b"x", error="source_limit", at=2**21)
tokens = b"fn main()->unit{" + b";" * (524288 - 8) + b"}"
assert lower(tokens) == tokens
lower(tokens + b";", error="token_limit", at=len(tokens))
decls = b"".join(f"fn f{i}()->unit{{}}".encode() for i in range(16384))
assert lower(decls) == decls
lower(decls + b"fn main()->unit{}", error="declaration_limit", at=len(decls))
depth = b"fn main()->unit{" + b"(" * 8191 + b")" * 8191 + b"}"
assert lower(depth) == depth
lower(depth.replace(b"{", b"{("), error="nesting_limit")
three = many(3).replace(b"X::size(x)", b"//pad\nX::size(x)")
extra, tail = divmod(2**22 - len(lower(three)), 3)
exact = three.replace(b"//pad", b"//pad" + b"x" * extra) + b" " * tail
assert len(lower(exact)) == 2**22
lower(exact + b" ", error="output_limit")
print(f"Checked concrete programs, direct code generation and limits on {', '.join(runners)}")
