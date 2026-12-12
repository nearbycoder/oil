"""Oil inputs and independent line-by-line predictions for value arrays."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX = 2**64 - 1


def matrix(kind, low, high, display):
    """Cross all presence masks with every fixed and dynamic position."""
    option = f"option<{kind}>"

    def literal(x):
        if x is None:
            return "none"
        value = f'"{x}"' if kind == "bytes" else x
        return f"some({value})"

    def show(x):
        return "-" if x is None else f"<{x}>"

    def dump(row):
        return "|" + "".join(map(show, row))

    def updated(row, index, x):
        result = row.copy()
        result[index] = x
        return dump(result)

    definitions = [f"""
const TWO: u64[1..=4] = 2;

fn show(value: {option}) -> unit needs {{ stdout }} {{
    match value {{
        none {{ write("-") }}
        some(x) {{ write("<"); write({display}); write(">") }}
    }}
}}

fn miss(i: u64) -> unit needs {{ stdout }} {{ write("!"); write(i) }}

fn read(r: result<{option}, u64>) -> unit needs {{ stdout }} {{
    match r {{ err(i) {{ miss(i) }} ok(x) {{ show(x) }} }}
}}
"""]
    calls, lines = [], []
    for n in range(1, 5):
        ty = f"[{option}; ({n} * TWO + 1) / TWO]"
        # Dump via ordinary reads; the copies below use equivalent expressions.
        fields = " ".join(f"show(a[{i}]);" for i in range(n))
        fixed = []
        for i in range(n):
            index = f"(TWO * {i} + 1) / TWO"
            fixed.append(f"    show(alias[{index}]);")
            fixed.append(f"    dump{n}(array_with(alias, {index}, none));")
            fixed.append(f"    dump{n}(array_with(a, {index}, {literal(high)}));")
        dynamic = ""
        if n < 4:
            dynamic = f"""
    let r: result<{ty}, u64> = array_set(alias, i, none);
    match r {{ ok(b) {{ dump{n}(b) }} err(e) {{ miss(e) }} }};
    match array_set(a, i, {literal(low)},) {{
        err(k) {{ miss(k) }}
        ok(c) {{ dump{n}(c); read(array_get(c, i)) }}
    }};"""
        fixed_body = "\n".join(fixed)
        definitions.append(f"""
fn dump{n}(a: {ty}) -> unit needs {{ stdout }} {{
    write("|"); {fields}
}}

fn dynamic{n}(a: {ty}, i: u64) -> unit needs {{ stdout }} {{
    let alias = a;
    read(array_get(a, i));{dynamic}
    dump{n}(alias); dump{n}(a); print("")
}}

fn check{n}(a: {ty}) -> unit needs {{ stdout }} {{
    let alias = a;
{fixed_body}
    dump{n}(a); dump{n}(alias); print("");
    for i in range({n + 1}) {{ dynamic{n}(alias, i) }}
}}
""")
        for mask in range(1 << n):
            row = [(high if i % 2 else low) if mask & (1 << i) else None for i in range(n)]
            items = ", ".join(map(literal, row))
            calls.append(f"check{n}([{items},]);")
            fixed_line = "".join(show(x) + updated(row, i, None) + updated(row, i, high)
                                 for i, x in enumerate(row))
            lines.append(fixed_line + dump(row) * 2)
            for i in range(n + 1):
                if i < n:
                    line = show(row[i])
                    if n < 4:
                        line += updated(row, i, None) + updated(row, i, low) + show(low)
                else:
                    line = f"!{i}" * (3 if n < 4 else 1)
                lines.append(line + dump(row) * 2)

        # Infer the literal from its first element, even when the rest are absent.
        row = [high] + [None] * (n - 1)
        calls.append(f"let row{n} = [{', '.join(map(literal, row))}];")
        for i in (2**32, 2**61, 2**63 + n - 1, MAX):
            calls.append(f"dynamic{n}(row{n}, {i});")
            lines.append(f"!{i}" * (3 if n < 4 else 1) + dump(row) * 2)
    main = "fn main() -> unit needs { stdout } {\n    " + "\n    ".join(calls) + "\n}\n"
    return "".join(definitions) + main, ("\n".join(lines) + "\n").encode()


def programs():
    for kind, low, high, display in [
        ("u64", "0", str(MAX), "x"),
        ("bool", "false", "true", 'if x { "true" } else { "false" }'),
        ("bytes", "", "full", "x"),
    ]:
        yield kind, *matrix(kind, low, high, display)
    for name in ("flow", "slots"):
        yield name, (HERE / f"{name}.oil").read_text(), (HERE / f"{name}.out").read_bytes()
    # Repeated hits and misses exercise stack balance. The read sees
    # updated values, absence, present zero, and an error within each cycle.
    yield "loop", """
