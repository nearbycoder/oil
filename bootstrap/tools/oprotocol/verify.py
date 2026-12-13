"""Run from verify.sh. The executable does all parsing and substitution."""
from itertools import product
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
strict = ["--strict-borrows", "--must-use"]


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


def program(name, raw, expected, manual=None, mapped_names=(), lower_args=()):
    lowered = lower(raw, *lower_args)
    assert lower(lowered, *lower_args) == lowered, name
    path = work / f"{name}.oil"
    path.write_bytes(lowered)
    images = {}
    for i, compiler in enumerate(compilers):
        report, err = execute(compiler + ["check", "--json", path])
        assert not err and json.loads(report)["ok"]
        report, err = execute(compiler + ["check", *strict, "--json", path])
        assert not err and json.loads(report)["ok"]
        for target in (host, other):
            for mode, flags in (("plain", []), ("strict", strict)):
                image = work / f"{name}-{i}-{mode}-{target}"
                options = ["-o", image, "--target", target]
                assert execute(compiler + ["build", *flags, path, *options]) == (b"", b"")
                data = image.read_bytes()
                assert images.setdefault(target, data) == data, (name, i, mode, target)
                if target in runners:
                    assert execute(runners[target] + [image]) == (expected, b""), (name, target)
    if manual:
        direct = work / f"{name}-direct.oil"
        direct.write_bytes(manual)
        for target in (host, other):
            image = work / f"{name}-direct-{target}"
            execute(compilers[0] + ["build", direct, "-o", image, "--target", target])
            assert images[target] == image.read_bytes()
    if mapped_names:
        for target in (host, other):
            mapped = work / f"{name}-mapped-{target}"
            table = work / f"{name}-{target}.map"
            execute(compilers[0] + ["build", "--map", table, path, "-o", mapped, "--target", target])
            assert images[target] == mapped.read_bytes()
            assert all(word in table.read_bytes() for word in (*mapped_names, bytes(path)))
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
concrete = program("ranking", example, b"High bid 42\nOpen route in minutes 9\n", direct,
                   (b"best_bid", b"best_route"))
assert lower(b"", ranking) == concrete
assert b"let winner: Route =" in concrete and b"best_of_three" not in concrete
assert lower(b"", "--help") == b"usage: oprotocol [--specialize [--report]] [FILE]\n"
lower(b"", work / "missing", error="open", at=2)
lower(b"", "a", "b", error="expected at most one file, got", at=2)
nested = (here / "tests/nested.oprotocol").read_bytes()
output = program("nested", nested, b"44\n42\n")
assert b"add(add(first, 0), by,)" in output and b"// Item::step" in output
for original in ("oil.oil", "tests/generic-records/pass/pairs.oil", "tests/updates/pass/effects.oil",
                 "tests/generic-options/pass/box.oil", "tests/generic-options/pass/updates.oil",
                 "tests/signed-native/temperature.oil", "tests/callbacks/mixed.oil",
                 "tests/private-functions/left.oil", "examples/dispatch/space.oil"):
    src = Path(original).read_bytes()
    assert lower(src) == src

tanks = (here / "tanks.oprotocol").read_bytes()
readings = b"Deviation in mm -35\nDeviation in mm 130\nOffline channel 2\nExcluded channel 3\n"
out = program("tanks", tanks, readings, mapped_names=(b"report_float", b"report_echo"))
assert b"result<FloatGauge, Fault> = select_float(sample, enabled)" in out
assert b"result<EchoGauge, Fault> = select_echo(sample, enabled)" in out
assert b"print(echo_delta(gauge, correction))" in out and b"T::" not in out

payloads = (here / "tests/payloads.oprotocol").read_bytes()
out = program("payloads", payloads, b"below zero\nno label\n")
assert b"result<Reading,Reading>=compare(x, y, dir)" in out
assert b"fn label_reading(input: result<Reading, Reading>" in out

batches = (here / "tests/batches.oprotocol").read_bytes()
direct_batches = batches.split(b"protocol Merge")[0] + b"""
fn by_name(a: Batch<bytes,u64>, b: Batch<bytes,u64>, c: Batch<bytes,u64>) -> Batch<bytes,u64> {
    let first = total(a, b); total(first, c)
}
fn by_id(a: Batch<u64,u64>, b: Batch<u64,u64>, c: Batch<u64,u64>) -> Batch<u64,u64> {
    let first = total(a, b); total(first, c)
}
fn alarms(a: Batch<bytes,bool>, b: Batch<bytes,bool>, c: Batch<bytes,bool>) -> Batch<bytes,bool> {
    let first = alarm(a, b); alarm(first, c)
}
""" + batches[batches.index(b"fn total"):]
out = program("batches", batches, b"bolts 28\n42\noven\n", direct_batches,
              (b"by_name", b"by_id", b"alarms", b"total"))
assert out.count(b"fn total<K>") == 1 and b"merge_three" not in out
assert b"let partial: Batch<u64, u64> = total(first, second)" in out
assert b"let partial: Batch<bytes, bool> = alarm(first, second)" in out
# Self in an ordinary private function is a local type parameter, outside
# the protocol's substitution scope.
local_self = batches.replace(b"fn total<K>", b"private fn total<Self>").replace(b"<K,", b"<Self,")
out = program("local_self", local_self, b"bolts 28\n42\noven\n", direct_batches)
assert out.count(b"private fn total<Self>") == 1

