# Can a live borrow observe a write?

At `0d56f999`, both Linux compilers accepted **46 programs under
`--strict-borrows` that changed bytes seen through a live borrow**.
41 used a workspace operation and five wrote through a separately
created slice. The [strict rules](../exclusive/) track descriptor origins.
A fresh descriptor or a numeric address can refer to the same storage.

**Keep writes outside the borrowing block** when the reader needs stable
bytes. For example, finish the block that borrows `packed_slice(14, 4)`
before calling a helper that writes cell 2. If the write must run during
the loan, reserve a disjoint destination including the full write width.
Cell 2 covers bytes `[16, 24)` and changes the last two bytes of this view.
Cell 3 covers `[24, 32)` and is clear of this view. When the destination
is unknown, take an [immutable snapshot](../../lib/snapshot/) with
separate scratch cells before reuse.

## Reproduce

Run from the repository root on Linux x64 or ARM64 with Bash and Python 3.

```sh
suite=bootstrap/tests/ownership-probes/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both --verbose
```

On ARM64 use `QEMU_X86_64` instead. The [runner](verify.py) builds fresh
compilers from [oil.oil](../../oil.oil) with the native seed. To reuse
staged compilers, pass a directory containing `oil-linux-x64` and
`oil-linux-arm64`. The default run uses the native host and any
configured emulator. `--both` requires both compiler hosts and their
respective target programs. `--verbose` prints case names, observations
and any rejection. This extracts and runs one standalone example on Linux x64.

```sh
(
  set -eu
  out=$(mktemp -d)
  oil=bootstrap/seeds/oil-linux-x64
  bootstrap/tests/ownership-probes/verify.sh --emit call.cell-2 > "$out/case.oil"
  "$oil" check --json --strict-borrows --must-use "$out/case.oil"
  "$oil" build --strict-borrows --must-use "$out/case.oil" -o "$out/example"
  "$out/example"
)
```

The binary output `OPQROP1212345678` consists of the original four bytes
`OPQR`, the same loan reading `OP12`, and the eight bytes `12345678` read
back from the destination. The corresponding `call.cell-3` control reads
`OPQR` twice and still writes all eight bytes. For extracted stdin cases
supply hex `00 ff` for `transfer.read-*` or one `!` for `transfer.cells-*`.

## Evidence per host

The native x64 and emulated ARM64 stages agreed on all 87 ordinary
executions, the 83 strict executions and the four strict rejections.
The checked-in Linux seeds gave the same results.

| Operation | Strict accepted, changed | Strict accepted, stable | Strict rejected, changed in ordinary mode |
| --- | ---: | ---: | ---: |
| Packed byte, word, cell, copy and removal | 16 | 9 | 0 |
| Packed and cell stdin, text to cells, stdout capture | 8 | 4 | 0 |
| Hidden and forwarded writes, deferred handler, fold and unselected array element | 6 | 6 | 0 |
| Slice or offset via result, record, enum, option and match guard | 6 | 6 | 0 |
| Same call with numeric offset, cell, mutable slice or effectful argument, including both slice argument orders | 7 | 5 | 2 |
| Local and result-carried writers, including a subslice alias | 3 | 3 | 2 |
| Argument evaluation before a parameter loan, local initializer and ended loan | 0 | 4 | 0 |
| **Total** | **46** | **37** | **4** |

* A word at offset 7 changes just the first loan byte to `8`. A word at
  6 ends exactly at the start of the loan. Copying *from* the loan to
  offset 18 is also stable. The two overlapping copies exercise both
  move directions. Removal checks only the specified compacted prefix.
* In `call.argument-first`, evaluating `see(buf, poke(15))` changes an
  enclosing local loan from `OPQR` to `O!QR`. In `timing.argument-first`
  the only loan is the parameter of `see`. Argument evaluation finishes
  before that loan begins, so both samples are `O!QR`. Reversing the
  arguments gives the same distinction.
* Strict checking rejects passing `buf` as both borrowed and mutable
  arguments, writing through its subslice and passing it in a result to
  an [aliasing parameter pair](../borrow-conflicts/). Substituting a new
  `packed_slice(14, 4)` for the mutable argument permits the change.

## What the suite requires

The [generator](programs.py) emits one program per case. It initializes
48 bytes and uses a separate 256-byte removal table where needed. Python
patches a copy of the initial bytes at the destination and predicts the
two four-byte samples and destination readback. Oil takes both samples
through `slice_get` on the same live loan. Exact stdout, empty stderr and
exit status zero are required. Every process has a timeout.

Every ordinary program must check, build and run. Checks with and without
`--must-use` must agree in each borrow mode. Every strict acceptance must
also build and reproduce the complete trace. A strict rejection must
agree between JSON check and plain build, exit 2 and leave no executable.

* `stable` controls must pass. `tracked` conflicts require the existing
  diagnostic at the marked call.
* A changed ordinary trace outside those controls is a **capability
  probe**. An accepted mutation is reported as `gap`. A borrow, loan,
  alias or overlap diagnostic at a marked operation or call counts as
  `protected`. Either outcome passes by default. Unrelated errors fail.
  Use `--exact` to fail on any remaining gap. No gap count is pinned.

These are bounded witnesses. Two equal samples cannot exclude a write
that restores the original bytes. The suite does not cover arbitrary
callees, all workspace writers, arena lifetimes or other platforms.
A future byte check could start with half-open write ranges for known
addresses, then propagate possible destinations through helpers. Account
for argument evaluation, deferred execution and cell widths. Keep unknown
destinations explicit until disjointness can be established.