fn main() -> unit needs { stdout } {
    let original = [some(10), none, some(0)];
    let total = fold j in range(16) with start = 0 {
        fold i in range(65536) with sum = start {
            let k = i % 8;
            let row = match array_set(original, k, some(7)) {
                ok(copy) { copy }
                err(e) { original }
            };
            let delta = match array_get(row, k % 4) {
                err(index) { index }
                ok(x) { match x { none { 20 } some(n) { n } } }
            };
            wrap_add(sum, delta)
        }
    };
    print(total)
}
""", f"{16 * (65536 // 8) * sum([7, 7, 7, 3, 10, 20, 0, 3])}\n".encode()


def direct(native):
    # oarray reserves these names. Visible functions must win even when
    # their signatures match and the index is invalid for the builtin.
    helpers = """
fn array_get(a: [option<u64>; 1], i: u64) -> result<option<u64>, u64> {
    ok(a[0])
}
private fn array_with(a: [option<u64>; 1], i: u64, x: option<u64>) -> [option<u64>; 1] {
    [some(42)]
}
fn array_set(a: [option<u64>; 1], i: u64, x: option<u64>) -> result<[option<u64>; 1], u64> {
    ok([x])
}
"""
    main = """
fn main() -> unit needs { stdout } {
    let array_get = [some(41)];
    let b = array_with(array_get, 1, none);
    match array_get(b, 1) {
        ok(v) { match v { some(n) { print(n) } none { print("-") } } }
        err(i) { print(i) }
    };
    match array_set(b, 1, array_get[0]) {
        ok(c) { match c[0] { some(n) { print(n) } none { print("-") } } }
        err(i) { print(i) }
    }
}
"""
    yield "prior", helpers + main, b"42\n41\n"
    yield "forward", main + helpers, b"42\n41\n"
    if native:
        yield "callback", """
fn inc(n: u64) -> u64 { wrap_add(n, 1) }
fn apply(array_set: fn(u64)->u64) -> u64 { array_set(41) }
fn main() -> unit needs { stdout } {
    match array_set([some(0)], 0, some(apply(inc))) {
        ok(a) { match a[0] { some(n) { print(n) } none { print("-") } } }
        err(i) { print(i) }
    }
}
""", b"42\n"


def hidden():
    # These helpers shadow only within their own file.
    owner = """
private fn array_get() -> u64 { 0 }
private fn array_set() -> u64 { 0 }
private fn array_with() -> u64 { 0 }
fn index() -> u64 { wrap_add(array_get(), wrap_add(array_set(), array_with())) }
"""
    main = """
