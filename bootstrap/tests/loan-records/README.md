# Can a write change a slice borrowed from a record?

At `3225f800`, both Linux compilers reject the write in [slot.oil](slot.oil)
with `--strict-borrows`. The ordinary program prints `66`. The field `r.v` refers to bytes
`[14, 18)`. Cell 2 writes `[16, 24)`, so index 2 of the live view reads
the new low byte. Borrowing the same `packed_slice(14, 4)` directly
reports `write overlaps borrowed slice` at `put_cell`.

End the borrowing block before reusing those bytes, or reserve the full
destination outside the view. Copying or updating an immutable record
can preserve a descriptor pointing to the same mutable bytes.

## Reproduce

Run from the repository root on Linux with Bash and Python 3. On ARM64,
use `QEMU_X86_64` for the second host.

```sh
suite=bootstrap/tests/loan-records/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both --verbose
"$suite" bootstrap/seeds --exact
```

The [runner](verify.py) uses the native Linux seed to build fresh
compilers from [oil.oil](../../oil.oil). A directory argument instead
selects staged `oil-linux-x64` and `oil-linux-arm64` compilers. It runs the
native compiler and any configured guest, each building and running its
own target programs. `--both` requires both. Use `--verbose` for case names,
samples and diagnostic offsets. **`--exact` fails on any remaining mutation
accepted under strict checking.** The default accepts new protections
without requiring a particular gap count.

To extract the instrumented example and inspect both four-byte samples
on Linux x64, run

```sh
(
  set -eu
  out=$(mktemp -d)
  oil=bootstrap/seeds/oil-linux-x64
  bootstrap/tests/loan-records/verify.sh --emit slot.cell-2 > "$out/test.oil"
  "$oil" check --json --must-use "$out/test.oil"
  "$oil" build "$out/test.oil" -o "$out/test"
  "$out/test" | od -An -tx1 -N8
)
```

Expect `4f 50 51 52 4f 50 42 00`. The same loan reads `OPQR` and then
`OPB\x00`. In `slot.cell-4` both samples are `OPQR` and the destination
still changes. In `slot.writer-16`, the field supplies the independent
writer for `slice_put` while the loan comes from a direct descriptor.

## Results per host

At `3225f800` strict checking rejected all 82 previously missed mutations
and the two required conflicts. All 90 stable controls ran, including
`origin.sibling` and `origin.old`. The repository verifier runs this suite
with `--exact`. The [field tests](../field-spans/) also check two independent
groups of aliases returned from the same block.

### Baseline at `8aa3ed97`

Native x64 and emulated ARM64 agreed on all 174 ordinary executions,
170 strict executions and four strict rejections.

| Generated cases | Strict accepted, changed | Strict accepted, stable | Strict rejected, changed | Strict rejected, stable |
| --- | ---: | ---: | ---: | ---: |
| 33 routes used as reader and writer, plus parent-only writes | 66 | 70 | 0 | 0 |
| Every field of an eight-slice record | 8 | 8 | 0 | 0 |
| Byte, word, copy, two projected descriptors and an empty view | 8 | 9 | 0 | 0 |
| Direct span and descriptor origin controls | 0 | 1 | 2 | 2 |
| **Total** | **82** | **88** | **2** | **2** |

The [generator](programs.py) varies field order, repeated and independent
type arguments, two-word option neighbors, record and field copies,
subslice order, expired loans, retained and replaced fields, old values,
selected `if` and `match` arms, and a branch with only one field in common.
It also projects slices into both result arms, enum variants and an enum
inside a result, then stores the nested payload back in a record.
[Generic records](../generic-records/) cannot themselves fill these
payloads. Concrete slice fields and records inside records are unsupported.

## What counts as a regression

Every program initializes 48 distinct bytes, samples the same live loan
through `slice_get` before and after one write, verifies the return value
and emits the final frame. Python independently patches the destination
bytes and checks both samples and the full frame. Each executable must
exit zero with exact stdout and empty stderr. Every process has a timeout.

* Ordinary checking, building and execution must succeed. Checks with and
  without `--must-use` must agree in both modes. Every strict acceptance
  must reproduce the ordinary trace. Rejected builds must exit 2, match
  the JSON diagnostic and byte offset, and leave no executable.
* A changed sample is a `gap` if accepted. A borrow, loan, overlap or
  alias diagnostic at the marked writer counts as `protected`. The direct
  overlap and same-origin write require their existing exact diagnostics.
* Stable controls must pass, including writes to unselected fields,
  superseded spans and bytes just outside a narrowed view. Two cases
  measure the [conservative origin check](../exclusive/) separately.
  In `origin.sibling` the writer uses the other field. In `origin.old`
  it uses the old field after replacement. Both leave the loan unchanged.
  Only these two may report `cannot write to slice while borrowed` at
  the writer or pass with finer origin tracking.

These are bounded observations of successful local operations. The suite
does not establish general alias safety or cover dynamic addresses,
arbitrary control flow, helpers that hide writes, or arena lifetimes.
See [ownership probes](../ownership-probes/) for indirect writes and
[loan intervals](../loan-intervals/) for a wider range of destinations.
