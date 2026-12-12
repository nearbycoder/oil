"""Direct optional successes, concrete record controls and exact output."""
from itertools import product
from pathlib import Path
from string import Template

HERE = Path(__file__).resolve().parent
MAX = 2**64 - 1
PAYLOADS = [
    ("u64", "0", str(MAX), "x", "0", str(MAX)),
    ("bool", "false", "true", 'if x { "true" } else { "false" }', "false", "true"),
    ("bytes", '""', '"ready"', "x", "", "ready"),
]


def unwrap(source):
    """Erase just the one-field record, retaining both levels of tagging."""
    records, body = source.split("\n\n", 1)
    for decl in records.splitlines():
        name, option = decl.removeprefix("record ").removesuffix(");").split("(item: ")
        body = body.replace(f"result<{name},", f"result<{option},")
        body = body.replace(f"{name}(none)", "none").replace(f"{name}(", "(")
    return body.replace(".item", "")


def lookups():
    # Truncating these misses could turn them into absence or a present value.
    indices = (0, 1, 2, 3, 2**32 + 1, 2**63 - 1, 2**63, 2**63 + 2, 2**63 + 3, MAX)
    pairs = list(product(indices, repeat=2))
    calls = "\n    ".join(f"check({i}, {j});" for i, j in pairs)
    template = Template((HERE / "lookup.oil.in").read_text())
    for kind, low, high, display, small, large in PAYLOADS:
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


def slots(kind, low, high, display, small, large):
    # 8 two-word payloads fill the argument budget. The outer result tags
    # count only toward live slots, so 24 + 13 * 3 + 1 = 64 at the call.
    params = ", ".join(f"r{i}: result<Entry, u64>" for i in range(8))
    copies = "\n    ".join(f"let c{i} = c{i - 1};" for i in range(1, 13))
    # Rotate every state through every parameter, including the one copied
    # to the end of the frame. Predict the output without executing Oil.
    row = [
        (f"ok(Entry(some({low})))", f"[{small}]"),
        ("ok(Entry(none))", "none"),
        ("err(0)", "miss 0"),
        ("ok(Entry(some(37)))", "[37]") if kind == "u64" else ("err(1)", "miss 1"),
        (f"err({MAX})", f"miss {MAX}"),
        (f"err({2**63 + 2})", f"miss {2**63 + 2}"),
        (f"err({2**63})", f"miss {2**63}"),
        (f"ok(Entry(some({high})))", f"[{large}]"),
    ]
    calls, lines = [], []
    for i in range(len(row)):
        args = row[i:] + row[:i]
        calls.append("full(" + ", ".join(expr for expr, _ in args) + ");")
        lines.extend(expected for _, expected in reversed(args))
        lines.append("42")
    main = "\n    ".join(calls)
    return f"""record Entry(item: option<{kind}>);

fn show(r: result<Entry, u64>) -> unit needs {{ stdout }} {{
    match r {{
        ok(slot) {{ match slot.item {{
            none {{ print("none") }}
            some(x) {{ write("["); write({display}); print("]") }}
        }} }}
        err(e) {{ write("miss "); print(e) }}
    }}
}}

fn full({params}) -> unit needs {{ stdout }} {{
    let guard = 42;
    let c0 = r7;
    {copies}
    show(c12); show(r6); show(r5); show(r4);
    show(r3); show(r2); show(r1); show(r0);
    print(guard)
}}

fn main() -> unit needs {{ stdout }} {{
    {main}
}}
""", ("\n".join(lines) + "\n").encode()


def programs():
    yield from lookups()
    for name in ("flow", "branches"):
        yield name, (HERE / f"{name}.oil").read_text(), (HERE / f"{name}.out").read_bytes()
    for payload in PAYLOADS:
        yield "slots-" + payload[0], *slots(*payload)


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

    # Both sides of the if and both option arms ran in the unmodified program.
    guard = {"native": "expected bool", "wasm": "expected bool condition", "pe": "if requires bool"}
    yield "guard", edit("branches", "if use_right {", "if choice @{"), guard[family]
    branch = edit("branches", "ok(a)", "side(left)")
    yield "if-join", branch.replace("}\n    };", "@}\n    };"), "branches have different types"
    arms = edit("branches", 'write("-"); ok(none)', 'write("-"); side(key)')
    yield "match-join", arms.replace("};", "}@;" if wasm else "@};"), "match branches have different types"
    # The preceding ✓ occupies three bytes on the diagnostic line.
    left = "@ok(choice)" if wasm else "ok(@choice)"
    right = "@err(b)" if wasm else "err(@b)"
    yield "left-ok", edit("branches", "ok(a)", left), "result payload type mismatch"
    yield "right-err", edit("branches", "ok(b)", right), "result payload type mismatch"

    for kind, *_ in PAYLOADS:
        name = "slots-" + kind
        last = f"r7: result<option<{kind}>, u64>"
        yield ("arguments-" + kind, edit(name, last + ") -> unit needs { stdout } {",
                                         last + ", extra: bool) -> unit needs { stdout } @{"),
               "too many argument slots")
        yield ("locals-" + kind, edit(name, "let c12 = c11;", "let c12 = c11; let @extra = 0;"),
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
