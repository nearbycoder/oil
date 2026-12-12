# Conflicts between ordinary slice parameters

A function can borrow one parameter while writing through another.

```oil
fn protect(a: slice, b: slice) -> result needs { native } {
    borrow view = a;
    slice_put(b, 0, 42)
}
```

With `--strict-borrows`, calling `protect(s, s)` reports
`arguments alias during a borrow` at `protect`. If `s` covers bytes
`[0,2)`, a separate `packed_slice(0,2)` in either argument still overlaps.
The compiler reports `write overlaps borrowed slice` at the call.
The adjacent `packed_slice(2,2)` passes in both orders.
A helper that only reads both
slices or writes after the loan ends can take the same slice twice.
The [ordinary-mode example](../loan-views/fail/aliased_params.oil)
shows the change observed through the borrowed view without strict checking.

The compiler records pairs only when it compares origins during a live
loan. A mutable parameter counts as a possible write under the existing
[strict rules](../exclusive/). Direct calls substitute the actual origins
for each pair. A wrapper can therefore pass the requirement on to its own
callers. A changing fold accumulator also carries it across iterations.
The table uses three words per function for at most 120 pairs and stores
one origin mask per argument of each active call. The first nonempty
table triggers dependency ordering if needed, so graph scratch can be
reused after ordering finishes.

The usual limits on descriptor tracking apply. Independent descriptors
can cover the same bytes, raw workspace writes can change the data, and
merging possible origins can cause conservative rejections. Calls through
pure callback parameters still use the shared callback signature.

## Verification

From the repository root, run `bootstrap/tests/borrow-conflicts/verify.sh`.
It stages temporary compilers for both Linux targets. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to run the other compiler and its output.
The tests cover every parameter pair, the full function table, forwarding,
nested arguments, returned slices, folds, and ordinary and strict diagnostics.
They compare executable and map bytes, run a valid program, and check that
rejected builds leave neither file behind.
