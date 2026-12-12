"""Each @ marks a required diagnostic on the next token, in the second file."""
from dataclasses import dataclass

MUST = "--must-use"
STRICT = "--strict-borrows"
TYPES = b"""// The separator after this file counts in combinedByte.
record Box<T>(key: T, item: option<u64>);
record Page(a: option<u64>, b: option<bool>, c: option<bytes>);
record Slots<K, V>(a: option<u64>, key: K, b: option<bool>, value: V, c: option<bytes>);"""
WIDE = "record Wide(a: option<u64>, b: option<bool>, c: option<bytes>, d: option<u64>);\n"


@dataclass(frozen=True)
class Failure:
    name: str
    source: str
    message: str
    flag: str = ""

    def files(self):
        data = ("// updated row π\r\n" + self.source + "\nfn main() -> unit {}\n").encode()
        assert data.count(b"@") == 1
        return {"types.oil": TYPES, "bad.oil": data.replace(b"@", b"")}, data.index(b"@")


def failures():
    yield Failure("record-words",
                  WIDE.replace(");", ", @extra: bool);"), "too many record words")
    yield Failure("argument-words",
                  "fn copy<K,V>(a: Slots<K,V>, b: Slots<K,V>, n: u64) -> Slots<K,V> @{ b }",
                  "too many argument slots")
    copies = "".join(f"    let x{i} = Slots(..a);\n" for i in range(6))
    yield Failure("live-words",
                  "fn full<K,V>(a: Slots<K,V>, b: Slots<K,V>) -> Slots<K,V> {\n" + copies +
                  "    let @extra = false; x5\n}", "too many local slots (limit 64)")
    yield Failure("ok-width", WIDE + "fn wrap(x: Wide) -> result<@Wide, bool> { ok(x) }",
                  "invalid result payload type")
    yield Failure("err-width", WIDE + "fn wrap(x: Wide) -> result<bool, @Wide> { err(x) }",
                  "invalid result payload type")
    yield Failure("enum-width",
                  "record Seven(a: option<u64>, b: option<bool>, c: option<bytes>, id: u64);\n"
                  "enum Fault { Empty(Seven) }\n"
                  "fn wrap(x: Seven) -> result<Seven, @Fault> { err(Fault.Empty(x)) }",
                  "invalid result payload type")
    yield Failure("payload",
                  "fn patch(row: Box<u64>) -> Box<u64> { Box(item: @some(false), ..row) }",
                  "record field type mismatch")
    yield Failure("all-fields",
                  'fn patch(row: Box<u64>) -> Box<bytes> { Box(key: "π", item: none, ..@row) }',
                  "record update base type mismatch")
    yield Failure("wrong-error",
                  "fn patch(row: Box<u64>, x: result<Page, bool>) -> result<Page, bytes> {\n"
                  "    let p = @try x; ok(Page(a: row.item, ..p))\n}", "try error type mismatch")
    yield Failure("borrowed-override",
                  "fn patch(borrow data: slice, x: Box<slice>) -> Box<slice> { Box(key: @data, ..x) }",
                  "invalid type argument")
    yield Failure("retained-alias", """fn update() -> unit needs { native } {
    let view = packed_slice(0, 1);
    let old = Box(view, none);
    let next = Box(item: some(0), ..old);
    borrow loan = view;
    let _discard_write = @slice_put(next.key, 0, 1);
}""", "cannot write to slice while borrowed", STRICT)
    yield Failure("cleared-tag", """fn use_page(@x: result<Page, bool>) -> unit {
    let old = Box(1, some(0));
    let next = Box(item: none, ..old);
    match next.item { some(n) { let _discard_read = x; } none {} }
}""", "discarded result (use it on every path or bind with let _discard_REASON)", MUST)
