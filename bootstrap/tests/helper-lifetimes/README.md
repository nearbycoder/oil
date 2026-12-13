# Lifetime checks across helper calls

Run from the repository root on Linux. The [runner](verify.py) builds a
fresh compiler for each host by default. An optional directory selects
staged `oil-linux-x64` and `oil-linux-arm64` compilers instead.

```sh
bootstrap/tests/helper-lifetimes/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/helper-lifetimes/verify.sh --both
bootstrap/tests/helper-lifetimes/verify.sh /path/to/staged-compilers --both
```

On ARM64 use `QEMU_X86_64` for the other host. Each host runs its compiler
and executes its own output. The suite checks the diagnostic code, file,
byte offsets, line and column. Rejected builds must exit 2 without creating
an image or a map. Accepted images and maps must match the ordinary build
on the same target.

## What changes

A live one-byte loan at byte 14 reads 65 before the call. Each of these
[programs](verify.py) can change the second reading to 35.

| Call | Write | Disjoint control |
| --- | --- | --- |
| `edit(14)` | Two earlier byte stores touch 0 and 1, then the third touches 14 | `edit(15)` |
| `relay(packed_slice(13,4))` | An immutable alias narrows the argument by one byte, then writes index zero | `relay(packed_slice(14,4))` |

Both `--strict-borrows` and `--checked` reject these calls with
`write overlaps borrowed slice`. The controls read 65 twice. The suite
also covers a fourth store, word and cell widths, a copy before or after
a fixed store, reordered arguments, a deferred handler, nested windows,
empty slices and failed bounds checks. A shorter nested window still
requires the original parent request to fit.

For Linux `check` and `build`, `--checked` enables `--strict-borrows` and
`--must-use`. When a tracked helper may write during a loan and its
destination cannot be established, it reports
`cannot prove helper write disjoint from borrowed slice` at the call.
For a direct store the message omits `helper`. The legacy flags retain
their behavior on unresolved destinations. A checked refusal can include
an execution that happens to be disjoint.

## Bounds and scope

Single stores, ordinary pairs of fixed stores and single copies use the
original compact rows. Longer sequences, mixtures of copies and stores,
and pairs with relative windows use tag 6. The remaining words delimit
ordered triples in cells 1950200–1950798. Bit 8 of the header marks
incomplete information. Cells 1950193–1950199 hold a temporary triple,
the published and tentative cursors, flags and the current call's
uncertainty. Nested windows needing an earlier parent bound grow down
from the opposite end in two-cell entries. Cells 1718798–1718799 track
that end. Only a successful body commits allocations.

At most 199 triples fit across a compilation when no nested bounds share
the space. The suite tests exactly 199 and a truncated 200th store. A
checked call with an incomplete summary and a live loan is refused.
The compatibility profile can still miss writes beyond the limit.

This analysis targets direct helper calls to `packed_set`,
`packed_put_word`, `put_cell`, `slice_put` and `packed_copy`, and the
first unconditional handler of a deferred plan. It does not establish
general lifetime safety for arbitrary callbacks, other native effects,
later deferred steps or resets.
