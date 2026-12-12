"""Shared generic programs, their concrete equivalents and single-edit failures."""
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent


def matrix(generic):
    # Each pair takes all 16 argument words. The type parameters occur in
    # reverse order and A is inferred only after its first, absent field.
    def fields(a, b):
        return f"left: option<{a}>, id: u64, right: option<{b}>, active: bool, prior: option<{a}>"

    records = [f"record Row<B, A>({fields('A', 'B')});"] if generic else []
    helpers = ["""
fn show_u64(x: option<u64>) -> unit needs { stdout } {
    match x { some(n) { print(n) } none { print("-") } }
}
fn show_bool(x: option<bool>) -> unit needs { stdout } {
    match x { some(b) { print(if b { "T" } else { "F" }) } none { print("-") } }
}
fn show_bytes(x: option<bytes>) -> unit needs { stdout } {
    match x { some(s) { write("["); write(s); print("]") } none { print("-") } }
}"""]
    low = {"u64": ("0", "0"), "bool": ("false", "F"), "bytes": ('""', "[]")}
    high = {"u64": ("18446744073709551615", "18446744073709551615"),
            "bool": ("true", "T"), "bytes": ('"high"', "[high]")}
    calls, output = [], []
    for i, (a, b) in enumerate(product(low, repeat=2)):
        if generic:
            ctor, ty = "Row", f"Row<{b}, {a}>"
        else:
            ctor = ty = f"Row{i}"
            records.append(f"record {ctor}({fields(a, b)});")
        left, x = low[a]
        right, y = high[b]
        helpers.append(f"""
fn merge{i}(old: {ty}, fresh: {ty}) -> {ty} {{
    {ctor}(right: old.right, left: old.prior, ..fresh)
}}
fn show{i}(r: {ty}) -> unit needs {{ stdout }} {{
    show_{a}(r.left);
    print(r.id);
    show_{b}(r.right);
    print(if r.active {{ "T" }} else {{ "F" }});
    show_{a}(r.prior)
}}""")
        calls.append(f"""
    if true {{
        let old = {ctor}(none, {i}, some({right}), true, some({left}));
        let fresh: {ty} = {ctor}(prior: none, active: false, right: none, id: {100+i}, left: none);
        show{i}(merge{i}(old, fresh));
        show{i}(old);
        show{i}(fresh)
    }};""")
        output += [x, str(100 + i), y, "F", "-"]  # merged
        output += ["-", str(i), y, "T", x]         # old
        output += ["-", str(100 + i), "-", "F", "-"]  # fresh
    source = "\n".join(records + helpers + ["fn main() -> unit needs { stdout } {"] + calls + ["}\n"])
    return source, ("\n".join(output) + "\n").encode()


def programs():
    for name, kind, expected in [
        ("scalar", "u64", b"18446744073709551615\n0\n18446744073709551615\n1\n"),
        ("box", "bytes", b"-\n-\n-\n-\n[]\n[ready]\n[branch]\n"),
        ("mixed", "bool", b"TFB TF\nFF\nT-\nF-\n"),
    ]:
        source = (HERE / f"{name}.oil").read_text()
        # These three examples each have a single substitution.
        control = source.replace(f"<{kind}>", "").replace("option<T>", f"option<{kind}>")
        control = control.replace("<T>", "").replace(": T", f": {kind}")
        yield name, source, control, expected
    source, expected = matrix(True)
    control, _ = matrix(False)
    yield "matrix", source, control, expected


# Mutate only programs whose unmodified generic form already passed on
# this target. @ marks the expected diagnostic, ~ a Wasm argument location.
ERRORS = {
    "scalar": [
        ("repeated", "Pair(0, ", "Pair(false, @", "type argument mismatch"),
        ("nominal", "swap(original)", "@swap(~twin)", "record argument mismatch"),
        ("argument", "swap(original)", "@swap(~Pair(false, true))", "record argument mismatch"),
        ("base", "..p)", "..@Pair(true, false))", "record update base type mismatch"),
    ],
    "box": [
        ("unbound", 'Box(some(""))', "@Box(none)", "cannot infer option payload"),
        ("slice", "absent: Box<bytes>", "absent: Box<@slice>", "invalid option payload type"),
        ("nested", "absent: Box<bytes>", "absent: Box<@option<bool>>", "invalid type argument"),
        ("payload", 'some("ready"), ..cleared', "some(true), ..@cleared", "record update base type mismatch"),
        ("binding", "absent: Box<bytes> = Box(none)", "absent: Box<bool> = copy@", "binding type mismatch"),
    ],
    "mixed": [
        ("shared", "Cell(none, false)", "Cell(some(0), @false)", "type argument mismatch"),
        ("reverse", "key: true, value: none", "key: true, value: @some(0)", "type argument mismatch"),
    ],
    "matrix": [
        ("order", "merge1(old, fresh)", "@merge1(old, ~Row(some(true), 0, some(0), true, none))",
         "record argument mismatch"),
        ("partial", "let fresh: Row<bool, u64> = Row(prior: none", "let fresh = @Row(prior: some(0)",
         "cannot infer option payload"),
    ],
}


def rejections(name, source, wasm):
    for case, old, new, message in ERRORS[name]:
        assert source.count(old) == 1, case
        marked = source.replace(old, new)
        marker = "~" if wasm and "~" in new else "@"
        before, after = marked.replace("@" if marker == "~" else "~", "").split(marker)
        prefix = before.encode()
        yield case, before + after, (prefix.count(b"\n") + 1, len(prefix) - prefix.rfind(b"\n"), message)