# The first and last signed endpoints fit. The lowerer compares endpoint
# values, preserving the original tokens (even trivia) in the generated Oil.
edges = b"""record Box(n: i64);
protocol Signed {
    fn value(x: Self, raw: i64, by: i64[-0007..=-0], keep: bool, other: Self) -> i64;
    fn offset(x: Self, by: i64[-7..=0]) -> i64[-7..=0];
}
impl Signed for Box { value = pick; offset = shift; }
fn pick(a: Box, n: i64[-9223372036854775808..=9223372036854775807], k: i64[-7..=0],
        use_n: bool, b: Box) -> i64 { if use_n { n } else { b.n } }
fn shift(a: Box, k: i64[-7..=0]) -> i64[-007..=00] { k }
fn evaluate<V: Signed>(n: i64, v: V, by: i64[- // V::value
    7..=0], other: V) -> i64 {
    V::value(v, n, V::offset(v, by), by < 0, other)
}
instantiate evaluate<Box> as chosen;
fn main() -> unit needs { stdout } {
    print(chosen(-9223372036854775808, Box(1), -7, Box(2)));
    print(chosen(0, Box(1), 0, Box(9223372036854775807)))
}
"""
manual_edges = edges.split(b"protocol")[0] + edges[edges.index(b"fn pick"):edges.index(b"fn evaluate")] + b"""
fn chosen(n: i64, v: Box, k: i64[-7..=0], b: Box) -> i64 {
    pick(v, n, shift(v, k), k < 0, b)
}
""" + edges[edges.index(b"fn main"):]
out = program("edges", edges, b"-9223372036854775808\n9223372036854775807\n",
              manual_edges, (b"chosen",))
assert b"by: i64[- // V::value\n    7..=0], other: Box)" in out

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

# A protocol qualifier may still have trivia between its colons. A
# native enum qualifier stays in the program, including inside templates.
separated = changed(b"T::get", b"T: // between colons\n :get")
assert b"// between colons\n " in program("separated", separated, b"4\n")
native = b"enum Reading<X,Y>{Value(X),Failed(Y),Empty}\n" + changed(
    b"(v: T) -> u64 { T::get(v, 1) }", b'''(v: T) -> u64 needs { stdout } {
    let item = Reading<u64,bytes>::Value(T::get(v, 1));
    on_exit write("done ");
    print(f"T::get {T::get(v, 1)}");
    match item { Reading::Value(n) { n } _ { 0 } }
}''')
out = program("native", native, b"T::get 4\ndone 4\n")
assert b"Reading<u64,bytes>::Value(take(v, 1))" in out and b"Reading::Value(n)" in out
assert b'print(f"T::get {take(v, 1)}")' in out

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
    ("unsupported_contract_type", b"(v: T)", b"(v: option<T>)"),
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
    ("reserved_function", b"as read_a", b"as none"),
    ("reserved_function", b"get = take", b"get = some"),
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


def reject(source, old, new, error, token=None):
    assert source.count(old) == 1, old
    at = source.index(old) + new.index(token) if token is not None else None
    lower(source.replace(old, new), error=error, at=at)


defaults = (here / "tests/defaults.oprotocol").read_bytes()
settings = b"sound off\nsound on\nretries 3\n"
direct_defaults = defaults.split(b"protocol Defaults")[0] + b"""
fn flag(row: Setting<bytes, bool>) -> Setting<bytes, bool> {
    match row.value { some(v) { row } none { enable(row) } }
}
fn retries(row: Setting<bytes, u64>) -> Setting<bytes, u64> {
    match row.value { some(v) { row } none { retry_limit(row) } }
}
""" + defaults[defaults.index(b"private fn enable"):]
out = program("defaults", defaults, settings, direct_defaults, (b"flag", b"retries"))
assert b"none { enable(s) }" in out and b"none { retry_limit(s) }" in out

# Each declaration owns its parameters. In particular a record's T and
# a private target's Self are independent of the protocol and template.
scoped = defaults.replace(b"<Key, Value>(key: Key, value: option<Value>)",
                          b"<Self, T>(key: Self, value: option<T>)")
scoped = scoped.replace(b"impl<K> Defaults for Setting<K, bool>", b"impl<T> Defaults for Setting<T, bool>")
scoped = scoped.replace(b"enable<K>", b"enable<Self>").replace(b"<K, bool>", b"<Self, bool>")
out = program("scoped", scoped, settings, direct_defaults)
assert b"record Setting<Self, T>(key: Self, value: option<T>);" in out
assert b"private fn enable<Self>(s: Setting<Self, bool>) -> Setting<Self, bool>" in out

reject(defaults, b"impl<K> Defaults for Setting<K,", b"impl<Setting> Defaults for Setting<Setting,",
       "ambiguous_type_parameter", b"Setting")
reject(defaults, b"<T: Defaults>", b"<Setting: Defaults>", "ambiguous_type_parameter", b"Setting")
reject(defaults, b"some(value)", b"some(T)", "ambiguous_type_use", b"T")
reject(defaults, b"enable<K>(s: Setting<K, bool>) -> Setting<K, bool>",
       b"enable<Setting>(s: Setting<Setting, bool>) -> Setting<Setting, bool>",
       "ambiguous_type_parameter", b"Setting")
captured_default = defaults.replace(b"(s: T)", b"(s: T, retry_limit: fn(bool) -> bool)")
lower(captured_default, error="shadowed_method_target", at=captured_default.index(b"fill(s)"))

