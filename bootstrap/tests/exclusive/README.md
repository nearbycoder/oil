# Strict slice borrows on Linux

Both Linux seeds accept `--strict-borrows`. From the repository root on
Linux x64, run the following commands. On ARM64, set `oil` to
`bootstrap/seeds/oil-linux-arm64`.

```sh
d=$(mktemp -d)
oil=bootstrap/seeds/oil-linux-x64
"$oil" check --strict-borrows --json bootstrap/tests/exclusive/scoped.oil
"$oil" build --strict-borrows bootstrap/tests/exclusive/scoped.oil -o "$d/example"
"$d/example"
```

[The example](scoped.oil) prints 17 twice with a loan in scope, then 42
after a write through the original alias. Move the write into the `if`
block and the compiler reports `cannot write to slice while borrowed`.

The option works with `check`, `build` and `model`. Put it after the
command, before any source paths. A mapped build accepts either order of
`--strict-borrows` and `--map FILE`. The usual `--json`, `--json --detail`
and `--json --all` modes work with strict checking. Without the option,
the [original read-only borrow rules](../borrows/) apply. Those rules
already reject writing through the borrowed view and letting it escape.

## What the compiler checks

```oil
fn change(packet: slice) -> result needs { native } {
    let head = subslice(packet, 0, 1);
    borrow view = packet;
    slice_put(head, 0, 42)
}
```

Strict checking rejects the last call. The local loan starts after its
initializer and lasts through the enclosing block, even if `view` has
no further reads. It protects the source binding, earlier and later
`let` aliases, and subslices derived from that source. Borrowing a
subslice also protects the parent. Reads and additional loans are allowed.

* Pass a protected source to a `borrow` parameter to keep it read-only.
  An ordinary slice parameter permits mutation, even when the helper
  happens to read only. Generic arguments, records, results and enums
  carrying the source can also expose a mutable slice. The checker
  combines all slice origins in a generic record, including the base of
  an update. A loan on one field can protect sibling slices too.
* A parameter loan lasts for the call. Passing the same source to both a
  borrowed and an unmarked parameter in one call fails in either order.
  After the call the caller can write again if no local loan remains.
* Two ordinary parameters can share a source when the function only reads
  them, or when its writes occur outside the loan. If a function borrows
  one and writes through the other during that loan, the checker records
  that pair. Passing a common source to the pair reports
  `arguments alias during a borrow` at the call. The same rule covers
  passing the second parameter on to a mutable parameter during the loan.
  Direct calls propagate the requirement through forwarding functions.
* The compiler follows possible sources through branches, matches, typed
  payloads, folds and returned arguments. It checks a changing fold
  accumulator against later iterations. When alternatives merge, any
  possible conflict can cause rejection. Sibling subslices share a source
  even when their byte ranges are disjoint.

## Limits

This is a check on known descriptor origins. Two independent calls to
`packed_slice` can still describe overlapping bytes. Code can write those
bytes through the second descriptor or directly through `packed_set`,
`packed_put_word` or `put_cell`. The check gives no general guarantee of
byte stability, ownership, or safety across arena resets.

## Verification

[Slice view examples](../loan-views/) also compare the ordinary and
strict builds, including cases where separate descriptors refer to the
same bytes. Run `bootstrap/tests/loan-views/verify.sh` from the repository
root to check the examples and exact diagnostic locations.
Run [the parameter pair suite](../borrow-conflicts/) for forwarding, folds
and all 120 pairs of a 16-argument function.

Run `bootstrap/tests/exclusive/verify.sh`. It stages compilers in a
temporary directory, checks strict and legacy diagnostics, compares
strict compiler, example and model builds byte for byte with the original
seed's output, and runs the example. Set `QEMU_AARCH64` on Linux x64 or
`QEMU_X86_64` on Linux ARM64 to the local user-mode emulator executable
to exercise both compiler hosts and both generated targets.