fn read() -> result<option<u64>, u64> {
    let a = array_with([some(7)], 0, none);
    let b = try array_set(a, index(), some(42));
    array_get(b, index())
}
fn main() -> unit needs { stdout } {
    match read() {
        ok(v) { match v { some(n) { print(n) } none { print("-") } } }
        err(e) { print(e) }
    }
}
"""
    return owner.encode(), main.encode(), b"42\n"


DROP = "discarded result (use it on every path or bind with let _discard_REASON)"


def shared_errors():
    """The lowerer should also reject each of these at the marked byte."""
    for kind, scalar, wrong in [
        ("u64", "0", "some(false)"),
        ("bool", "false", 'some("")'),
        ("bytes", '""', "some(0)"),
    ]:
        value = f"some({scalar})"
        row = f"[option<{kind}>;4]"
        for length in ("0", "1+2*2", str(MAX)):
            yield (f"length-{kind}-{length}", f"fn f(a:[option<{kind}>;@{length}])->unit{{}}",
                   "option array length must be 1..4")
        yield (f"fifth-{kind}", f"fn f()->unit{{let a=[{value},none,none,none,@none];}}",
               "option array literal exceeds 4 elements")
        yield (f"set-four-{kind}", f"fn f(a:{row})->unit{{let r=array_set(@a,0,none);}}",
               "array_set result supports at most 3 option elements")
        yield (f"result-four-{kind}", f"fn f(r:result<@{row},u64>)->unit{{}}",
               "invalid result payload type")
        yield (f"mixed-{kind}", f"fn f()->unit{{let a=[{value},@{wrong}];}}", "mixed array element types")
        for op in ("array_set", "array_with"):
            for tag, v in [("scalar", scalar), ("type", wrong)]:
                yield (f"{op}-{kind}-{tag}", f"fn f()->unit{{let a={op}([{value}],0,@{v});}}",
                       "array replacement type mismatch")
        for op, suffix in [("array_set", ",none"), ("array_get", "")]:
            yield (f"index-{op}-{kind}", f"fn f(a:[option<{kind}>;1])->unit{{let r={op}(a,@a[0]{suffix});}}",
                   "array index must be u64")

    for n in range(1, 5):
        head = f"const N:u64={n};fn f(a:[option<bool>;N])->unit{{let b="
        yield f"past-{n}", head + "a[@N];}", "array index out of bounds"
        yield f"with-past-{n}", head + "array_with(a,@(N-1)+1,none);}", "array index out of bounds"
    for name, expr, reason in [
        ("overflow", f"({MAX}@+1)%2+1", "possible addition overflow"),
        ("negative", "(0@-1)+2", "possible underflow"),
        ("zero", "2@/(2-2)", "possible division by zero"),
    ]:
        yield f"size-{name}", f"fn f(a:[option<bool>;{expr}])->unit{{}}", reason
        yield f"read-{name}", f"fn f()->unit{{let x=[some(0),none][{expr}];}}", reason
        yield f"with-{name}", f"fn f()->unit{{let a=array_with([some(0),none],{expr},none);}}", reason

    for name, body, reason in [
        ("unbound", "let a=[@none,some(0)];", "cannot infer option payload"),
        ("bare", "let a=[@none];", "cannot infer option payload"),
        ("try-value", "let x=@try [some(0)][0];", "try expects result"),
        ("fold", "let x=fold i in range(2) with a=[some(0)]{[some(false)]}@;", "fold type changed"),
        ("join", "let x=if true{[some(0)]}else{[0,0]}@;", "branches have different types"),
        ("word", "let x=array_set([0],0,@some(0));", "array replacement type mismatch"),
    ]:
        yield name, "fn f()->unit{" + body + "}", reason

    for name, binding in [
        ("length", "a:[option<u64>;2]=[some(0)]"),
        ("kind", "a:[option<bool>;1]=[some(0)]"),
        ("words", "a:[u64;2]=[some(0)]"),
        ("option", "x:option<u64>=[some(0)]"),
        ("scalar", "x:u64=[some(0)][0]"),
        ("unchecked", "x:option<u64>=array_get([some(0)],0)"),
        ("get", "x:result<[option<u64>;1],u64>=array_get([some(0)],0)"),
        ("set", "x:result<option<u64>,u64>=array_set([some(0)],0,none)"),
        ("get-type", "x:result<option<bool>,u64>=array_get([some(0)],0)"),
        ("set-type", "x:result<[option<bool>;1],u64>=array_set([some(0)],0,none)"),
        ("get-word", "x:result<option<u64>,u64>=array_get([0],0)"),
    ]:
        yield "bind-" + name, f"fn f()->unit{{let {binding}@;}}", "binding type mismatch"

    for i, inner in enumerate(("i64", "u8", "u64[0..=1]", "slice", "[u64;1]", "option<bool>", "result")):
        yield f"inner-{i}", f"fn f(a:[option<@{inner}>;1])->unit{{}}", "invalid option payload type"
    yield "error-option", "fn f(x:result<u64,@option<bool>>)->unit{}", "invalid result payload type"
    yield "nested", "fn f(x:option<@option<bool>>)->unit{}", "invalid option payload type"
    yield "array-option", "fn f(x:option<@[option<bool>;1]>)->unit{}", "invalid option payload type"

    # Mutate the corresponding successful program by exactly one word.
    slots = (HERE / "slots.oil").read_text().split("fn main()", 1)[0]
    for name, old, new in [
        ("args", "b: [option<u64>; 4]) -> unit needs { stdout } {",
         "b: [option<u64>; 4], x: u64) -> unit needs { stdout } @{"),
        ("result-args", "tail: [u64; 4]) -> unit needs { stdout } {",
         "tail: [u64; 5]) -> unit needs { stdout } @{"),
        ("locals", "dump(array_with", "let @extra = 0; dump(array_with"),
        ("result-locals", "report(g);", "let @extra = 0; report(g);"),
    ]:
        assert slots.count(old) == 1
        reason = "too many argument slots" if name.endswith("args") else "too many local slots (limit 64)"
        yield name, slots.replace(old, new), reason


def rejections(family):
    yield from shared_errors()
    yield "assign", "fn f()->unit{let a=[some(0)];a[0]@=none;}", "arrays are immutable"
    yield "bad-error", "fn f(x:result<@[option<bool>;1],bool>)->unit{}", "invalid result payload type"
    yield "error-array", "fn f(x:result<u64,@[option<bool>;1]>)->unit{}", "invalid result payload type"
    pe, wasm = family == "pe", family == "wasm"
    for name, ty in [("option", "option<T>"), ("array", "[option<T>;1]")]:
        if wasm:
            yield "generic-" + name, f"fn f@<T>(x:{ty})->unit{{}}", "generic functions are unsupported"
        else:
            marked = ty.replace("<T>", "<@T>")
            yield "generic-" + name, f"fn f<T>(x:{marked})->unit{{}}", "invalid option payload type"
    yield "word-first", "fn f()->unit{let a=[0,@some(0)];}", "array element must be u64"
    yield "word-set", "fn f(a:[u64;8])->unit{let r=array_set(@a,0,0);}", "array_set result supports at most 7 elements"
    yield "local-index", "fn f()->unit{let k=0;let x=[some(0)][@k];}", "unknown constant"
    yield ("dynamic-with", "fn f(i:u64)->unit{if i==0{let a=array_with([some(0)],@i,none);}}",
           "unknown constant")
    yield ("variant", "enum E{Row(@[option<bool>;1])}", "invalid variant payload type")
    yield ("try-error", "fn f()->result<u64,bool>{let a=@try array_set([some(0)],0,none);ok(0)}",
           "try error type mismatch")
    yield ("outer-match", "fn f()->unit{match array_get([some(0)],0){@none{}some(x){}}}",
           "expected ok or err match arm" if pe else "expected ok or err")
    yield ("inner-match", "fn f()->unit{match [some(0)][0]{@ok(x){}err(e){}}}", "expected some or none")
    for name, ty, value, reason in [
        ("word", "[u64;2]", "[some(0)]", "array argument mismatch"),
        ("kind", "[option<bool>;1]", "[some(0)]", "array argument mismatch"),
        ("width", "[option<u64>;1]", "[some(0),none]", "array argument mismatch"),
        ("result", "result<[option<u64>;1],u64>", "array_get([some(0)],0)", "result argument mismatch"),
    ]:
        call, body = f"@take({value})", ""
        if name == "result":
            body = "match a{ok(x){}err(e){}}"
            if wasm:
                call = f"take(@{value})"
            if pe:
                call = f"take({value}@)"
        yield f"call-{name}", f"fn take(a:{ty})->unit{{{body}}}fn f()->unit{{{call}}}", reason
    effect = "cell(0)@" if pe else "@cell(0)"
    for name, expr in [
        ("element", f"[some(0),some({effect})][0]"),
        ("index", f"array_get([some(0)],{effect})"),
        ("miss", f"array_set([some(0)],1,some({effect}))"),
    ]:
        yield f"effect-{name}", f"fn f()->unit{{let x={expr};}}", "workspace requires native" if pe else "missing effect"
    for op, args in [("array_get", "[some(0)],0"), ("array_set", "[some(0)],0,none")]:
        call = f"{op}({args})"
        if family == "native":
            yield "unused-" + op, f"fn f()->unit{{let @x={call};}}", DROP
            yield "discard-" + op, f"fn f()->unit{{@{call};}}", DROP
        elif pe:
            yield "discard-" + op, f"fn f()->unit{{{call}@;}}", "unused value"
        else:
            yield "discard-" + op, f"fn f()->unit{{{call};@}}", "unused expression"
    if not pe:
        yield "export-array-in", "export fn f(x:[option<bool>;1]@)->unit{}", "export requires scalar parameters"
        yield "export-array-out", "export fn f()->[option<bool>;1]@{[none]}", "export requires scalar return"
    if wasm:
        message = "cannot export typed result: host ABI requires result<u64, u64>"
        yield "export-in", "export fn f(x:@result<[option<bool>;1],u64>)->unit{}", message
        yield "export-out", "export fn f()->@result<[option<bool>;1],u64>{ok([none])}", message