# Invalid heads must fail before lookup or coverage. Even a concrete
# request cannot make a generic target with an abstract option payload valid.
abstract = b"""record Box<T>(item: option<T>);
protocol Keep { fn keep(x: Self) -> Self; }
impl<U> Keep for Box<U> { keep = keep; }
fn keep<U>(x: Box<U>) -> Box<U> { x }
fn apply<T: Keep>(x: T) -> T { T::keep(x) }
instantiate apply<Box<bool>> as keep_flag;
"""
lower(abstract, error="invalid_option_argument", at=abstract.index(b"U> { keep"))
for bad in (b"slice", b"K", b"u8", b"Self"):
    reject(defaults, b"for Setting<K, bool>", b"for Setting<K, " + bad + b">",
           "invalid_option_argument", bad + b">")
    reject(defaults, b"Setting<bytes, bool>>", b"Setting<bytes, " + bad + b">>",
           "invalid_option_argument", bad + b">")
reject(defaults, b"option<Value>", b"option<Missing>", "expected_option_payload", b"Missing")
reject(defaults, b"option<Value>", b"option<slice>", "expected_option_payload", b"slice")
reject(defaults, b"option<Value>", b"option<option<Value>>", "unsupported_signature", b"option")
reject(defaults, b"-> Self;", b"-> option<Self>;", "unsupported_contract_type", b"Self")
reject(defaults, b"-> T {", b"-> option<T> {", "unsupported_contract_type", b"T")
reject(defaults, b"-> T {", b"-> Setting<bytes, slice> {", "invalid_option_argument", b"slice")
reject(defaults, b"-> T {", b"-> result<T, bool> {", "generic_record_payload", b"T")
reject(defaults, b"Setting<bytes, bool>>", b"Setting<bytes, bytes>>", "missing_impl", b"Setting")
reject(defaults, b"Setting<bytes, u64>> as retries", b"Setting<bytes, bool>> as again",
       "duplicate_instance", b"again")

# Check unused mappings too. The requested flag would mask an incorrect
# fixed key in the return type, and no instance requests a slice key.
unused_defaults = defaults[:defaults.index(b"fn with_default")] + defaults[
    defaults.index(b"private fn enable"):defaults.index(b"fn show")]
reject(unused_defaults, b"s: Setting<K, bool>", b"s: Setting<K, K>", "method_parameter_mismatch", b"Setting")
for result in (b"Setting<K, bytes>", b"Setting<bytes, bool>", b"Setting<K, K>"):
    reject(unused_defaults, b"-> Setting<K, bool>", b"-> " + result, "method_return_mismatch", result)
reject(unused_defaults, b"-> Setting<bytes, u64>", b"-> Setting<bytes, bool>", "method_return_mismatch", b"Setting")
for binder, key, error in [(b"<V>", b"V", "duplicate_impl"), (b"", b"slice", "overlapping_impl")]:
    extra = b"impl" + binder + b" Defaults for Setting<" + key + b", bool> { fill = enable; }"
    lower(unused_defaults + extra, error=error, at=len(unused_defaults) + extra.index(b"Setting"))

# An unused protocol disappears entirely. Check its types even when the
# record comes later and its parameter also occurs in a plain field.
idle = b"""protocol Idle { fn read(x: Self, y: Entry<bool, slice>) -> Entry<bytes, u64>; }
record Entry<V, K>(key: K, plain: V, item: option<V>);
"""
assert lower(idle) == idle[idle.index(b"record Entry"):]
reject(idle, b"Entry<bool, slice>", b"Entry<slice, slice>", "invalid_option_argument", b"slice")
reject(idle, b"Entry<bytes, u64>", b"Entry<slice, u64>", "invalid_option_argument", b"slice")
lower(idle + b"record V(n: u64);", error="ambiguous_type_parameter", at=idle.index(b"V, K"))


# Lower each input separately. The generated read_a and the ordinary
# function named private must call different helpers with the same name.
local = changed(b"fn take", b"private // local to the implementation\nfn take")
owner = work / "owner.oil"
out = lower(local.split(b"fn main")[0])
assert b"private // local to the implementation\nfn take" in out
assert b"fn read_a(v: A) -> u64 { take(v, 1) }" in out
owner.write_bytes(out)
peer = work / "peer.oil"
outside = work / "outside.oil"
helper = b"private fn take(a: A, b: u8) -> u64 { wrap_mul(a.n, b) }\n"
caller = b"""fn private(private: u64) -> u64 { take(A(private), 2) }
fn main() -> unit needs { stdout } { print(read_a(A(3))); print(private(3)) }
"""
peer.write_bytes(lower(helper + caller))
assert peer.read_bytes() == helper + caller
outside.write_bytes(caller)
lower(b"", owner, peer, error="expected at most one file, got", at=2)
for cpu, run in runners.items():
    compiler = run + [work / f"oil-{cpu}"]
    app = work / f"local-{cpu}"
    assert execute(compiler + ["build", owner, peer, "-o", app]) == (b"", b"")
    assert execute(run + [app]) == (b"4\n6\n", b"")
    # Removing the peer's helper must leave its call unresolved.
    report, _ = execute(compiler + ["check", "--json", owner, outside], status=2)
    issue, = json.loads(report)["diagnostics"]
    assert issue["file"] == str(outside) and issue["byte"] == caller.index(b"take"), issue
    absent = work / f"outside-{cpu}"
    execute(compiler + ["build", owner, outside, "-o", absent], status=2)
    assert not absent.exists()

