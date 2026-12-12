# Checking scalar positions through immutable records

With `--strict-borrows`, the [Linux compiler](../../oil.oil) preserves
exact unsigned workspace positions stored in fields of immutable concrete
and generic records. In `payload.record-15` from the
[ownership probes](../ownership-probes/), constructing `Item(data: buf, pos: 15)` and
projecting `item.pos` into `poke(item.pos)` while a loan covers bytes
`[14, 18)` mutates the borrowed view from `OPQR` to `O!QR` in ordinary
mode. Strict checking now rejects that write at `poke`, byte 640, while
keeping the adjacent control `payload.record-18` (`OPQR` -> `OPQR`)
accepted.

## What the compiler tracks

* An exact `u64` position is encoded as `position + 1` in the strict loan
  fact (`0` means unknown, `33554434` marks a known out-of-bounds value).
  Zero is therefore distinct from unknown, and ordinary integer range
  proofs (`cell(17)`, `cell(18)` and `field_bounds`) stay unchanged.
* Record constructors (positional, labeled in any order, and nested),
  record updates (`Row(pos: ..., ..base)`), immutable `let` bindings,
  scalar copies, and `if` / `match` branch joins carry per-field facts for
  both concrete and generic records alongside existing slice origins and
  spans.
* Updating one field keeps retained fields and leaves the original record
  binding intact. Joining branches keeps a field position only when a
  selected arm is known or both arms agree on that field independently.
* Slot reuse, opaque return values, unknown replacements and changing
  folds clear or drop the strict position fact so stale values cannot
  leak across scopes.

## Bounded storage and limits

No new compiler workspace tables or layout ranges are added. Immutable
record bindings reuse the existing 64-pair field loan table at
`549536..549663` (indexed by logical field order, since every admitted
record field occupies at least one local slot), local scalar and record
facts reuse `1719744..1719807`, and expression/join staging reuses
`1718794` and the current frame's `argument_origins()` row.

This analysis stays within local straight-line and branch-joined record
values. Records returned from opaque calls, carried inside enum/result
payloads, modified across changing folds, or transformed by non-constant
arithmetic lose their field positions and remain conservative.

## Reproduce

Run from the repository root with Bash and Python 3. An optional
directory argument selects staged compilers named `oil-linux-x64` and
`oil-linux-arm64`; otherwise the [runner](verify.py) builds fresh
compilers from source with the native seed. Set `QEMU_AARCH64` on x64
(or `QEMU_X86_64` on ARM64) for `--both`.

```sh
suite=bootstrap/tests/record-positions/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
"$suite" /path/to/staged-compilers --both
```

On each host the runner verifies:

* `payload.record-15` (rejected at byte 640 with `write overlaps borrowed
  slice`) and `payload.record-18` (stable control), plus 34 focused
  concrete and generic record probes covering temporary/nested/labeled
  constructors, copies, updates (override, retained, old value, opaque
  base, generic slice+position swaps), slot reuse, `if`/`match`/enum-match
  joins, loan bounds from fields, and 8-byte `packed_put_word` boundaries.
* Four boundary traces using an 8-field record at the final 64-slot limit
  across positions `0`/`1` and `33554431`/`33554430`.
* Exact scope (`shadowed binding`) and range (`possible division by zero`)
  diagnostics in both ordinary and strict modes.
* For every probe, ordinary execution matches the predicted byte trace,
  strict rejections exit 2 with exact stderr and no image/map output, and
  passing builds produce byte-identical images, maps and traces across
  ordinary and strict modes.
