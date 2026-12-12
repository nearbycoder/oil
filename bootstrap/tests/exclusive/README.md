# Strict slice borrows on Linux

Use a compiler built from [oil.oil](../../oil.oil) for the current
`--strict-borrows` checks. From the repository root on Linux x64, run
the following commands. On ARM64, use `bootstrap/seeds/oil-linux-arm64`
for the first build.

```sh
d=$(mktemp -d)
oil="$d/oil"
bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o "$oil"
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

## Direct writes to known workspace spans

A local loan can also protect an exact, nonempty byte range. The compiler
tracks known `packed_slice` spans through local copies and narrows them
for exact `subslice` calls. When it detects an overlapping destination
for a direct write through an independent descriptor or raw address,
it reports `write overlaps borrowed slice` at the write.

```oil
fn main() -> unit needs { native } {
    let reader = packed_slice(0, 4);
    let writer = packed_slice(0, 8);
    borrow view = reader;
    let clear = slice_put(writer, 4, 8);
    let conflict = packed_set(3, 2);
}
```

The loan covers bytes `[0, 4)`. The independent writer covers those bytes
too, but its selected byte 4 is outside the loan. The next call writes
byte 3. For `packed_put_word` check all eight bytes starting at the byte
offset. For `put_cell` the start is eight times the cell index. Even a
one-byte intersection counts. The [interval suite](../loan-intervals/)
also exercises transfers and empty ranges.

## Limits

* An unknown loan start or write index can leave the overlap undecided.
  [A runtime-selected destination](../loan-views/pass/documented_limits.oil)
  can still change a live view. Shared origins remain protected even
  when the write index is unknown.
* [Direct helper calls](../helper-loans/) can now expose an overlapping
  store. The checker can follow one eligible straight-line write through
  a chain of calls. Conditional writes, additional stores and unknown
  addresses can still escape that check. Passing the borrowed source
  itself to a mutable parameter still fails the origin check.

End the loan before reusing the storage or keep the whole destination
disjoint. Strict checking gives no general guarantee of byte stability,
ownership or safety across arena resets.

## Verification

From the repository root run `bootstrap/tests/exclusive/verify.sh`.
It stages temporary compilers, checks accepted controls and exact
diagnostics, and runs [scoped.oil](scoped.oil). For both Linux targets
it compares strict compiler, example and model builds byte for byte with
the native seed's ordinary builds. Set `QEMU_AARCH64` on Linux x64 or
`QEMU_X86_64` on Linux ARM64 to run both compiler hosts and their examples.

Run `bootstrap/tests/loan-views/verify.sh` for the [ordinary runtime
traces and strict rejections](../loan-views/). The [parameter pair
suite](../borrow-conflicts/) covers forwarding, folds and all 120 pairs
of a 16-argument function.
