# Scoped slice borrows

The self-hosted Linux compiler checks read-only slice loans at compile time.
Use `borrow` to restrict how a helper or a block can use a view.

```oil
fn first(borrow data: slice) -> result needs { native } {
    slice_get(data, 0)
}

fn first_payload_byte(packet: slice) -> result needs { native } {
    borrow frame = packet;
    let payload: slice = subslice(frame, 2, 1);
    first(payload)
}
```

A local loan starts at `borrow name = expression;` and lasts through the
enclosing block. The optional annotation is `: slice`. The initializer can
be any ordinary or borrowed slice. A parameter marked `borrow name: slice`
can receive either kind of argument and confines the loan to the call.
The compiler still accepts `borrow` as an ordinary variable or function name.

- Use `slice_len`, `slice_valid`, `slice_get` and `subslice` with the usual
  bounds and effect checks. A subslice, another borrow or a `let` alias
  keeps the restriction, even with an explicit `: slice` annotation.
- Nested blocks can read an enclosing loan. They can yield a byte, a
  length, a `result` or any other value that does not carry the loan.
- A loan cannot be the result of **any** block, including a function body,
  an `if` or `match` arm and a loop body. This conservative rule also covers
  an outer loan used as a nested block's result. A loan cannot initialize
  a fold accumulator. After a block ends, its local names are out of scope.
- Writing through a loan with `slice_put` fails. Passing it to a plain
  `slice` parameter also fails, even when the helper only reads. Mark the
  parameter to have the compiler check the helper's body. Exported
  functions cannot declare borrowed parameters.

For example, this function fails with `borrowed slice escapes block`.

```oil
fn leak(borrow data: slice) -> slice {
    let copy: slice = data;
    subslice(copy, 0, 1)
}
```

The check follows **descriptors**. It does not freeze the packed workspace,
invalidate ordinary aliases or track overlapping byte ranges. An ordinary
slice or a native workspace operation can still change the same bytes.
There is no exclusive loan, arena reset check or integration with the
[generational owner library](../../lib/owned/). Ordinary slices retain
their existing behavior, including returns and writes. Loans use the same
one-word representation and calling convention.

## Run the example and tests

[packet.oil](packet.oil) checks the length and checksum of a binary frame.
See [the walkthrough](packet.md) for the input bytes and expected output.
From the repository root on Linux x64, build a temporary compiler from
source and run the example. On ARM64 use `oil-linux-arm64`.

```bash
d=$(mktemp -d)
bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o "$d/oil"
"$d/oil" build bootstrap/tests/borrows/packet.oil -o "$d/packet"
"$d/packet"
```

Run `bootstrap/tests/borrows/verify.sh` to rebuild both Linux targets in a
temporary directory, check diagnostics and run the packet and existing slice
examples. The script compares the packet executable with the equivalent
unmarked program compiled by the original seed. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to the emulator executable to exercise both
compilers and their generated programs.
