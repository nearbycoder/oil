"""Standalone Oil witnesses. The single @ marks the destination operation."""
from dataclasses import dataclass
from textwrap import indent

INITIAL = bytes(range(65, 113))
CELL = (66).to_bytes(8, "little")
SLOT = "record Slot<T>(v: T);"
PAIR = "record Pair<T>(left: T, right: T);"
NEAR = "packed_slice(14, 4)"
FAR = "packed_slice(30, 4)"
BASE = f"let base = Pair(left: {NEAR}, right: {FAR});"
OVERLAP = "write overlaps borrowed slice"
ORIGIN = "cannot write to slice while borrowed"

PRELUDE = """fn value(r: result) -> u64 needs { native } {
    match r {
        ok(n) { n }
        err(e) { let ignored = fault("unexpected failure", e); 0 }
    }
}

fn sample(borrow s: slice) -> unit needs { native, stdout } {
    for i in range(slice_len(s)) { let sent = emit_byte(value(slice_get(s, i))); }
}
"""


@dataclass(frozen=True)
class Route:
    name: str
    declaration: str
    setup: str
    selected: str
    start: int = 14


@dataclass(frozen=True)
class Case:
    name: str
    marked: str
    loan: range
    dest: int
    data: bytes
    required: str = ""
    shared: bool = False

    def trace(self):
        # Derive both samples from absolute addresses, independently of
        # the Oil projection, evaluation order and choice of writer.
        frame = bytearray(INITIAL)
        for i, byte in enumerate(self.data, self.dest):
            assert 0 <= i < len(frame) and frame[i] != byte
            frame[i] = byte
        before = bytes(INITIAL[i] for i in self.loan)
        after = bytes(frame[i] for i in self.loan)
        assert (before != after) == any(i in self.loan for i in range(self.dest, self.dest + len(self.data)))
        return before + after + bytes(frame)


def probe(route, suffix, action, expected, dest, data, *, reader=None, required="", shared=False):
    selected, start, size = reader or (route.selected, route.start, 4)
    body = f"""{route.setup}
borrow view = {selected};
if !slice_valid(view) || slice_len(view) != {size} {{ process_exit(3) }};
sample(view);
let changed = {action};
if changed != {expected} {{ process_exit(4) }};
sample(view);
if value(packed_write(0, 48)) != 48 {{ process_exit(5) }};"""
    marked = f"""{route.declaration}
{PRELUDE}
fn main() -> unit needs {{ native, stdout }} {{
    for i in range(48) {{ let init = packed_set(i, wrap_add(i, 65)); }};
{indent(body, '    ')}
}}
"""
    return Case(f"{route.name}.{suffix}", marked, range(start, start + size), dest, data, required, shared)


def routes():
    yield Route("slot", SLOT, f"let r = Slot({NEAR});", "r.v")
    yield Route("temporary", SLOT, "", f"Slot(v: {NEAR}).v")
    yield Route("copy-record", SLOT, f"let r = Slot({NEAR});\nlet copy = r;", "copy.v")
    yield Route("copy-field", SLOT, f"let r = Slot({NEAR});\nlet copy = r.v;", "copy")
    yield Route("copies", SLOT, f"""let s = {NEAR};
let r: Slot<slice> = Slot(v: s);
let copy = r;
let v: slice = copy.v;
let alias = v;""", "alias")
    yield Route("narrow-before", SLOT, "let r = Slot(subslice(packed_slice(12, 8), 2, 4));", "r.v")
    yield Route("narrow-after", SLOT, "let r = Slot(packed_slice(12, 8));", "subslice(r.v, 2, 4)")
    yield Route("expired", SLOT, f"""if true {{
    let old = Slot({NEAR});
    borrow retired = old.v;
    if slice_len(retired) != 4 {{ process_exit(6) }};
}};
let fresh = Slot({FAR});""", "fresh.v", 30)

    # The type argument alone cannot distinguish repeated slice fields.
    for field, start in (("left", 14), ("right", 30)):
        yield Route(f"pair-{field}", PAIR, BASE, f"base.{field}", start)
        yield Route(f"reversed-{field}", PAIR, f"let r = Pair(right: {FAR}, left: {NEAR});",
                    f"r.{field}", start)
    mixed = "record Mixed<A,B,C,D>(tag: option<A>, x: B, flag: option<bool>, y: C, id: D, n: u64);"
    setup = f"""let r: Mixed<u64, slice, slice, bytes> =
    Mixed(y: {FAR}, tag: some(7), id: "row", x: {NEAR}, n: 2, flag: none);"""
    yield Route("mixed-x", mixed, setup, "r.x")
    yield Route("mixed-y", mixed, setup, "r.y", 30)

    # Distinguish the updated field, the retained field and the old value.
    for name, update, selected, start in (
        ("copy", "Pair(..base)", "r.left", 14),
        ("preserve", "Pair(right: packed_slice(22, 4), ..base)", "r.left", 14),
        ("replace", f"Pair(left: {FAR}, ..base)", "r.left", 30),
        ("old", f"Pair(left: {FAR}, ..base)", "base.left", 14),
        ("swap", "Pair(right: base.left, left: base.right, ..base)", "r.right", 14),
        ("chain", f"Pair(right: {NEAR}, ..Pair(left: {FAR}, ..base))", "r.left", 30),
    ):
        yield Route(f"update-{name}", PAIR, BASE + f"\nlet r = {update};", selected, start)

    for flag, start in (("true", 14), ("false", 30)):
        yield Route(f"if-field-{flag}", PAIR, BASE,
                    f"if {flag} {{ base.left }} else {{ base.right }}", start)
        yield Route(f"if-record-{flag}", PAIR, BASE + f"""
let r = if {flag} {{ base }} else {{ Pair(left: base.right, ..base) }};""", "r.left", start)
    # The selected span agrees even though the sibling differs across arms.
    yield Route("if-agree", PAIR, BASE + """
let r = if packed_get(0) == 65 { base } else { Pair(right: packed_slice(22, 4), ..base) };""", "r.left")
    for tag, start in (("some(1)", 14), ("none", 30)):
        yield Route(f"match-{start}", PAIR, BASE + f"""
let choice: option<u64> = {tag};
let r = match choice {{ some(i) {{ base }} none {{ Pair(left: base.right, ..base) }} }};""",
                    "r.left", start)

    # Generic records cannot themselves be result or enum payloads.
    # Project first, then rebox the selected payload in a fresh record.
    packet = SLOT + "\nenum Packet { First(slice), Last(slice) }"
    for tag, variant in (("ok", "First"), ("err", "Last")):
        yield Route(f"result-{tag}", SLOT, f"""let r = Slot({NEAR});
let p: result<slice, slice> = {tag}(r.v);
let s = match p {{ ok(x) {{ x }} err(y) {{ y }} }};""", "s")
        yield Route(f"enum-{variant}", packet, f"""let r = Slot({NEAR});
let item = Packet.{variant}(r.v);
let s = match item {{ Packet.First(x) {{ x }} Packet.Last(y) {{ y }} }};""", "s")
        yield Route(f"nested-{tag}", packet, f"""let r = Slot({NEAR});
let p: result<Packet, Packet> = {tag}(Packet.{variant}(r.v));
let item = match p {{ ok(x) {{ x }} err(y) {{ y }} }};
let s = match item {{ Packet.First(x) {{ x }} Packet.Last(y) {{ y }} }};
let copy = Slot(v: s);""", "copy.v")


