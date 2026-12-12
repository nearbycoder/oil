"""Independent, bounded Oil programs. Each @ marks a possible conflict site."""
from dataclasses import dataclass
from textwrap import indent

INITIAL = bytes(range(65, 113))
LOAN = slice(14, 18)  # OPQR, spanning cells 1 and 2
WORD = b"12345678"
NUMBER = int.from_bytes(WORD, "little")

PRELUDE = """fn value(r: result) -> u64 needs { native } {
    match r {
        ok(n) { n }
        err(e) { let ignored = fault("unexpected error", e); 0 }
    }
}

fn sample(borrow v: slice) -> unit needs { native, stdout } {
    for i in range(4) { let sent = emit_byte(value(slice_get(v, i))); }
}
"""


@dataclass(frozen=True)
class Case:
    name: str
    start: int
    written: bytes
    body: str
    helpers: str = ""
    stdin: bytes = b""
    timing: str = "during"
    reject: str = ""  # Required strict diagnostic for a tracked alias only.

    def program(self):
        helpers = self.helpers + "\n\n" if self.helpers else ""
        return helpers + PRELUDE + f"""
fn main() -> unit needs {{ native, stdout{', stdin' if self.stdin else ''} }} {{
    for i in range(48) {{ let init = packed_set(i, wrap_add(i, 65)); }};
    let buf = packed_slice(14, 4);
{indent(self.body, '    ')}
    let sent = value(packed_write({self.start}, {len(self.written)}));
}}
"""

    def trace(self):
        # Patch a copy using absolute byte offsets, independent of Oil views.
        end = self.start + len(self.written)
        assert 0 <= self.start < end <= len(INITIAL)
        assert self.written != INITIAL[self.start:end]
        assert self.timing in ("before", "during", "after")
        patched = INITIAL[:self.start] + self.written + INITIAL[end:]
        before = patched if self.timing == "before" else INITIAL
        after = INITIAL if self.timing == "after" else patched
        return before[LOAN] + after[LOAN] + self.written


def loan(action, source="buf"):
    return f"borrow view = {source};\nsample(view);\n{action}\nsample(view);"


def raw():
    # Include both adjacent boundaries and a one-byte overlap on each side.
    for p in (13, 14, 15, 16, 17, 18):
        yield Case(f"raw.set-{p}", p, b"!", loan(f"let n = @packed_set({p}, 33);"))
    for p in (6, 7, 10, 14, 17, 18):
        yield Case(f"raw.word-{p}", p, WORD, loan(f"let n = @packed_put_word({p}, {NUMBER});"))
    for i in range(4):
        yield Case(f"raw.cell-{i}", 8 * i, WORD, loan(f"let n = @put_cell({i}, {NUMBER});"))

    # The source may itself overlap the loan or the destination.
    for dest, src in ((10, 32), (11, 32), (14, 32), (17, 32), (18, 14), (15, 14), (13, 14)):
        yield Case(f"raw.copy-{dest}-from-{src}", dest, INITIAL[src:src + 4],
                   loan(f"let n = @packed_copy({dest}, {src}, 4);"))
    for p in (13, 18):
        # Remove the first of seven unique bytes. Never inspect the spare tail.
        setup = ("for i in range(256) { let z = packed_set(wrap_add(64, i), 0); };\n"
                 f"let mark = packed_set({64 + INITIAL[p]}, 1);\n")
        yield Case(f"raw.remove-{p}", p, INITIAL[p + 1:p + 7],
                   setup + loan(f"let n = @packed_remove({p}, 7, 64);"))


