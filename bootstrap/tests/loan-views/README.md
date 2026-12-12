# Slice-borrow view conformance suite

Executable regression suite for the documented `--strict-borrows` rules in
[`bootstrap/tests/exclusive/README.md`](../exclusive/README.md).

## Coverage

All fixtures are ordinary Oil programs exercising four slice view forms:
direct copies (`let copy = buf`), subslices (`subslice`), returned views from
helper functions, and alternative views selected by a `bool` (both through a
helper and inline `if`).

* [`pass/views_and_scopes.oil`](pass/views_and_scopes.oil): valid reads during
  active borrows (including nested loans and `borrow` parameters), writes
  inside a borrow initializer before the loan starts, writes to distinct
  buffers (including non-returned arguments of helper calls and a third buffer
  while a bool-selected view is borrowed), and writes after local or parameter
  borrow scopes end. Checked in both ordinary and `--strict-borrows` modes,
  built for both Linux targets, and executed against
  [`pass/views_and_scopes.out`](pass/views_and_scopes.out).
* [`pass/documented_limits.oil`](pass/documented_limits.oil): explicit
  executable checks for the documented descriptor-origin limits (below),
  verified against [`pass/documented_limits.out`](pass/documented_limits.out).
* [`fail/`](fail/) and [`fail/expected.tsv`](fail/expected.tsv):
  * `strict-only` cases pass ordinary `check` and `build`, and fail under
    `--strict-borrows` with exact diagnostic message and byte offset for writes
    or mutable-parameter passes conflicting with direct copies (source, earlier
    alias, and later alias), subslices (parent, child, and disjoint sibling),
    returned views (source and returned view), bool-selected views (left arm,
    right arm, and merged target), and same-call borrow/mutable parameter
    conflicts in either order.
  * [Two ordinary parameters](fail/aliased_params.oil) receive the same
    slice. The ordinary executable prints [55 and 60](fail/aliased_params.out)
    as the write through `b` changes the borrowed view of `a`. Strict
    checking rejects the call to `aliased_params`. The
    [parameter pair tests](../borrow-conflicts/) cover forwarding and cases
    where the same argument can safely appear twice.
  * `both` cases confirm that baseline read-only borrow rules (writing directly
    through a borrowed view, or passing a borrowed view to a plain `slice`
    parameter) fail identically in ordinary and `--strict-borrows` modes.

## Explicit limits

As documented in [`bootstrap/tests/exclusive/README.md`](../exclusive/README.md),
`--strict-borrows` tracks known descriptor origins rather than byte-range
ownership:

1. **Independent `packed_slice` descriptors**: two separate `packed_slice`
   calls covering overlapping byte offsets are treated as distinct origins;
   borrowing one does not block `slice_put` through the other.
2. **Direct workspace primitives**: `packed_set`, `packed_put_word`, and
   `put_cell` can still mutate bytes covered by a live `borrow`.
3. **No general byte-stability or lifetime guarantee**: strict checking does
   not guarantee byte stability, general ownership, or safety across arena
   resets.

Limits 1 and 2 are executed directly in
[`pass/documented_limits.oil`](pass/documented_limits.oil) so the boundary
between checked descriptor origins and unchecked mutations stays visible.

## Running

From the repository root on Linux x64:

```sh
bootstrap/tests/loan-views/verify.sh
```

Set `QEMU_AARCH64` on Linux x64 (or `QEMU_X86_64` on Linux ARM64) to exercise
both Linux compilers and run the compiled binaries for both architectures. An
optional directory argument overrides `bootstrap/seeds`:

```sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/loan-views/verify.sh
```