reject(local, b"fn main", b"private fn main", "private_main", b"main")
reject(local, b"fn value", b"private fn value", "private_template", b"private")
reject(local, b"as read_a", b"as take", "duplicate_declaration", b"take")
reject(local, b"fn get", b"private fn get", "expected_method", b"private")
reject(local, b"instantiate", b"private instantiate", "expected_declaration", b"instantiate")
for first, second in [(b"private", b"export"), (b"export", b"private"), (b"private", b"private")]:
    prefix = first + b" "
    lower(prefix + second + b" fn f()->unit{}", error="expected_declaration", at=len(prefix))
for prefix in (b"", b"export ", b"private "):
    extra = prefix + b"fn take()->unit{}\n"
    lower(local + extra, error="duplicate_declaration", at=len(local) + extra.index(b"take"))
    lower(extra + helper, error="duplicate_declaration", at=len(extra) + helper.index(b"take"))
print("Checked private method targets, file-local calls and rejected visibility changes")


# The argument tuple, including its order, is part of both keys. A second
# specialization of the same template can share an implementation.
reject(batches, b"Batch<u64, u64>> as by_id", b"Batch < bytes, u64 > > as duplicate",
       "duplicate_instance", b"duplicate")
reject(batches, b"Batch<bytes, bool>> as alarms", b"Batch<u64, bool>> as alarms", "missing_impl", b"Batch")
reject(batches, b"by_name(Batch", b"merge_three<Batch<bytes, u64>>(Batch", "use_named_instance", b"merge_three")
reject(batches, b"impl<Key>", b"impl<Key, Key>", "duplicate_type_parameter")
reject(batches, b"impl<Key>", b"impl<Key, More>", "unused_type_parameter", b"More")
reject(batches, b"impl<Key>", b"impl<Key, Batch>", "ambiguous_type_parameter", b"Batch")
reject(batches, b"impl<Key>", b"impl<Key, Self>", "ambiguous_type_parameter", b"Self")
reject(batches, b"impl<Key>", b"impl<Key, B, C, D, E>", "type_parameter_limit", b"E")
reject(batches, b"Batch<Key, u64>", b"Batch<Other, u64>", "invalid_record_argument", b"Other")
for invalid in (b"Key", b"Batch", b"i64", b"u8", b"unit", b"Self"):
    reject(batches, b"Batch<bytes, u64>>", b"Batch<" + invalid + b", u64>>",
           "invalid_record_argument", invalid + b",")
for head in (b"Batch", b"Batch<u64>", b"Batch<u64, bool, u64>"):
    reject(batches, b"Batch<Key, u64>", head, "expected_concrete_record", b"Batch")
for args in (b"<>", b"<bytes,>", b"<,u64>", b"<Batch<u64, bool>, bool>", b"<u64,bool,u64,bool,u64>"):
    reject(batches, b"Batch<Key, u64>", b"Batch" + args, "expected_record_arguments", b"Batch")
reject(batches, b"Batch<bytes, u64>>", b"Batch<bytes, u64>", "expected_type_close")
reject(batches, b"combine(a: Self, b: Self)", b"combine(a: Self, b: result<u64, Self>)",
       "generic_record_payload", b"Self>")
reject(batches, b"third: T) -> T", b"third: T) -> result<T, bool>", "generic_record_payload", b"T,")
reject(batches, b"partial: T =", b"partial: result<bool,T>=", "generic_record_payload", b"T>")

# Unused mappings must still agree for every possible receiver, even if
# the only requested instance would make the disagreement invisible.
unused_batches = (batches[:batches.index(b"fn merge_three")] +
                  batches[batches.index(b"fn total"):batches.index(b"fn main")])
reject(unused_batches, b"fn total<K>", b"fn total", "unsupported_signature")
reject(unused_batches, b"fn total<K>", b"fn total<K, U>", "unsupported_signature")
reject(unused_batches, b"x: Batch<K, u64>", b"x: Batch<K, bool>", "method_parameter_mismatch", b"Batch")
reject(unused_batches, b"x: Batch<K, u64>", b"x: Batch<bytes, u64>", "method_parameter_mismatch", b"Batch")
reject(unused_batches, b"y: Batch<K, u64>", b"y: Batch<u64, K>", "method_parameter_mismatch", b"Batch")
reject(unused_batches, b"-> Batch<K, u64>", b"-> Batch<u64, K>", "method_return_mismatch", b"Batch")
reject(unused_batches, b"-> Batch<K, u64>", b"-> Batch<K, u64> needs { stdout }", "method_effect_mismatch")
reject(unused_batches, b"x: Batch<bytes, bool>", b"x: Batch<bool, bytes>", "method_parameter_mismatch")

