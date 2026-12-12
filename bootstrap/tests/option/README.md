# Scalar options in the native compiler

Use `option<u64>`, `option<bool>` or `option<bytes>` when a value can be
absent. [find.oil](pass/find.oil) keeps the first matching byte offset,
including offset zero. An empty input leaves the accumulator at `none`.

```oil
fn find(input: bytes, target: u64) -> option<u64> {
    fold i in range(len(input)) with found = none {
        match found {
            some(first) { some(first) }
            none { if byte_or(input, i, 0) == target { some(i) } else { none } }
        }
    }
}
```

`some(expr)` infers the payload type from its operand. Bare `none` needs
an expected option type from a function return, a parameter, a record field
or an annotated local such as `let label: option<bytes> = none;`. It flows through
parentheses, `if` branches, match arms and fold initializers. A fold body
uses its accumulator's type. For a local initialized by a conditional with
a `none` arm, annotate the local. The compiler checks each arm independently.

Match `some(value)` and `none` exactly once each, in either order.
Only the `some` arm binds a payload. The subject is evaluated once, and
both arms must yield the same type. Bare references to existing locals
named `some` or `none` retain their ordinary meaning. Both function names
are reserved.

## Record fields

A field can have any of the three concrete option types. Both positional
and labeled constructors provide the expected type for `none`. An update
can clear a field with `none` or leave it unchanged by omitting the label.

```oil
record Item(id: u64, label: option<bytes>);
fn rename(item: Item) -> Item { Item(label: some("new"), ..item) }
fn clear(item: Item) -> Item { Item(label: none, ..item) }
fn name(item: Item) -> bytes {
    match item.label { some(text) { text } none { "-" } }
}
```

Each option field counts as two words toward the eight-word record limit,
the 16-word parameter budget and the 64 live slots. A record payload of an
enum or result can use at most seven words. A record inside an enum inside
a result can use six, as in [parcel.oil](pass/parcel.oil). A generic record
can include a concrete option field or an [`option<T>` field](../generic-options/)
whose parameter resolves to a supported scalar.

## Representation and limits

The payload retains all 64 bits in rax or x0. The tag in rcx or x1 is
zero for `some` and one for `none`. The absent payload word is initialized
to zero. A standalone option parameter uses one of the 16 parameter
words plus a tag. Option parameters share the 8,192-entry
indexed parameter table with typed results, nominal types and type variables.

Options and results have distinct types. Use an explicit match to
[convert between them](pass/mixed.oil). The `try` binding and deferred
effect handlers still require results. A [successful result](../result-options/)
can carry an option when the error is `u64`. An option itself still
requires a concrete `u64`, `bool` or `bytes` payload. Options cannot be exported,
used directly as enum payloads or passed as generic type arguments.

## Verification

From the repository root on Linux, run `bootstrap/tests/option/verify.sh`.
It builds the current compiler in a temporary directory using the host
seed. To test already rebuilt compilers, pass their directory as the
first argument. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
run both Linux compilers and compare their output images for each target.

The runner checks stdout, [rejections](fail/expected.tsv) in check and
build modes, detailed call errors and independent body diagnostics.
Generated tests fill all 64 slots and compare the binaries for option
construction and forwarding with equivalent full-width result operations.
A single option field also has the same two-word layout as its record.
