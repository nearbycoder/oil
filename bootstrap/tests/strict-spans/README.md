# Exact workspace loans on Linux

With `--strict-borrows`, [the compiler](../../oil.oil) reports
`write overlaps borrowed slice` at a direct writer whose destination
intersects a known local loan. In [overlap.oil](overlap.oil) the loan
covers bytes `[14, 18)` and cell 2 covers `[16, 24)`. The ordinary
executable prints `65` then `66` by reading the same loan twice.
A store to cell 3 would be disjoint.

A local loan starts after its initializer and expires at the end of the
block. [scope.oil](scope.oil) demonstrates both boundaries and a write
through an independent overlapping descriptor. Its selected byte is 18,
just past the loan. The [descriptor rules](../exclusive/) still apply
first, including the existing rejection of writes to disjoint siblings
that share an origin.

## What the compiler tracks

- A nonempty `packed_slice` with an exact start and count has a known
  span. The compiler uses singleton unsigned bounds, including literals,
  follows local copies and valid exact `subslice` operations, and keeps
  a span across branches when the arms agree.
- `packed_set` and an in-bounds `slice_put` write one byte.
  `packed_put_word` writes eight bytes at any alignment. Cell operations
  use eight bytes per cell. Empty and adjacent intervals do not overlap.
- `packed_copy` checks its destination. `packed_remove` checks the entire
  input range because compaction can write throughout it. Reads and
  directory listings check the requested output capacity, so a short
  transfer can still be rejected. For `bytes_to_cells`, the compiler
  knows the [decoded byte length](../loan-literals/) of a string literal
  and its immutable local copies. File metadata uses the
  fixed output width and `local_poll` writes only the third cell of each
  triple. [The writer cases](verify.py) list the checked operations.

Unknown spans alone do not trigger this diagnostic. The compiler also
tracks [selected fields and payloads](../field-spans/) and can follow
[one fixed-width store through direct calls](../helper-loans/). It can
lose a span in a changing fold accumulator or a conditional helper. It
does not pair stdout capture with its eventual commit. A successful check cannot guarantee stable bytes. The
[ownership probes](../ownership-probes/) exercise these limits.

## Verification

Run from the repository root with Bash and Python 3. The runner builds
temporary compilers with the native Linux seed. To test existing compilers,
pass a directory containing `oil-linux-x64` and `oil-linux-arm64`.
Set `QEMU_X86_64` on ARM64 to run x64 as the guest.

```sh
bootstrap/tests/strict-spans/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/strict-spans/verify.sh --both
```

The runner checks diagnostic offsets with and without `--must-use`,
recovery across functions, all 64 loan slots, both target images and maps
against ordinary seed output, and failure before either output is opened.
Each compiler host runs its matching sample executables. File and socket
cases are compile-time checks only. The separate
[interval suite](../loan-intervals/) measures actual mutations and
accepts `--exact` to fail on any remaining accepted mutation.