# The diagonal does not overlap the off-diagonal concrete pair. Two
# different protocols can cover exactly the same concrete type.
pair = b"""record Pair<L,R>(left:L,right:R);
protocol Turn { fn turn(x:Self)->Self; }
protocol Keep { fn turn(x:Self)->Self; }
fn swap<V>(v:Pair<V,V>)->Pair<V,V>{Pair(v.right,v.left)}
fn flag(v:Pair<u64,bool>)->Pair<u64,bool>{Pair(v.left,!v.right)}
fn keep<B,A>(v:Pair<A,B>)->Pair<A,B>{v}
"""
diagonal = b"impl<X> Turn for Pair<X,X>{turn=swap;}\n"
off_diagonal = b"impl Turn for Pair<u64,bool>{turn=flag;}\n"
all_pairs = b"impl<A,B> Turn for Pair<A,B>{turn=keep;}\n"
turns = pair + b"""instantiate turn<Pair<bytes, // first
    bytes>> as flip;
instantiate turn<Pair<u64, bool>> as toggle;
instantiate retain<Pair<u64, bool>> as unchanged;
fn turn<T:Turn>(v:T)->T{let next:T=T::turn(v);next}
fn retain<T:Keep>(v:T)->T{T::turn(v)}
fn main()->unit needs{stdout}{
    print(flip(Pair("left","right")).left);
    if unchanged(toggle(Pair(1,false))).right { print("on") }
}
""" + diagonal + off_diagonal + all_pairs.replace(b"Turn", b"Keep")
out = program("pairs", turns, b"right\non\n")
assert b"let next:Pair<bytes, // first\n    bytes>=swap(v)" in out
reject(turns, b"Pair<u64, bool>> as toggle", b"Pair<bool,u64>> as toggle", "missing_impl", b"Pair")
reject(turns, b"v:Pair<V,V>", b"v:Pair<V,bool>", "method_parameter_mismatch", b"Pair")
reject(turns, b"v:Pair<A,B>", b"v:Pair<A,A>", "method_parameter_mismatch", b"Pair")
reject(turns, b"->Pair<A,B>", b"->Pair<B,A>", "method_return_mismatch", b"Pair")
for a, b in [(diagonal, diagonal.replace(b"X", b"Y")),
             (all_pairs, all_pairs.replace(b"Pair<A,B>", b"Pair<B,A>"))]:
    lower(pair + a + b, error="duplicate_impl", at=len(pair + a) + b.index(b"Pair"))


# Compare every ordered pair of patterns against ordinary Python sets.
# Up to renaming there are 16 fixed, eight partially fixed, one diagonal
# and one unrestricted pattern. No named instance triggers these checks.
scalars = ("u64", "bool", "bytes", "slice")


def pair_pattern(a, b):
    params = "<X,Y>" if b == "Y" else "<X>" if "X" in (a, b) else ""
    head = f"Pair<{a},{b}>"
    source = (f"impl{params} Turn for {head}{{turn=TARGET;}}"
              f"fn TARGET{params}(x:{head})->{head}{{x}}\n").encode()
    covered = {(x, y) for x, y in product(scalars, repeat=2)
               if a in (x, "X") and b in (y, "X", "Y") and (a != b or x == y)}
    return source, covered


patterns = [pair_pattern(a, b) for a, b in product((*scalars, "X"), repeat=2)]
patterns.append(pair_pattern("X", "Y"))
for (first, left), (second, right) in product(patterns, repeat=2):
    prefix = pair.split(b"fn swap")[0] + first.replace(b"TARGET", b"first")
    source = prefix + second.replace(b"TARGET", b"second")
    if left & right:
        lower(source, error="duplicate_impl" if left == right else "overlapping_impl",
              at=len(prefix) + second.index(b"Pair"))
    else:
        lower(source)
print(f"Checked {len(patterns)**2} ordered implementation pairs without instantiation")


# A bad protocol declaration must fail even with no impl or instance.
unused = b"protocol Idle { fn read(x: Self) -> i64[0..=1]; }"
for bound in (b"0..1", b"0.. =1", b"0. .=1", b"0..=", b"+1..=2", b"0..=END",
              b"0..=1+2", b"-..=2", b"--2..=0", b"0..=1,2", b"0..=1..=2"):
    reject(unused, b"0..=1", bound, "expected_signed_range")
for bound, bad in [(b"-9223372036854775809..=0", b"-9223372036854775809"),
                   (b"0..=9223372036854775808", b"9223372036854775808"),
                   (b"0..=18446744073709551616", b"18446744073709551616")]:
    reject(unused, b"0..=1", bound, "signed_bound_overflow", bad)
reject(unused, b"0..=1", b"-7..=-8", "empty_signed_range", b"-8")
for actual in (b"i64", b"u64", b"i64[-8..=0]", b"i64[-6..=0]", b"i64[-7..=1]", b"i64[-7..=-1]"):
    reject(edges, b"k: i64[-7..=0],", b"k: " + actual + b",", "method_parameter_mismatch", actual)
    reject(edges, b"i64[-007..=00]", actual, "method_return_mismatch", actual)
reject(edges, b"use_n: bool", b"use_n: u64", "method_parameter_mismatch", b"u64")
reject(edges, b"b: Box", b"b: bool", "method_parameter_mismatch", b"bool")
reject(edges, b"n: i64[-9223372036854775808..=9223372036854775807]",
       b"n: i64[-9223372036854775807..=9223372036854775807]", "method_parameter_mismatch", b"i64")
reject(edges, b"raw: i64", b"raw: u64", "method_parameter_mismatch")

# Removing an instance cannot hide a broken mapping. Neither a wider
# interval nor a different but equally sized payload satisfies a method.
no_echo = tanks.replace(b"instantiate report<EchoGauge> as report_echo;", b"")
reject(no_echo, b"echo_delta(g: EchoGauge, by: i64[-20..=20]",
       b"echo_delta(g: EchoGauge, by: i64[-21..=20]", "method_parameter_mismatch", b"i64")
reject(no_echo, b"result<EchoGauge, Fault>", b"result<FloatGauge, Fault>",
       "method_return_mismatch", b"result")
reject(tanks, b"result<FloatGauge, Fault>", b"result<FloatGauge, bytes>",
       "method_return_mismatch", b"result")
