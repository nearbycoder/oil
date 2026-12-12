# Checking guarded enum scalar payloads

With `--strict-borrows`, the [Linux compiler](../../oil.oil) tracks an exact
`u64` payload through an enum value into guarded `match` arms, including
direct stores and helper calls evaluated inside a guard or its arm body.
Ordinary mode and integer range proofs are unchanged.

In [ownership-probes](../ownership-probes/), the guarded payload probe binds
an enum variant holding a byte offset and invokes a write helper inside the
guard while a four-byte slice over `[14, 18)` is borrowed:

| Probe | Payload | Ordinary samples | Strict result |
| --- | --- | --- | --- |
| `payload.guard-15` | `15` | `OPQR` → `O!QR` | Reject at `poke`, byte 655 |
| `payload.guard-18` | `18` | `OPQR` → `OPQR` | Pass |

The rejection reports `write overlaps borrowed slice` at byte 655 of the
standalone program.

## Reproduce

Run from the repository root with Bash and Python 3. The [runner](verify.py)
builds fresh compilers from source with the native seed. An optional
directory argument selects staged compilers named `oil-linux-x64` and
`oil-linux-arm64`. On ARM64 set `QEMU_X86_64` for the other host.

```sh
suite=bootstrap/tests/guard-loans/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
"$suite" /path/to/staged-compilers --both
```

On each host the suite verifies:

* Both `payload.guard-15` and `payload.guard-18` from
  [ownership-probes](../ownership-probes/programs.py).
* Exact boundary offsets (`13`, `14`, `17`, `18`) with reversed variant order
  (`Store` as the eighth tag), reversed operand order, failed guards that
  still execute a write, interleaved arms, fallthrough after failed or
  unknown guards, nested matches, guarded bodies, direct `packed_set`,
  `result` unwrapping, agreeing vs disagreeing branches, reused local slots,
  slot 63, prior unconditional arms, and out-of-range comparison operands.
* Unreachable and skipped writes: non-matching variants (`u64`, `bool`,
  `slice`, `bytes`), `false` guard bodies, already-selected tags via `true`
  or exact comparisons in both operand orders (`==`, `!=`, `<=`, `>=`, `<`,
  `>`), negated comparisons, short-circuit `&&`/`||`, inner `if`, and writes
  before or after the borrow scope.
* Preserved ordinary diagnostics in both ordinary and strict modes: shadowed
  guard bindings (`shadowed binding`) and unnarrowed integer range checks
  (`possible division by zero`).

The [shared checks](../helper-loans/verify.py) require exact diagnostic
offsets with and without `--must-use`. A rejected build must exit 2 without
creating an image or map. Passing builds must agree byte for byte on the
image, map, and executed trace on each target.

## Storage and limits

No new workspace layout is added. A `u64` variant payload stores
`position_fact()` in the low bits of the enum loan fact while keeping the
one-based variant tag in the top six bits. `variant_match` keeps the enum
subject in word 2 of its own continuation's existing `call_loans()` row so
failed or unknown guards preserve the immutable scalar payload independently
of the arm result selector in word 1. A known-true guard clears that subject
for subsequent arms of the same tag; a statically skipped path (`&&`, `||`,
`if`, or a known-false guard body) withholds the scalar loan fact while still
checking syntax, effects, and ordinary range proofs.

Unknown positions and clamped positions above `33554432` stay inconclusive
for guard comparisons. Dynamic offsets, opaque helper returns, disagreeing
branch payloads, and non-trivial arithmetic in guards can still escape this
check.
