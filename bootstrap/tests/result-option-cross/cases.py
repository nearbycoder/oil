"""Direct optional successes, concrete record controls and exact output."""
from itertools import product
from pathlib import Path
from string import Template

HERE = Path(__file__).resolve().parent
MAX = 2**64 - 1


def unwrap(source):
    """Erase just the one-field record, retaining both levels of tagging."""
    records, body = source.split("\n\n", 1)
    for decl in records.splitlines():
        name, option = decl.removeprefix("record ").removesuffix(");").split("(item: ")
        body = body.replace(f"result<{name},", f"result<{option},")
        body = body.replace(f"{name}(none)", "none").replace(f"{name}(", "(")
    return body.replace(".item", "")


def lookups():
    indices = (0, 1, 2, 3, 2**63, MAX)
    pairs = list(product(indices, repeat=2))
    calls = "\n    ".join(f"check({i}, {j});" for i, j in pairs)
    template = Template((HERE / "lookup.oil.in").read_text())
    for kind, low, high, display, small, large in [
        ("u64", "0", str(MAX), "x", "0", str(MAX)),
        ("bool", "false", "true", 'if x { "true" } else { "false" }', "false", "true"),
        ("bytes", '""', '"ready"', "x", "", "ready"),
    ]:
        control = template.substitute(kind=kind, low=low, high=high, display=display, calls=calls)
        values = {1: "none", 2: f"[{small}]", 3: f"[{large}]"}
        lines = []
        for i, j in pairs:
            original = selected = values.get(i, f"miss {i}")
            trace = f"L{i}"
            if i == 1:
                selected = values.get(j, f"miss {j}")
                trace += f"AL{j}"
                if j in (2, 3):
                    trace += "V"
                if j in values:
                    trace += "B"
            elif i in (2, 3):
                trace += "VA"
            lines.append(f"{trace} {selected} {original}\n")
        yield kind, control, "".join(lines).encode()


def slots():
    # 8 two-word payloads fill the argument budget. The outer result tags
    # count only toward live slots, so 24 + 13 * 3 + 1 = 64 at the call.
    params = ", ".join(f"r{i}: result<Entry, u64>" for i in range(8))
    copies = "\n    ".join(f"let c{i} = c{i - 1};" for i in range(1, 13))
    return f"""record Entry(item: option<u64>);

fn show(r: result<Entry, u64>) -> unit needs {{ stdout }} {{
    match r {{
        ok(slot) {{ match slot.item {{ none {{ print("none") }} some(x) {{ print(x) }} }} }}
        err(e) {{ write("miss "); print(e) }}
    }}
}}

fn full({params}) -> unit needs {{ stdout }} {{
    let c0 = r7;
    {copies}
    let guard = 42;
    show(c12); show(r6); show(r5); show(r4);
    show(r3); show(r2); show(r1); show(r0);
    print(guard)
}}

fn main() -> unit needs {{ stdout }} {{
    full(ok(Entry(some(0))), ok(Entry(none)), err(0), ok(Entry(some(37))),
         err({MAX}), ok(Entry(none)), err(9223372036854775808), ok(Entry(some({MAX}))))
}}
""", f"{MAX}\nmiss 9223372036854775808\nnone\nmiss {MAX}\n37\nmiss 0\nnone\n0\n42\n".encode()


def programs():
    yield from lookups()
    yield "flow", (HERE / "flow.oil").read_text(), (HERE / "flow.out").read_bytes()
    yield "slots", *slots()


DROP = "discarded result (use it on every path or bind with let _discard_REASON)"