for old, new in [
    (b"b: result<Reading, Reading>", b"b: result<Reading, bytes>"),
    (b"mode: Direction", b"mode: Reading"),
    (b"spec: Limits<u64, bool>", b"spec: Limits<bool, u64>"),
    (b"text: option<bytes>,\n", b"text: option<bool>,\n"),
    (b"fn(u64, bool,) -> bool", b"fn(bool, u64) -> bool"),
    (b"fn(u64, bool,) -> bool", b"fn(u64) -> bool"),
    (b"fn(u64, bool,) -> bool", b"fn(u64, bool) -> u64"),
]:
    reject(payloads, old, new, "method_parameter_mismatch")
reject(payloads, b"bool,) -> bool) -> option<bytes>", b"bool,) -> bool) -> option<bool>",
       "method_return_mismatch", b"option")
for annotation in (b"option<Self>", b"option<i64>", b"option<slice>", b"result<i64, Self>",
                   b"result<Self, u8>", b"Limits<Self, bool>", b"Limits<u64>", b"Self<u64>"):
    reject(payloads, b"other: result<Self, Self>", b"other: " + annotation, "unsupported_contract_type")
for callback in (b"fn(Self) -> bool", b"fn(i64) -> bool", b"fn(u64) -> T",
                 b"fn(u64) -> bool needs { stdout }"):
    reject(tanks, b"enabled: fn(u64) -> bool) -> result", b"enabled: " + callback + b") -> result",
           "expected_callback_type")
reject(tanks, b"result<T, Fault> =", b"option<T> =", "ambiguous_type_use")
reject(tanks, b"result<T, Fault> =", b"result<T, i64> =", "unsupported_contract_type")
reject(tanks, b"result<T, Fault> =", b"result<T, Fault> +", "ambiguous_type_use")
reject(tanks, b"result<T, Fault> =", b"result<T, Fault> = let T =", "ambiguous_type_use")

# Only the second implementation collides with the callback. The same
# name is harmless if its method is never dispatched by this template.
captured = tanks.replace(b"enabled", b"select_echo")
lower(captured, error="shadowed_method_target", at=captured.index(b"select(sample, select_echo)"))
assert b"select_float(sample, select_echo)" in lower(captured.replace(
    b"instantiate report<EchoGauge> as report_echo;", b""))
program("unused_mapping", captured.replace(b"T::select(sample, select_echo)", b"ok(sample)"),
        b"Deviation in mm -35\nDeviation in mm 130\nDeviation in mm 130\nDeviation in mm 1020\n")
shadow = changed(b"fn main", b"fn apply(value: fn(u64) -> u64) -> u64 { value(3) }\nfn main")
shadow = shadow.replace(b"print(read_a(A(3)))", b"print(apply(twice))")
shadow += b"fn twice(n: u64) -> u64 { wrap_add(n, n) }\n"
program("shadow", shadow, b"6\n")
reject(shadow, b"value(3)", b"value<A>(A(3))", "use_named_instance")
print("Checked signed intervals, payload agreement and callback conflicts")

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

# Check concrete bodies with Oil, even after a successful lowering.
def compiler_rejects(source, diagnostic, flags=()):
    invalid = work / "invalid.oil"
    invalid.write_bytes(lower(source))
    for compiler in compilers:
        report, _ = execute(compiler + ["check", *flags, "--json", invalid], status=2)
        info = json.loads(report)
        assert not info["ok"] and info["diagnostics"][0]["message"] == diagnostic, info
        absent = work / "invalid"
        table = work / "invalid.map"
        execute(compiler + ["build", *flags, "--map", table, invalid, "-o", absent], status=2)
        assert not absent.exists() and not table.exists()


for old, new, diagnostic in [
    (b"wrap_add(a.n, b)", b'write("oops"); wrap_add(a.n, b)', "missing effect"),
    (b"get(v, 1)", b"get(0, 1)", "record argument mismatch"),
    (b"read_a(A(3))", b"read_a(B(3))", "record argument mismatch"),
    (b"get(v, 1)", b"get(v, 256)", "argument outside declared range"),
]:
    compiler_rejects(changed(old, new), diagnostic)
for old, new, diagnostic in [
    (b"970), -5", b"970), -21", "argument outside declared range"),
    (b"g.depth - 1000 + by", b"g.depth - 1000 + by + 1", "return outside declared range"),
    (b"g.depth - 1000 + by", b"g.depth + 9223372036854775807", "possible i64 overflow"),
    (b"g.depth - 1000 + by", b"g.depth + g.channel", "operator type mismatch"),
    (b"fn monitored(channel: u64) -> bool {", b"fn monitored(channel: u64) -> bool needs { stdout } {",
     "callback must be pure"),
]:
    compiler_rejects(tanks.replace(old, new), diagnostic)

compiler_rejects(batches.replace(b"by_name(Batch", b"by_id(Batch"), "record argument mismatch")
for old, new, diagnostic in [
    (b"some(true)", b"some(1)", "record update base type mismatch"),
    (b"flag(quiet)", b'flag(Setting("sound", some(1)))', "record argument mismatch"),
    (b"let quiet", b'let unset = Setting("sound", none); let quiet', "cannot infer option payload"),
]:
    compiler_rejects(defaults.replace(old, new), diagnostic, strict)


# Match each reported source span against the actual output.
def report_for(source, output):
    report = json.loads(lower(source, "--specialize", "--report"))
    assert report["schema"] == "oil.oprotocol.v1"
    assert report["sourceBytes"] == len(output)
    rows = report["instances"]
    assert report["instanceCount"] == len(rows) == len({row["name"] for row in rows})
    for row in rows:
        start = row["sourceOffset"]
        body = output[start:start + row["sourceBytes"]]
        assert body.endswith(b"}") and b"fn " + row["name"].encode() + b"(" in body, row
    return [(row["template"], row["type"], row["name"]) for row in rows]


