# A write through a second slice parameter

A fresh descriptor can point into a loan held by a callee. The Linux
[compiler](../../oil.oil) now checks the selected byte of a known
`slice_put` behind a [parameter pair](../borrow-conflicts/), including
a slice carried by the selected arm of a result.

In [`slice.result-overlap`](../ownership-probes/programs.py), `edit`
borrows `buf` at bytes `[14,18)`, samples it, writes byte zero of the
success payload and samples the same loan again.

| Call | Ordinary samples | Strict diagnostic at byte 738 |
| --- | --- | --- |
| `edit(buf, ok(buf))` | `OPQR` → `!PQR` | `arguments alias during a borrow` |
| `edit(buf, ok(packed_slice(14,4)))` | `OPQR` → `!PQR` | `write overlaps borrowed slice` |
| `edit(buf, ok(packed_slice(18,4)))` | `OPQR` → `OPQR` | Pass |

For an independent writer at `[13,17)`, index 0 selects byte 13 and
passes. Index 1 selects byte 14 and fails. Empty views, out-of-bounds
indices and known non-slice payloads supply no evidence of a write.
The existing origin checks take priority, even for disjoint subslices
of a shared parent.

## Reproduce

Run from the repository root with Bash and Python 3. The default stages
the compiler from source with the native Linux seed. An optional directory
selects existing `oil-linux-x64` and `oil-linux-arm64` compilers. On ARM64
set `QEMU_X86_64` to run the other host.

```sh
suite=bootstrap/tests/pair-spans/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
bootstrap/tests/ownership-probes/verify.sh --emit slice.result-overlap
```

On Linux x64 and emulated Linux ARM64, each compiler executes its own
target. The [runner](verify.py) covers 23 examples, including both
argument orders, both result arms, nested calls and descriptor aliases.
It also sends all 900 [slice store intervals](../loan-intervals/) through
a wrapper that reorders the arguments. Ordinary mode changes 312 loans
and leaves 588 stable. Strict mode rejects the 312 mutations at the outer
call. The [shared checks](../helper-loans/verify.py) compare diagnostics
with and without `--must-use`, require exit 2 with no executable or map
on rejection, and compare passing images, maps and byte traces in both modes.

Separate cases exercise all 120 pairs in one function, recovery after
a rejected body, and all 16,384 descriptors with a deeply nested call
using the last local slot and the highest valid workspace index.

## Storage and limits

The three words per function keep all 120 original pair bits. For
parameter *i*, only the low *i* bits of its mask can name an earlier
parameter. The other bits in masks 1–7 and 8–15 provide 28 and 36 bits
respectively. Mask zero stays available for the existing summary kind.
The 64 spare bits hold a presence flag, a 25-bit byte index, an optional
one-based index parameter and two 16-bit masks for readers and writers.
The checker tests only edges present in the original pair matrix.

Each call keeps its own facts and a mask of packed operands in frame
slots 8 and 5. A nonempty exact span takes 57 bits. The high seven bits
hold zero for a fresh descriptor or a one-based origin number up to 64.
An operand with several origins keeps the full origin mask and loses
the byte check. No workspace region or table limit changes.

The checker retains the first eligible index in a function and can
combine pairs that use that index. It follows bare index parameters and
small `wrap_add` offsets through direct calls. Other indices, unknown
byte values and unknown spans can escape. A callee that narrows a formal
or merges several paths can lose precision because the pair records
origins and roles, without the full sequence of projections or control
flow. A successful check cannot guarantee that borrowed bytes stay stable.