def projections():
    for route in routes():
        # Intersect only the last two bytes of one of the candidate views.
        for i in (2, 4):
            yield probe(route, f"cell-{i}", f"@put_cell({i}, 66)", 66, 8 * i, CELL)
        # Reverse the roles. The selected field now supplies the writer.
        for at in (16, 32):
            yield probe(route, f"writer-{at}", f"value(@slice_put({route.selected}, 2, 33))",
                        33, route.start + 2, b"!", reader=(f"packed_slice({at}, 1)", at, 1))
        if route.name in ("narrow-before", "narrow-after"):
            # Inside the parent but immediately outside the selected view.
            for at in (13, 18):
                yield probe(route, f"parent-{at}", f"@packed_set({at}, 33)", 33, at, b"!")

    # Place a different slice in every word of a full record. Rotate the
    # control write to the next field, including the last-to-first wrap.
    fields = "abcdefgh"
    decl = "record Wide<T>(" + ", ".join(f"{f}: T" for f in fields) + ");"
    args = [f"{f}: packed_slice({i * 6}, 4)" for i, f in enumerate(fields)]
    setup = "let r = Wide(" + ", ".join(reversed(args)) + ");"
    for i, field in enumerate(fields):
        route = Route(f"wide-{field}", decl, setup, f"r.{field}", i * 6)
        for at in (i * 6, ((i + 1) % 8) * 6):
            yield probe(route, f"byte-{at}", f"@packed_set({at}, 33)", 33, at, b"!")


def boundaries():
    route = Route("edge", PAIR, BASE, "base.left")
    for p in (13, 14, 17, 18):
        yield probe(route, f"byte-{p}", f"@packed_set({p}, 33)", 33, p, b"!")
    word = b"12345678"
    number = int.from_bytes(word, "little")
    for p in (6, 7, 17, 18):
        yield probe(route, f"word-{p}", f"@packed_put_word({p}, {number})", number, p, word)
    for p, src in ((10, 32), (11, 32), (17, 32), (18, 14)):
        yield probe(route, f"copy-{p}", f"@packed_copy({p}, {src}, 4)", 4, p, INITIAL[src:src + 4])
    both = Route("both", SLOT, f"let r = Slot({NEAR});\nlet w = Slot(packed_slice(13, 6));", "r.v")
    for i in (0, 1, 4, 5):
        yield probe(both, f"index-{i}", f"value(@slice_put(w.v, {i}, 33))", 33, 13 + i, b"!")
    yield probe(route, "empty", "@put_cell(2, 66)", 66, 16, CELL,
                reader=("subslice(base.left, 2, 0)", 16, 0))


def cases():
    yield from projections()
    yield from boundaries()
    # Known protections distinguish a loss of existing enforcement from
    # a new route for which exact span propagation is still missing.
    direct = Route("direct", "", "", NEAR)
    yield probe(direct, "cell-2", "@put_cell(2, 66)", 66, 16, CELL, required=OVERLAP)
    yield probe(direct, "cell-4", "@put_cell(4, 66)", 66, 32, CELL)
    shared = Route("origin", SLOT, f"let s = {NEAR};\nlet r = Slot(s);", "r.v")
    yield probe(shared, "same", "value(@slice_put(s, 2, 33))", 33, 16, b"!", required=ORIGIN)

    # The current descriptor check merges sibling and update-base origins.
    # These two disjoint writes may become admissible with finer tracking.
    sibling = Route("origin", PAIR, BASE, "base.left")
    yield probe(sibling, "sibling", "value(@slice_put(base.right, 2, 33))", 33, 32, b"!", shared=True)
    replaced = Route("origin", PAIR, BASE + f"\nlet r = Pair(left: {FAR}, ..base);", "r.left", 30)
    yield probe(replaced, "old", "value(@slice_put(base.left, 2, 33))", 33, 16, b"!", shared=True)
