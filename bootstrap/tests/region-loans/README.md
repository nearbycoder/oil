# Raw slice loans across region operations

Run from the repository root on Linux with Bash and Python 3.

```sh
bootstrap/tests/region-loans/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/region-loans/verify.sh --both
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/region-loans/verify.sh /path/to/staged-compilers --both
```

On ARM64 set `QEMU_X86_64` for the other host. By default the runner builds
each compiler from [oil.oil](../../oil.oil) with the native seed. An
optional directory supplies `oil-linux-x64` and `oil-linux-arm64`.
Each host checks, builds and executes its own target.

## What changes

In the [minimal repro](../ownership-model/repros/region-reset-helper.oil),
`region_open(12,8)` reserves bytes 12 through 19. A raw loan covers byte 14.
Ordinary execution prints 65 and then 0. With `--strict-borrows` or
`--checked` the call to `wipe(owner)` reports
`write overlaps borrowed slice`. Resetting a disjoint owner or transferring
the same owner leaves that byte unchanged.

The compiler tracks a successful key's byte range through immutable
bindings, result payloads, `try`, matching arms and helper returns.
A direct exit in a match arm cannot supply the returned key. A handler
that returns a scalar on failure can lose the proof. Calls substitute
arguments for formal keys, offsets and lengths. Deferred writes are
checked at `run`. Later handlers receive an unknown input.

* Open and reset can zero the full owner. Transfer, borrow and finish
  update the reserved directory. A loan key addresses its subrange.
* Byte and little-endian writes cover one and four bytes. Copies check
  the destination. Reads reserve their requested output span. Empty
  writes and known invalid destination ranges do not change the payload.
* A dynamic offset can still be disjoint when the entire owner is
  disjoint. For an unresolved region write that may overlap a live loan,
  `--checked` reports `cannot prove region write disjoint from borrowed slice`.
  Compatibility mode can accept the same unresolved operation.

The [runner](verify.py) includes every region case from the
[ownership model](../ownership-model/), the standalone repro, helper and
parameter loans, dynamic bounds, capacity and diagnostic recovery.
It compares ordinary output with the expected trace and checks accepted
images and maps byte for byte. Rejections must identify the marked call
in the correct file, exit 2 and leave neither file.

## Contract and bounds

The summaries apply to resolved declarations in the reviewed
[regions library](../../lib/regions/regions.oil). The compiler checks
the contiguous 1,894-token implementation, including its private
machinery, using a 64-bit FNV-1a fingerprint of each token's length and
bytes in order. Path, spacing and comments can vary. Changes to the
implementation fall back to ordinary native write analysis. Review
the contracts and refresh the fingerprint together on library changes.
The fingerprint detects version changes. It offers no authentication guarantee.

The library still checks generations, suspension, allocator failures
and release at runtime. A write can be conservatively rejected even
when a runtime error would prevent it. The analysis assumes intact
directory metadata and opaque keys. It does not prove general ownership
of arbitrary integers, callbacks or record fields.

The compiler uses cells 1598600–1598607 for state, 1598620–1598683
for local key facts and 1598700–1599211 for 32 continuation rows of
16 operands. Deeper calls lose operand precision. Cells 1599212–1599979
hold 256 triples shared by summary headers and effects. A header stores
the resolved function descriptor, end cursor and returned key. Each
effect stores a key, offset and count. A rejected or restarted body
does not publish its tentative entries. When the table fills, a missing
write propagates through the [checked helper fallback](../helper-lifetimes/).
