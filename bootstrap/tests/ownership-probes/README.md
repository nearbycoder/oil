# Can a live borrow observe a write?

With the `23f4159c` seeds, **seven of 46 mutations still pass strict
checking** on Linux x64 and ARM64 under QEMU. The [helper checks](../helper-loans/)
catch 15 more mutations than the direct checks alone. Captured output,
a deferred write and some payloads can still change live bytes. All 37
stable controls pass and all four required alias conflicts fail.

At `4dc90aff`, both Linux compilers accepted **22 programs under
`--strict-borrows` that changed bytes seen through a live borrow**.
The [local byte range checks](../strict-spans/) caught 24 more than
at `0d56f999`, which allowed 46 such writes. A fresh descriptor or a
numeric address can still refer to borrowed storage through a helper.

**Keep writes outside the borrowing block** when the reader needs stable
bytes. For example, finish the block that borrows `packed_slice(14, 4)`
before calling a helper that writes cell 2. If the write must run during
the loan, reserve a disjoint destination including the full write width.
Cell 2 covers bytes `[16, 24)` and changes the last two bytes of this view.
Cell 3 covers `[24, 32)` and is clear of this view. When the destination
is unknown, take an [immutable snapshot](../../lib/snapshot/) with
separate scratch cells before reuse.

## Reproduce

Run from the repository root with Bash and Python 3.

```sh
suite=bootstrap/tests/ownership-probes/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both --verbose
```

On Apple silicon the runner uses the checked-in `oil-macos-arm64`
compiler and executes each Mach-O directly. Use `"$suite" --verbose`.
On Linux ARM64 use `QEMU_X86_64` for the second host. On Linux the
[runner](verify.py) builds fresh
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
  trap 'rm -rf "$out"' EXIT
  oil=bootstrap/seeds/oil-linux-x64
  bootstrap/tests/ownership-probes/verify.sh --emit call.cell-2 > "$out/case.oil"
  "$oil" build --must-use "$out/case.oil" -o "$out/example"
  "$out/example"
  printf '\n'
  if "$oil" check --json --strict-borrows --must-use "$out/case.oil"; then
    exit 1
  else
    test "$?" -eq 2
  fi
)
```

The binary output `OPQROP1212345678` consists of the original four bytes
`OPQR`, the same loan reading `OP12`, and the eight bytes `12345678` read
back from the destination. Strict checking reports
`write overlaps borrowed slice` at the call. The corresponding `call.cell-3` control reads
`OPQR` twice and still writes all eight bytes. For extracted stdin cases
supply hex `00 ff` for `transfer.read-*` or one `!` for `transfer.cells-*`.

## Evidence per host

The native x64 and emulated ARM64 stages agreed on all 87 ordinary
executions, 44 strict executions and 43 strict rejections at `23f4159c`.

| Operation | Strict accepted, changed | Strict accepted, stable | Strict rejected, changed in ordinary mode |
| --- | ---: | ---: | ---: |
| Packed byte, word, cell, copy and removal | 0 | 9 | 16 |
| Packed and cell stdin, text to cells, stdout capture | 2 | 4 | 6 |
| Hidden and forwarded writes, deferred handler, fold and unselected array element | 1 | 6 | 5 |
| Slice or offset via result, record, enum, option and match guard | 3 | 6 | 3 |
| Same call with numeric offset, cell, mutable slice or effectful argument, including both slice argument orders | 0 | 5 | 9 |
| Local and result-carried writers, including a subslice alias | 1 | 3 | 4 |
| Argument evaluation before a parameter loan, local initializer and ended loan | 0 | 4 | 0 |
| **Total** | **7** | **37** | **43** |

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
  an [aliasing parameter pair](../borrow-conflicts/). A fresh slice for
  the mutable argument can still point to the same bytes. Strict checking
  catches both argument orders in these fixed-width helpers.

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
  Use `--exact` to fail on any remaining gap.

The runner requires at least 46 mutation probes, 37 stable controls
and four required alias conflicts. All seven gaps observed at `ce202e53`
must still reproduce a mutation in ordinary mode. A deleted case or
a change that makes its write harmless fails verification.

These are bounded witnesses. Two equal samples cannot exclude a write
that restores the original bytes. The suite does not cover arbitrary
callees, all workspace writers or arena lifetimes.
The [chain probes](../helper-chains/) separately cover several stores
in one helper, forwarded offsets and variable-length transfers.