delays_path = here / "delays.oprotocol"
delays = delays_path.read_bytes()
typed = ("--specialize",)
expected = b"12\n10\n7\n"
manual = delays.split(b"protocol Delay")[0] + delays[delays.index(b"private fn"):delays.index(b"fn total")]
manual += delays[delays.index(b"fn main"):].replace(
    b"total<Reading<bytes, u64>>", b"sum_measured").replace(b"total<Reading<bytes, bool>>", b"sum_missed")
manual += b"""
private fn sum_measured(x: Reading<bytes,u64>, y: Reading<bytes,u64>) -> u64 {
    wrap_add(measured(x), measured(y))
}
private fn sum_missed(x: Reading<bytes,bool>, y: Reading<bytes,bool>) -> u64 {
    wrap_add(connection(x), connection(y))
}
"""
out = program("delays", delays, expected, manual, (b"__oprotocol_000", b"__oprotocol_001"), typed)
assert lower(b"", *typed, delays_path) == out
assert b"by_id" not in out and out.count(b"__oprotocol_000(") == 3
assert b"wrap_add(measured(a), measured(b))" in out and b"wrap_add(connection(a), connection(b))" in out
types = ["Reading<bytes,u64>", "Reading<bytes,bool>"]
assert report_for(delays, out) == [("total", t, f"__oprotocol_{i:03}") for i, t in enumerate(types)]

# Forward the caller's type and select the inner instance separately
# for each copy. Calls in unselected templates do not add instances.
forward = delays.replace(b"print(total<", b"print(pair<") + b"""
fn pair<V: Delay>(x: V, y: V) -> u64 { total<V>(x, y) }
fn dormant<V: Delay>(x: V) -> u64 { by_id(Reading(0, some(0)), Reading(1, none)) }
"""
out = program("forward", forward, expected, lower_args=typed)
assert b"by_id" not in out and b"dormant" not in out
assert report_for(forward, out) == [
    (name, t, f"__oprotocol_{2*j+i:03}") for j, name in enumerate(("pair", "total")) for i, t in enumerate(types)
]
# A type argument list inside a method argument has its own commas.
inside = delays.split(b"fn main")[0] + b"""
fn keep<T: Delay>(x: T) -> T { x }
fn single<T: Delay>(x: T) -> u64 { T::minutes(keep<Reading<bytes, u64>>(x)) }
fn main() -> unit needs { stdout } { print(single<Reading<bytes, u64>>(Reading("Park", some(42)))) }
"""
out = program("inside", inside, b"42\n", lower_args=typed)
assert b"measured(__oprotocol_001(x))" in out
lower(inside.replace(b">>(x))", b">>(x), x)"), *typed, error="call_arity_mismatch")

# An explicit alias and a typed call share the same body. Preserve
# comments in the type argument and ignore matching text in literals.
mixed = changed(b"print(read_a(A(3)))", b'write("value<B>(x) "); print(read_a(A(value< // use\n A>(A(3)))))')
out = program("mixed", mixed, b"value<B>(x) 5\n", lower_args=typed)
assert report_for(mixed, out) == [("value", "A", "read_a")] and b"// use\n" in out
no_calls = shadow.replace(b"fn apply(value:", b"fn apply(read_a:").replace(b"value(3)", b"read_a(3)")
out = program("no_calls", no_calls, b"6\n", lower_args=typed)
assert report_for(no_calls, out) == [] and b"fn read_a" not in out
assert report_for(shadow, lower(shadow, *typed)) == []

# A third, otherwise legal type has no implementation. Adding both a
# blanket mapping and a concrete one makes the same request ambiguous.
third = delays + b"""
fn third(a: Reading<bytes, bytes>) -> u64 { total<Reading<bytes, bytes>>(a, a) }
"""
overlap = third + b"""
private fn label<K>(x: Reading<K, bytes>) -> u64 { 1 }
impl<K> Delay for Reading<K, bytes> { minutes = label; }
impl Delay for Reading<bytes, bytes> { minutes = other; }
private fn other(x: Reading<bytes, bytes>) -> u64 { 2 }
"""
for flags in (typed, (*typed, "--report")):
    lower(third, *flags, error="missing_impl", at=third.rindex(b"Reading"))
    lower(overlap, *flags, error="overlapping_impl", at=overlap.index(b"Reading", overlap.rindex(b"impl ")))
    duplicate = delays + b"impl Delay for Reading<bytes, bool> { minutes = connection; }"
    lower(duplicate, *flags, error="duplicate_impl", at=duplicate.rindex(b"Reading"))
    lower(delays.replace(b"total<Reading<bytes, u64>>", b"total"), *flags, error="expected_type_argument")
    lower(third.replace(b"Reading<bytes, bytes>", b"Reading<bytes, slice>"), *flags,
          error="invalid_option_argument")
    lower(delays.replace(b"u64>>(", b"u64>=>("), *flags, error="expected_record_arguments")
    lower(delays + b"fn __oprotocol_000()->unit{}", *flags, error="reserved_instance_name")
    lower(captured, *flags, error="shadowed_method_target", at=captured.index(b"select(sample, select_echo)"))
    lower(no_calls.replace(b"read_a(3)", b"value<A>(A(3))"), *flags, error="shadowed_instance")
    lower(forward.replace(b"total<V>", b"total<B>"), *flags, error="expected_concrete_record")
