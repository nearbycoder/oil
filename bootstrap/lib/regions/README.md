# Scoped byte regions

Use [regions.oil](regions.oil) to lend a helper part of a mutable buffer,
hand off ownership or reuse storage without reviving old handles. The
library checks lifetimes at runtime and returns errors as values.

Build the [streaming ASCII converter](upper.oil) from the repository root
on Linux x64. Choose `oil-linux-arm64` on ARM64.

```bash
set -e
d=$(mktemp -d)
oil=bootstrap/seeds/oil-linux-x64
inputs=(--must-use --strict-borrows bootstrap/lib/regions/{regions,upper}.oil)
"$oil" check --json --all "${inputs[@]}"
"$oil" build "${inputs[@]}" -o "$d/upper"
printf 'Oil 123\n' | "$d/upper"
```

This prints `OIL 123`. Each chunk gets a fresh owner. The converter
borrows just the bytes received, leaving all non-ASCII bytes unchanged.
It releases the loan before writing from the owner. On a read or write
failure it releases the owner and exits with the Linux errno.

## Storage and access

All positions and lengths count **packed bytes**. The pure
`region_capacity()` returns 33,551,352. Reserve the final 385 workspace
**cells** (4,193,919 through 4,194,303) exclusively for the directory
from program startup. Leave them zero initially and intact between
calls. The rest of the workspace can be shared with other libraries
if their reservations stay outside every live region.

* `region_open(base, size)` checks a positive span within
  `[0, region_capacity())`, rejects overlap with any live reservation,
  zeroes the span and returns an owner key. Adjacent and unaligned
  regions are allowed. Up to 64 owners can be live. Finish them in
  any order.
* `region_borrow(owner, at, count)` returns an exclusive loan over a
  subrange. All accesses through the owner are suspended until the
  loan ends. Its full reservation remains protected. Loans cannot be
  transferred, reset or borrowed again.
* `region_transfer(owner)` preserves all bytes and issues a new owner
  key. `region_reset(owner)` also issues a new key and zeroes the bytes.
  Both invalidate every copy of the previous key on success.
* `region_finish(key, body)` consumes the active key and returns the
  supplied `result` unchanged, even on failure. Finishing a loan
  restores access through the owner. Finishing an owner releases its
  reservation without erasing the bytes. A stale or suspended key
  gives a release error even if the body also failed. Changes made
  before a body error persist.

Cleanup is explicit. After acquisition, pass the complete operation
result to `region_finish`. Applying `try` to the operation first would
skip cleanup on failure. A returned loan key is already stale after
that call. A process exit or trap skips cleanup.

```oil
fn read_field(owner: u64, offset: u64) -> result needs { native } {
    match region_borrow(owner, offset, 4) {
        ok(field) { region_finish(field, region_get32_le(field, 0)) }
        err(code) { err(code) }
    }
}
```

Handles are ordinary `u64` values. Copying a current key shares access
until a transfer, reset or release. Treat keys as opaque. Use one caller
at a time and keep the underscore helpers private. Forging keys or using
raw workspace operations can bypass these checks.

## Operations

Every operation below takes an active owner or loan and returns a
`result`. All functions except `region_capacity` require `native`.
Offsets are relative to the current view. Empty spans may start at its
end. Invalid spans fail before copying, storing or doing I/O.

| Call | Success |
| --- | --- |
| `region_len(key)` | Size in bytes |
| `region_get(key, at)`, `region_put(key, at, byte)` | Byte read or stored, 0 through 255 |
| `region_get32_le(key, at)`, `region_put32_le(key, at, value)` | Unsigned little-endian 32-bit value read or stored at any alignment |
| `region_copy(dest, at, source, start, count)` | Bytes copied, including overlapping spans within one view |
| `region_read(key, at, count)` | One possibly short read, zero at EOF. Requires positive count and `stdin` |
| `region_write(key, at, count)` | Count after all bytes are written. Requires `stdout`. An I/O failure may have emitted a prefix |

| Error | Meaning |
| --- | --- |
| 1 | Operation requires an owner |
| 16 | Reservation overlaps a live region or owner has an active loan |
| 22 | Invalid reservation or zero read count |
| 28 | All 64 slots occupied |
| 34 | Span or stored value out of range |
| 75 | Generation budget exhausted |
| 116 | Stale or invalid key |

I/O also propagates Linux errno values. Each successful open, loan,
transfer or reset consumes one of 2⁵⁷ − 1 generations. The low six key
bits select a directory slot. Generation exhaustion leaves current keys
and data intact. Finishing keys still works.

Run `bootstrap/lib/regions/verify.sh` from the repository root. It checks
caller diagnostics, builds both Linux targets with `--must-use` and
`--strict-borrows`, and runs the host tests and example, including
closed descriptors and a write to `/dev/full`. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the other seed
and compare both compilers' output for each target.
