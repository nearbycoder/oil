"""Generate every ordered layout with at least one two-word field."""
from collections import namedtuple
from itertools import product

Field = namedtuple("Field", "name kind printer old new before after")


def fields(case, widths, options):
    # Every update flips the tag of each option it touches. Other fields
    # show whether an adjacent slot was disturbed.
    for i, width in enumerate(widths):
        name = f"f{i}"
        n = 100 * case + 10 * i + 1
        if width == 1 or not options:
            for word in range(width):
                old, new = str(n + word), str(n + word + 2)
                yield Field(name + str(word), "u64", "print", old, new, old, new)
        else:
            kind, literal, text = [
                ("u64", str(2**64 - n), str(2**64 - n)),
                ("bool", "true" if n % 7 else "false", "yes" if n % 7 else "no"),
                ("bytes", f'"s{n}"', f"s{n}"),
            ][(i + case) % 3]
            present, absent = (f"some({literal})", text), ("none", "-")
            old, new = (present, absent) if (case + i) % 2 else (absent, present)
            yield Field(name, f"option<{kind}>", f"show_{kind}", old[0], new[0], old[1], new[1])


def matrix(options):
    records, functions, calls, output = [], [], [], []
    functions.append("""
fn show_u64(x: option<u64>) -> unit needs { stdout } {
    match x { some(n) { print(n) } none { print("-") } }
}
fn show_bool(x: option<bool>) -> unit needs { stdout } {
    match x { some(b) { print(if b { "yes" } else { "no" }) } none { print("-") } }
}
fn show_bytes(x: option<bytes>) -> unit needs { stdout } {
    match x { some(s) { print(s) } none { print("-") } }
}
""")
    shapes = [widths for count in range(1, 8) for widths in product((1, 2), repeat=count)
              if 2 in widths and sum(widths) <= 8]
    assert len(shapes) == 79
    for case, widths in enumerate(shapes):
        name = f"Layout{case}"
        rows = list(fields(case, widths, options))
        params = ", ".join(f"{r.name}: {r.kind}" for r in rows)
        records.append(f"record {name}({params});")
        before = ", ".join(r.old for r in rows)
        # All labels in reverse order, followed by a partial update that
        # overrides alternating fields while retaining the other words.
        labels = [f"{r.name}: {r.new}" for r in rows]
        after = ", ".join(reversed(labels))
        patch = ", ".join(reversed(labels[::2]))
        body = "\n".join(f"{r.printer}({arg}.{r.name});" for arg in ("a", "b") for r in rows)
        functions.append(f"""
fn show{case}(a: {name}, b: {name}) -> unit needs {{ stdout }} {{ {body} }}
fn patch{case}(a: {name}) -> {name} {{ {name}({patch}, ..a) }}
fn run{case}() -> unit needs {{ stdout }} {{
    let old = {name}({before});
    show{case}(old, {name}({after}));
    show{case}(patch{case}(old), old)
}}""")
        calls.append(f"run{case}();")
        output.extend(r.before for r in rows)
        output.extend(r.after for r in rows)
        output.extend(r.after if i % 2 == 0 else r.before for i, r in enumerate(rows))
        output.extend(r.before for r in rows)
    functions.append("fn main() -> unit needs { stdout } {\n" + "\n".join(calls) + "\n}")
    return "\n".join(records + functions), ("\n".join(output) + "\n").encode()