def transfers():
    for p in (13, 17, 18):
        yield Case(f"transfer.read-{p}", p, b"\0\xff",
                   loan(f"let n = value(@packed_read({p}, 2));"), stdin=b"\0\xff")
    # These destinations are cell indices. One character replaces eight bytes.
    data = b"!" + bytes(7)
    for i in (1, 2, 3):
        yield Case(f"transfer.cells-{i}", 8 * i, data,
                   loan(f"let n = value(@read_cells({i}, 1));"), stdin=b"!")
        yield Case(f"transfer.text-{i}", 8 * i, data,
                   loan(f'let n = value(@bytes_to_cells("!", {i}, 1));'))
        capture = (f"let begin = value(@capture_begin({i}, 1));\n"
                   'write("!");\nlet n = value(@capture_end());')
        yield Case(f"transfer.capture-{i}", 8 * i, data, loan(capture))


POKE = "fn poke(p: u64) -> u64 needs { native } { @packed_set(p, 33) }"


def indirect(p):
    yield Case(f"indirect.hidden-{p}", p, b"!", loan("let n = @hidden();"),
               f"fn hidden() -> u64 needs {{ native }} {{ @packed_set({p}, 33) }}")
    yield Case(f"indirect.forward-{p}", p, b"!", loan(f"let n = @relay({p - 1});"),
               POKE + "\nfn relay(i: u64) -> u64 needs { native } { @poke(wrap_add(i, 1)) }")
    yield Case(f"indirect.word-{p}", p, WORD, loan(f"let n = @store({p});"),
               f"fn store(i: u64) -> u64 needs {{ native }} {{ @packed_put_word(i, {NUMBER}) }}")
    yield Case(f"indirect.deferred-{p}", p, b"!",
               f"let plan = defer(store, {p});\n" + loan("let n = value(@run(plan, 33));"),
               "fn store(p: u64, n: u64) -> result needs { native } { ok(@packed_set(p, n)) }")
    yield Case(f"indirect.fold-{p}", p, b"!",
               loan(f"let n = fold i in range(2) with x = 0 {{ if i == 1 {{ @poke({p}) }} else {{ x }} }};"),
               POKE)
    yield Case(f"indirect.array-{p}", p, b"!",
               loan(f"let n = value(@array_get([7, @poke({p})], 0));"), POKE)


def payloads(p):
    # An unpacked ordinary slice becomes the loan source. A scalar payload
    # can independently carry the destination to a helper during the loan.
    for tag, other, pair in (("ok", "err", "slice, u64"), ("err", "ok", "u64, slice")):
        body = (f"let packet: result<{pair}> = {tag}(buf);\n"
                f"match packet {{\n    {tag}(part) {{\n"
                + indent(loan(f"let n = @poke({p});", "part"), "        ")
                + f"\n    }}\n    {other}(e) {{ process_exit(3) }}\n}};")
        yield Case(f"payload.{tag}-{p}", p, b"!", body, POKE)
    yield Case(f"payload.record-{p}", p, b"!",
               f"let item = Item(data: buf, pos: {p});\n"
               + loan("let n = @poke(item.pos);", "item.data"),
               "record Item<T>(data: T, pos: u64);\n" + POKE)
    yield Case(f"payload.enum-{p}", p, b"!",
               "let part = match wrap(buf) { Packet.Data(s) { s } Packet.End(n) { packed_slice(0, 0) } };\n"
               + loan(f"let n = @poke({p});", "part"),
               "enum Packet { Data(slice), End(u64) }\n"
               "fn wrap(s: slice) -> Packet { Packet.Data(subslice(s, 0, 4)) }\n" + POKE)
    yield Case(f"payload.option-{p}", p, b"!",
               f"let pos = some({p});\n"
               + loan("match pos { some(q) { let n = @poke(q); } none { process_exit(3) } };"), POKE)
    yield Case(f"payload.guard-{p}", p, b"!",
               f"let cmd = Command.Store({p});\n"
               + loan("match cmd { Command.Store(q) if @poke(q) == 33 {} _ { process_exit(3) } };"),
               "enum Command { Store(u64), Skip(bool) }\n" + POKE)


