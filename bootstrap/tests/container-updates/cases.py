"""Generate Oil updates and predict the complete trace from Python values."""
from itertools import product
from pathlib import Path
from string import Template

HERE = Path(__file__).resolve().parent
INPUT = bytes(n | ((n & 3) << 6) for n in range(64))
MAX = 2**64 - 1
VALUES = {
    "u64": ((0, MAX, 2**63), (MAX - 1, 7, 1)),
    "bool": ((False, True, False), (True, False, True)),
    "bytes": (("", "old", "π"), ("new", "", "last")),
}
SCALARS = [*VALUES, "slice"]
FIELDS = ("a", "key", "b", "value", "c")
INDICES = (0, 1, 2, 3, MAX)


def literal(value):
    if isinstance(value, str):
        return f'"{value}"'
    return str(value).lower()


def display(kind, expr):
    if kind == "bool":
        return f'if {expr} {{ "T" }} else {{ "F" }}'
    if kind == "slice":
        return f"slice_len({expr})"
    return expr


def metadata(kind, offset):
    if kind == "slice":
        return f"packed_slice(0, {offset + 7})", offset + 7
    value = VALUES[kind][offset // 2][offset % 2]
    return literal(value), value


def constructor(kind, types, donor):
    values = VALUES[kind][donor]
    args = [f"if (bits & {1 << (3 * donor + i)}) != 0 {{ some({literal(x)}) }} else {{ none }}"
            for i, x in enumerate(values)]
    args.insert(1, metadata(types[0], 2 * donor)[0])
    args.insert(3, metadata(types[1], 2 * donor + 1)[0])
    return "Slots(" + ", ".join(args) + ")"


def render(types, row):
    key, value = [display(t, f"{row}.{field}") for t, field in zip(types, ("key", "value"))]
    return f'cells(page({row})); write("/"); write({key}); write("/"); write({value}); write("|");'


def exercise(kind, mask, types):
    # Deliberately different from both declaration order and register order.
    overrides = []
    for i in (2, 3, 0, 4, 1):
        if mask & (1 << i):
            name = FIELDS[i]
            trace = "mark" if i % 2 else "note"
            overrides.append(f'{name}: {trace}("{name}", patch.{name})')
    args = ", ".join([*overrides, "..base(old, patch)"])
    moves = "\n    ".join(f"outcome(move(changed, {i}));" for i in INDICES)
    return f"""
fn update{mask}<V, K>(old: Slots<K, V>, patch: Slots<K, V>) -> Slots<K, V> needs {{ stdout }} {{
    Slots({args})
}}

fn run{mask}(bits: u64) -> unit needs {{ stdout }} {{
    let old = {constructor(kind, types, 0)};
    let patch = {constructor(kind, types, 1)};
    let changed: Slots<{types[0]}, {types[1]}> = update{mask}(old, patch);
    {moves}
    {render(types, "changed")}
    {render(types, "old")}
    {render(types, "patch")}
    print("")
}}
"""


def text(value):
    if isinstance(value, bool):
        return "T" if value else "F"
    return str(value)


def cells(items):
    return "".join("-" if x is None else f"[{text(x)}]" for x in items)


def expected(kind, bits, mask, types):
    rows = []
    for donor, items in enumerate(VALUES[kind]):
        slots = [x if bits & (1 << i) else None for i, x in enumerate(items)]
        key, value = [metadata(t, 2 * donor + i)[1] for i, t in enumerate(types)]
        rows.append(dict(a=slots[0], b=slots[1], c=slots[2], key=key, value=value))
        bits >>= 3
    changes = {field: rows[1][field] for i, field in enumerate(FIELDS) if mask & (1 << i)}
    merged = {**rows[0], **changes}
    trace = "".join(name for name in ("b", "value", "a", "c", "key") if name in changes) + "*"
    source = [merged[k] for k in "abc"]
    for i in INDICES:
        if i >= len(source):
            trace += "X" + cells(source)
        elif source[i] is None:
            trace += "E" + cells(source)
        else:
            moved = source.copy()
            moved[(i + 1) % len(source)], moved[i] = source[i], None
            trace += "+O" + cells(moved)
    for row in (merged, *rows):
        trace += cells(row[k] for k in "abc") + f"/{text(row['key'])}/{text(row['value'])}|"
    return trace + "\n"


def matrix(kind):
    library = Template((HERE / "slots.oil.in").read_text()).substitute(kind=kind, display=display(kind, "x"))
    pairs = list(product(SCALARS, repeat=2))
    # Every scalar pair sees a mask and its complement.
    cases = list(enumerate(pairs + pairs[::-1]))
    assert len(cases) == 1 << len(FIELDS)
    runs = "".join(exercise(kind, mask, types) for mask, types in cases)
    calls = "".join(f"    run{mask}(bits);\n" for mask, _ in cases)
    runs += "fn exercise(bits: u64) -> unit needs { stdout } {\n" + calls + "}\n"
    output = "".join(expected(kind, bits, mask, types) for bits in INPUT for mask, types in cases)
    return {"slots.oil": library.encode(), "runs.oil": runs.encode(),
            "main.oil": (HERE / "main.oil").read_bytes()}, output.encode()
