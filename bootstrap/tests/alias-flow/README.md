# Forwarded write destinations on Linux

A helper can select an address or writable view before passing it to a
store. The strict checker keeps the condition and both operands until a
caller supplies the missing facts. For example, only the second call
below writes byte 37.

```oil
fn choose(flag: bool, left: u64, right: u64) -> u64 needs { native } {
    let dst = if flag { left } else { right };
    packed_set(dst, 90)
}

fn main() -> unit needs { native } {
    borrow v = packed_slice(37, 1);
    let first = choose(false, 37, 39);
    let second = choose(true, 37, 39);
}
```

Both `--strict-borrows` and `--checked` report `write overlaps borrowed slice`
at the second call. The same substitution works across reordered arguments,
record fields, unguarded enum payload stores and the first deferred handler.
A fixed-count fold can add a constant displacement when its complete body
is the builtin `wrap_add(accumulator, constant)`. A returned slice uses
summary tag 132 when the function has no competing loan or effect summary.
Nested subslices retain the full minimum extent of the original request.

## Verification

Run from the repository root. Supply the directory of staged Linux compilers
as an optional positional argument. Otherwise the runner builds fresh
compilers from [oil.oil](../../oil.oil) using the native seed.

```sh
bootstrap/tests/alias-flow/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/alias-flow/verify.sh --both
```

On ARM64, set `QEMU_X86_64` for the other compiler host. The runner reuses
the [ownership model](../ownership-model/) for its 26 alias witnesses
and two forwarded repros. Another 26 cases exercise opposite unselected
destinations, store widths, reordered fields and arguments, invalid
intermediate views, folds, deferred calls and loss of precision.

Each host executes ordinary programs and compares the trace with the
expected bytes. The 27 exact rejections must point to the marked call
or write. The 23 stable controls must have identical images, maps and
output in all three modes. Four unresolved writes still execute under
strict checking and require a source-located refusal under `--checked`.
Rejected builds must leave no image or map.

## Bounds

The compiler stores 64 local references at cells 1719880–1719943 and the
current reference and two cursors at 1719944–1719946. Cells 1729220–1729999
hold five-word expressions and temporary record field snapshots. Only a
successfully published summary can retain storage across bodies. Scratch
exhaustion, nested unresolved selections, guarded enum arms and unsupported
folds can leave a destination unknown. For the fixed stores covered here,
`--checked` refuses an unresolved write across a live loan.
