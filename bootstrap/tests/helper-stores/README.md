# Checking two straight-line stores through helpers

With `--strict-borrows`, the [Linux compiler](../../oil.oil) checks up
to two straight-line fixed-width stores (`packed_set`, `packed_put_word`,
`put_cell`, `slice_put`) when direct helper calls make both ranges known.
The two stores are evaluated in order. A terminating first store
(`packed_set`, `packed_put_word` or `put_cell` with a statically known
out-of-bounds address or invalid byte, or a direct `process_exit`) seals
the remaining slot so an unreachable second store is not falsely rejected.
A failed `slice_put` returns `err(34)` without exiting, so the second
store is still checked.

The [helper chain](../helper-chains/) calls `relay(p + 1, p)`, which
forwards to `store(a, b)` to write bytes `b` and `a` in order while a
live loan covers `[14, 18)`.

| Case | Writes | Ordinary samples | Strict result |
| --- | --- | --- | --- |
| `multi.13` | `13`, `14` | `OPQR` → `#PQR` | Reject at `relay` |
| `multi.17` | `17`, `18` | `OPQR` → `OPQ!` | Reject at `relay` |
| `multi.18` | `18`, `19` | `OPQR` → `OPQR` | Pass |

Both rejections report `write overlaps borrowed slice` at byte 824 of
the corresponding standalone program. The compiler at `609d1db4`
accepted `multi.13`.

## Reproduce

Run from the repository root with Bash and Python 3. The [runner](verify.py)
builds fresh compilers from source with the native seed. An optional
directory argument selects staged compilers named `oil-linux-x64` and
`oil-linux-arm64`. On ARM64 use `QEMU_X86_64` for the other host.

```sh
suite=bootstrap/tests/helper-stores/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
"$suite" /path/to/staged-compilers --both
bootstrap/tests/helper-chains/verify.sh --emit multi.13
```

Native Linux x64 and QEMU ARM64 each ran their own compiler and target
programs. On each host the suite checks the following.

* All 5,120 fixed-width [store intervals](../loan-intervals/) run in
  second position after a witness write to byte 96, through a
  forward-declared operand-swapping wrapper. Strict checking rejects
  the 2,108 observed mutations at the outer call and accepts the 3,012
  stable controls.
* The [48-byte oracle](../loan-records/programs.py) checks 25 changed
  loans and 18 stable controls. These include the `multi.*` chain cases,
  shifted offsets, nested calls, unknown operands, wrapped addresses
  that land back in bounds, reordered `slice_put` pairs, returned enum
  slice wrappers (tag 128), eager arguments, copy fallback priority,
  deferred handlers, conditional/early-exit controls, a third store
  beyond the two-slot limit, and 16-parameter wide signatures with
  `borrow` parameters and slot-16 operands.
* Thirteen exit-path cases verify that statically terminating first
  stores and `process_exit` calls compile identically in both modes and
  exit as expected, while an overlapping store before `process_exit` is
  still rejected.
* Full capacity exercises all 16,384 function descriptors, 64 live loans
  and 512 frames together with full-workspace concrete slices in both
  halves of a double-store summary, followed by diagnostic recovery
  checks after bad return types, wrong arity and missing effects.

The [shared checks](../helper-loans/verify.py) require exact diagnostics
with and without `--must-use`. A rejected build must exit 2 and leave
neither an image nor a map. Passing builds must agree byte for byte on
the image, map and runtime trace within each target.

## Storage and limits

No capacities change. The root frame's existing slots `13..15`
(`1721029..1721031`) stage the first fixed-width store, and the root's
unused operand row stages a fallback copy in slots `0..2`
(`1942000..1942002`) and a second fixed-width store in slots `3..5`
(`1942003..1942005`), leaving slot `15` (`1942015`) free. Each header
clears the staging slots, including after errors or ordering restarts.

When a body publishes two fixed-width stores in its existing three-word
summary row (`1950800..1999951`), words 0 and 2 each pack a kind byte
(with bit 6 = 64 set on word 0, tags `65..68`), a five-bit value
parameter (0..16), a 26-bit slice length and a 25-bit slice base (or
length 0 and a one-based slice parameter). Word 1 packs both
destinations in separate 32-bit lanes (25-bit addend and five-bit
parameter number). Existing formats for pairs (tag 0), single stores
(tags 1..4), copies (tag 5), returned enum slices (tag 128) and reserved
tag 129 are unchanged.

Only the first two eligible straight-line fixed-width stores are
published. Parameter pairs take priority, followed by fixed-width stores
(single or double), then fallback copies and returned enum slices.
Third stores, conditional writes, unknown operands, wrapped addresses
beyond the supported `wrap_add(formal, literal)` form and dynamic
aliasing can still escape this check.
