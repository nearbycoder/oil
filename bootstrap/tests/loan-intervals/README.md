# Which workspace bytes can a live loan see change?

With the `4dc90aff` seeds, [strict checking](../strict-spans/) and
[oloan](../../tools/oloan/) both identified all 2,588 writes that
changed a live loan and cleared all 4,182 disjoint controls. At
`ab4b7f42`, both Linux compilers accepted all 2,588 mutations even
with `--strict-borrows`. The compiler now compares exact local byte
ranges. Unknown addresses and writes through helpers can still escape
this check. Keep the whole destination outside the loan or end the
borrowing block before writing.

## Run

From the repository root on Linux with Bash and Python 3, run the native
suite or require both Linux targets. On ARM64 use `QEMU_X86_64` for x64.

```sh
suite=bootstrap/tests/loan-intervals/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
"$suite" --exact
```

The [runner](verify.py) builds fresh compilers from [oil.oil](../../oil.oil)
with the native seed. An optional directory argument such as
`bootstrap/seeds` selects existing `oil-linux-x64` and `oil-linux-arm64`
executables. Each compiler builds its own copy of `oloan` and its own
programs. The default run includes the other target when its emulator
is configured. Use `--verbose` for per-case strict decisions and samples.

**Only `--exact` fails on an accepted mutation under strict checking.**
No particular mutation must be accepted. In either mode a protection must
cite the overlapping write with a borrow, loan, alias or overlap diagnostic.
JSON checks with and without `--must-use` must agree. A rejected build must
exit 2 at the first diagnostic and leave no executable. The runner removes
diagnosed functions and rechecks the remainder, including functions beyond
the 32-diagnostic limit. Every disjoint control must pass in both modes.

## One byte at the workspace limit

```sh
(
  set -eu
  out=$(mktemp -d)
  oil=bootstrap/seeds/oil-linux-x64
  bootstrap/tests/loan-intervals/verify.sh --emit slice_put_33554431_1_33554428_4_3 > "$out/test.oil"
  "$oil" check --json --must-use --strict-borrows "$out/test.oil" && exit 1
  test "$?" -eq 2
  "$oil" build --must-use "$out/test.oil" -o "$out/test"
  "$out/test"
)
```

The strict check reports `write overlaps borrowed slice`. The ordinary
x64 build prints `X!ABCDEFGHIJKLMNOPQRSTUVW!`. The first two bytes
are the one-byte loan before and after the store. The remaining bytes
show the final 24-byte frame. Change the last index from 3 to 2 to get
`XXABCDEFGHIJKLMNOPQRSTUV!X`. The writer's descriptor still overlaps the
loan, but the selected byte is outside it.

Names give the operation, loan offset, loan length and destination
(`put_cell` uses a cell index), then the transfer or slice length and
the slice index where applicable. For extracted `packed_read` cases, feed
the requested number of consecutive bytes starting at decimal 33.

## Evidence per target

Native x64 and emulated ARM64 agreed on the compiler decisions and the
exact output of every ordinary and strict execution.

| Operation | Changed and flagged | Unchanged and clear |
| --- | ---: | ---: |
| `packed_set` | 60 | 120 |
| `packed_copy` | 210 | 465 |
| `packed_read` | 210 | 240 |
| `packed_remove` | 60 | 465 |
| `slice_put` through a fresh `packed_slice` | 312 | 588 |
| `packed_put_word` | 1,496 | 1,938 |
| `put_cell` | 240 | 366 |
| **Total** | **2,588** | **4,182** |

The [generator](programs.py) pairs every half-open loan with every writer
interval in each of three four-byte windows starting at 0, 6 and 33,554,428.
This includes empty intervals at every boundary, including 33,554,432.
Reads need positive capacity. Each slice writer tries every valid index.
Removal drops the first byte of each nonempty input. Cases that would
sample the unspecified tail byte are omitted, and readback skips that byte.
For words and cells, loans of length 0, 1, 7, 8, 9 and 24 slide over the
first and last 24 bytes. Every eight-byte store position is tested, with
each aligned address also written as a cell.

Python enumerates destination bytes and independently patches the frame.
Oil reads every byte via `slice_get` on the same literal `packed_slice`
loan before and after the write. Accepted builds must return the expected
store value or transfer count and reproduce both samples and the frame
with a clean exit and empty stderr. Only unequal
runtime samples count as mutations. The tool must match the exact write
sites, first arguments and loan bindings with `packed-overlap` evidence,
zero unknowns and the correct exit status.

This is bounded evidence for literal addresses and successful operations.
It excludes short reads, invalid spans, hidden writes and arena lifetimes.
See [ownership probes](../ownership-probes/) for writes through helpers,
other descriptor forms and loan timing.
