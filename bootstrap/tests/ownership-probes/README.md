# Can a live borrow observe a write?

At `ee4b705d`, **strict checking rejects all 46 observed mutations**
and all four required alias conflicts. All 37 stable controls pass.
The same 87 programs ran on Linux x64, Linux ARM64 under QEMU and
an Apple silicon Mac. Ordinary mode still permits the writes.

The seven mutations that passed at `ce202e53` now report
`write overlaps borrowed slice`. Byte offsets refer to the standalone
programs printed by `--emit`.

| Probe | Strict diagnostic | Why the bytes change in ordinary mode |
| --- | --- | --- |
| `transfer.capture-1` | `capture_end` at 561 | Committing [cell 1](../capture-loans/) replaces bytes 14 and 15 with zeros. |
| `transfer.capture-2` | `capture_end` at 561 | [Cell 2](../capture-edge/) replaces bytes 16 and 17 with `!` and zero. |
| `indirect.deferred-15` | `run` at 612 | The [first handler](../deferred-loans/) writes to byte 15 when the plan runs. |
| `payload.record-15` | `poke` at 640 | A [record field](../record-positions/) supplies the destination. |
| `payload.enum-15` | `poke` at 754 | A [pure wrapper](../wrapped-loans/) returns a slice in an enum. |
| `payload.guard-15` | `poke` at 655 | The [guard](../guard-loans/) writes to the position in its enum payload. |
| `slice.result-overlap` | `edit` at 738 | A [result carries a separate descriptor](../pair-spans/) for the same bytes. |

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
"$suite" --exact
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both --exact --verbose
```

On Apple silicon the runner uses the checked-in `oil-macos-arm64`
compiler and executes each Mach-O directly. Use `"$suite" --exact --verbose`.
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

All three hosts agreed on 87 ordinary executions, 37 strict executions
and 50 strict rejections. The ordinary Linux images for each target
matched those from `ce202e53` byte for byte.

| Operation | Strict accepted, changed | Strict accepted, stable | Strict rejected, changed in ordinary mode |
| --- | ---: | ---: | ---: |
| Packed byte, word, cell, copy and removal | 0 | 9 | 16 |
| Packed and cell stdin, text to cells, stdout capture | 0 | 4 | 8 |
| Hidden and forwarded writes, deferred handler, fold and unselected array element | 0 | 6 | 6 |
| Slice or offset via result, record, enum, option and match guard | 0 | 6 | 6 |
| Same call with numeric offset, cell, mutable slice or effectful argument, including both slice argument orders | 0 | 5 | 9 |
| Local and result-carried writers, including a subslice alias | 0 | 3 | 5 |
| Argument evaluation before a parameter loan, local initializer and ended loan | 0 | 4 | 0 |
| **Total** | **0** | **37** | **50** |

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
a change that makes its write harmless fails verification. The integrated
run uses `--exact`. It also combines the seven cases into a single project
with private helpers and checks `--all` in both file orders. Ordinary
mode must be clean and strict mode must identify every file and byte.

These are bounded witnesses. Two equal samples cannot exclude a write
that restores the original bytes. The suite does not cover arbitrary
callees, all workspace writers or arena lifetimes.
The [chain probes](../helper-chains/) separately cover several stores
in one helper, forwarded offsets and variable-length transfers. The
[capture boundary suite](../capture-edge/) also probes dynamic lengths,
conditional writes and captures that span functions.