def rejections(family, direct):
    """Mark the exact offending byte. Only test after the direct programs pass."""
    pe, wasm = family == "pe", family == "wasm"

    def edit(test, old, new):
        source = direct[test]
        assert source.count(old) == 1, (test, old)
        return source.replace(old, new)

    # PE parses both sides before enforcing the restriction on the error type.
    for name, pair in [
        ("wrong-error", "@option<bool>,bool"),
        ("error-option", "u64,@option<bool>"),
        ("two-options", "option<u64>,@option<bool>" if pe else "@option<u64>,option<bool>"),
        ("narrow-error", "option<u64>,@u8" if pe else "@option<u64>,u8"),
        ("range-error", "option<u64>,@u64[0..=9]"),
        ("nested-result", "@result<option<u64>,u64>,u64"),
    ]:
        yield name, f"fn f(r:result<{pair}>)->unit{{}}\nfn main()->unit{{}}", "invalid result payload type"
    for name, inner in [
        ("slice", "slice"), ("narrow", "u8"), ("range", "u64[1..=3]"),
        ("array", "[u64;1]"), ("option", "option<bool>"), ("result", "result"),
    ]:
        bad = f"fn f(r:result<option<@{inner}>,u64>)->unit{{}}\nfn main()->unit{{}}"
        yield "inner-" + name, bad, "invalid option payload type"

    for test, value in [("u64", "some(false)"), ("bool", "some(0)"), ("bytes", '""')]:
        ctor = f"@ok({value})" if wasm else f"ok(@{value})"
        yield "payload-" + test, edit(test, "ok(none)", ctor), "result payload type mismatch"
    ctor = "@err(some(i))" if wasm else "err(@some(i))"
    yield "payload-err", edit("bytes", "else { err(i)", "else { " + ctor), "result payload type mismatch"
    yield "error-none", edit("bool", "else { err(i)", "else { err(@none)"), "cannot infer option payload"
    yield "untyped", edit("u64", "lookup(i);", "ok(@none);"), "cannot infer option payload"
    yield ("outer-arm", edit("bool", "match r {", "match r { @none {}"),
           "expected ok or err match arm" if pe else "expected ok or err")
    yield ("inner-arm", edit("bytes", 'some(x) { write(" [")', '@ok(x) { write(" [")'),
           "expected some or none")
    yield ("try-option", edit("u64", "let slot = try first;", "let slot = try first; let x = @try slot;"),
           "try expects result")
    yield ("try-error", edit("flow", "-> result needs { stdout } {\n    let s = try",
                              "-> result<u64, bool> needs { stdout } {\n    let s = @try"),
           "try error type mismatch")

    def report(expr):
        return edit("flow", "report(empty)", f"report({expr})")

    call = "report(@flag(empty))" if wasm else "report(flag(empty)@)" if pe else "@report(flag(empty))"
    yield "call", edit("flow", "report(empty)", call), "result argument mismatch"
    yield ("binding", edit("bytes", "result<option<bytes>, u64> = choose(original, j)",
                           "result<option<bool>, u64> = choose(original, j)@"), "binding type mismatch")
    yield "branch", report("if true { empty } else { flag(empty) }@"), "branches have different types"
    arms = "match empty { ok(x) { empty } err(e) { flag(empty) }" + ("}@" if wasm else "@}")
    yield "match", report(arms), "match branches have different types"
    yield "fold", report("fold i in range(2) with a = empty { flag(a) }@"), "fold type changed"
    yield ("arguments", edit("slots", "r7: result<option<u64>, u64>) -> unit needs { stdout } {",
                             "r7: result<option<u64>, u64>, extra: bool) -> unit needs { stdout } @{"),
           "too many argument slots")
    yield ("locals", edit("slots", "let guard = 42;", "let guard = 42; let @extra = 0;"),
           "too many local slots (limit 64)")
    call = "lookup(@i)" if pe else "@lookup(i)"
    yield ("effect", edit("bool", "needs { stdout } {\n    let original = lookup(i)",
                          "{\n    let original = " + call), "missing effect for helper call" if pe else "missing effect")
    discard, message = {
        "native": ("@lookup(j);", DROP),
        "pe": ("lookup(j)@;", "unused value"),
        "wasm": ("lookup(j);@", "unused expression"),
    }[family]
    yield "discard", edit("u64", "show(selected);", discard + "show(selected);"), message
    if family == "native":
        yield "unread", edit("bool", "let original =", "let @copy = lookup(i); let original ="), DROP

    # A result carrying the same two words in a record remains a distinct type.
    name, end = ("f", "@") if wasm else ("@f", "")
    yield ("return", "record Box(item:option<bool>);\n"
           f"fn {name}(r:result<Box,u64>)->result<option<bool>,u64>{{r}}\n{end}fn main()->unit{{}}",
           "function return type mismatch" if pe else "return type mismatch")
    if family == "native":
        yield ("export-in", "export fn f(r:result<option<bool>,u64>@)->unit{}fn main()->unit{}",
               "export requires scalar parameters")
        yield ("export-out", "export fn f()->result<option<u64>,u64>@{ok(none)}fn main()->unit{}",
               "export requires scalar return")
    if wasm:
        message = "cannot export typed result: host ABI requires result<u64, u64>"
        yield "export-in", "export fn f(r:@result<option<bool>,u64>)->unit{}fn main()->unit{}", message
        yield "export-out", "export fn f()->@result<option<u64>,u64>{ok(none)}fn main()->unit{}", message