compiler_rejects(lower(changed(b"read_a(A(3))", b"value<A>(B(3))"), *typed), "record argument mismatch", strict)
print("Checked call-driven specialization, forwarding, aliases, unused templates and ambiguous dispatch")


def optional_substitutions():
    # The two optional parameters occur out of order, one twice. Each
    # implementation covers 16 tuples, including two independent slices.
    values = {"u64": "12", "bool": "false", "bytes": '"key"', "slice": "packed_slice(0,2)"}
    payloads = ("u64", "bool", "bytes")
    lines = [
        "record Row<A,B,C,D>(last:option<D>,a:A,old:option<B>,c:C,next:option<B>);",
        "protocol Identify { fn tag(x:Self)->u64; }",
        "fn read<T:Identify>(x:T)->u64{let row:T=x;T::tag(row)}",
    ]
    calls, expected = [], []
    for tag, (b, d) in enumerate(product(payloads, repeat=2)):
        lines += [
            f"impl<X,Y> Identify for Row<Y,{b},X,{d}>{{tag=tag{tag};}}",
            f"fn tag{tag}<K,V>(x:Row<K,{b},V,{d}>)->u64{{match x.next{{some(v){{{tag}}}none{{99}}}}}}",
        ]
        for a, c in product(values, repeat=2):
            name = f"read{len(calls)}"
            lines.append(f"instantiate read<Row<{a},{b},{c},{d}>> as {name};")
            args = f"some({values[d]}),{values[a]},none,{values[c]},some({values[b]})"
            calls.append(f"print({name}(Row({args})));")
            expected.append(f"{tag}\n")
    source = "\n".join(lines + ["fn main()->unit needs{stdout}{"] + calls + ["}"])
    return source.encode(), "".join(expected).encode()


optional, tags = optional_substitutions()
out = program("optional", optional, tags)
assert out.count(b"let row:Row<") == 144 and out.count(b"fn tag") == 9
print("Checked generic option fields, shadowing and 144 mixed record instances")


def substitutions(shared, automatic=False):
    # One record declaration and every ordered tuple. The generic target
    # reads the tag, while each of the 256 concrete targets knows its tag.
    lines = [
        "record Quad<A,B,C,D>(a:A,b:B,c:C,d:D,tag:u64);",
        "protocol Tagged { fn tag(x:Self)->u64; }",
        "fn read<T:Tagged>(x:T)->u64{T::tag(x)}",
    ]
    if shared:
        lines += [
            "impl<W,X,Y,Z> Tagged for Quad<Z,W,Y,X>{tag=read_tag;}",
            "fn read_tag<A,B,C,D>(x:Quad<A,B,C,D>)->u64{x.tag}",
        ]
    values = {"u64": "12", "bool": "true", "bytes": '"key"', "slice": "packed_slice(0,2)"}
    calls = []
    for index, kinds in enumerate(product(values, repeat=4)):
        record = f"Quad<{','.join(kinds)}>"
        if not shared:
            lines += [
                f"impl Tagged for {record}{{tag=read_tag{index};}}",
                f"fn read_tag{index}(x:{record})->u64{{{index}}}",
            ]
        if not automatic:
            lines.append(f"instantiate read<{record}> as read{index};")
        call = f"read<{record}>" if automatic else f"read{index}"
        args = ",".join(values[k] for k in kinds)
        calls.append(f"print({call}(Quad({args},{index})));")
    return "\n".join(lines + ["fn main()->unit needs{stdout}{"] + calls + ["}"]).encode()


expected_tags = b"".join(f"{i}\n".encode() for i in range(256))
matrix = substitutions(True)
out = program("shared", matrix, expected_tags)
assert out.count(b"fn read_tag") == 1 and out.count(b"read_tag(x)") == 256
program("distinct", substitutions(False), expected_tags)
auto = substitutions(True, automatic=True)
out = program("auto", auto, expected_tags, lower_args=typed)
assert len(report_for(auto, out)) == 256 and b"fn __oprotocol_255(" in out
lower(auto + b"fn alt<T:Tagged>(x:T)->T{x} fn extra(x:Quad<u64,u64,u64,u64>)->unit{"
      b"let y=alt<Quad<u64,u64,u64,u64>>(x);}", *typed, error="instance_limit")
last = b"impl Tagged for Quad<slice,slice,slice,slice>{tag=read_tag;}"
lower(matrix + last, error="overlapping_impl", at=len(matrix) + last.index(b"Quad"))
lower(matrix + b"fn another<X:Tagged>(x:X)->X{x} instantiate another<Quad<u64,u64,u64,u64>> as extra;",
      error="instance_limit")
print("Checked coherence and all 256 argument lists with shared and distinct implementations")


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
out = program("two_of_many", full, b"3\n259\n", lower_args=typed)
assert report_for(full, out) == [("measure", "R0", "m0"), ("measure", "R255", "m255")]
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

# Exercise the final method and parameter after fourteen ranged formals,
# including the return bound on the generated instance itself.
bounded = wide.replace(b"->u64", b"->i64[-15..=15]").replace(b"wrap_add(x.n,x15)", b"-x15")
for i in range(1, 16):
    bounded = bounded.replace(f"x{i}:u64".encode(), f"x{i}:i64[-{i}..={i}]".encode())
out = program("bounded", bounded, b"-15\n")
assert b"fn call_last(x:R)->i64[-15..=15]" in out
reject(bounded, b"x15:i64[-15..=15])->i64[-15..=15]{", b"x15:i64[-15..=16])->i64[-15..=15]{",
       "method_parameter_mismatch", b"i64")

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