def calls():
    for order in ("first", "last"):
        def pair(a, b):
            return f"{a}, {b}" if order == "first" else f"{b}, {a}"

        # Both parameters are live in the callee. Contrast a numeric
        # destination with an ordinary slice from the same or a fresh root.
        for kind, param, action in (
            ("offset", "p: u64", "let n = @poke(p);"),
            ("slice", "s: slice", "let n = value(@slice_put(s, 0, 33));"),
        ):
            params = pair("borrow view: slice", param)
            helper = (f"fn edit({params}) -> unit needs {{ native, stdout }} {{\n"
                      f"    sample(view);\n    {action}\n    sample(view);\n}}")
            if kind == "offset":
                helper = POKE + "\n" + helper
            for p in (14, 18):
                arg = str(p) if kind == "offset" else f"packed_slice({p}, 4)"
                yield Case(f"call.{kind}-{order}-{p}", p, b"!", f"@edit({pair('buf', arg)});", helper)
            if kind == "slice":
                yield Case(f"tracked.{order}", 14, b"!", f"@edit({pair('buf', 'buf')});", helper,
                           reject="cannot pass borrowed source to mutable parameter")

        # Argument evaluation precedes the parameter loan. An outer
        # lexical loan, if present, is already live in both arguments.
        params = pair("borrow v: slice", "n: u64")
        helper = POKE + f"\nfn see({params}) -> unit needs {{ native, stdout }} {{ sample(v); sample(v) }}"
        args = pair("buf", "@poke(15)")
        yield Case(f"timing.argument-{order}", 15, b"!", f"@see({args});", helper, timing="before")
        helper = POKE + f"\nfn see({params}) -> unit {{}}"
        yield Case(f"call.argument-{order}", 15, b"!", loan(f"@see({args});"), helper)

    for i in (2, 3):
        yield Case(f"call.cell-{i}", 8 * i, WORD, f"@edit(buf, {i});",
                   "fn edit(borrow view: slice, i: u64) -> unit needs { native, stdout } {\n"
                   f"    sample(view);\n    let n = @put_cell(i, {NUMBER});\n    sample(view)\n}}")


def descriptors():
    for p in (14, 17, 18):
        body = f"let other = packed_slice({p}, 4);\n" + loan("let n = value(@slice_put(other, 0, 33));")
        yield Case(f"slice.independent-{p}", p, b"!", body)
    # The writer overlaps at index zero, but the selected byte is outside.
    yield Case("slice.outside", 18, b"!",
               "let other = packed_slice(17, 4);\n" + loan("let n = value(@slice_put(other, 1, 33));"))
    for name, writer, p in (("same", "buf", 14), ("overlap", "packed_slice(14, 4)", 14),
                            ("disjoint", "packed_slice(18, 4)", 18)):
        helper = """fn edit(a: slice, b: result<slice, u64>) -> unit needs { native, stdout } {
    match b {
        ok(out) {
            borrow view = a;
            sample(view);
            let n = value(@slice_put(out, 0, 33));
            sample(view)
        }
        err(e) { process_exit(3) }
    }
}"""
        yield Case(f"slice.result-{name}", p, b"!", f"@edit(buf, ok({writer}));", helper,
                   reject="arguments alias during a borrow" if name == "same" else "")
    yield Case("tracked.subslice", 15, b"!",
               "let alias = subslice(buf, 1, 2);\n" + loan("let n = value(@slice_put(alias, 0, 33));"),
               reject="cannot write to slice while borrowed")
    yield Case("timing.initializer", 15, b"!",
               "borrow view = if true { let n = @poke(15); buf } else { buf };\nsample(view);\nsample(view);",
               POKE, timing="before")
    yield Case("timing.ended", 15, b"!",
               "if true { borrow view = buf; sample(view); sample(view) };\nlet n = @poke(15);",
               POKE, timing="after")


def cases():
    yield from raw()
    yield from transfers()
    for p in (15, 18):
        yield from indirect(p)
        yield from payloads(p)
    yield from calls()
    yield from descriptors()
