# Checking `capture_end` borrow boundaries

With `--strict-borrows`, the [Linux compiler](../../oil.oil) tracks exact
local `capture_begin` / `capture_end` commits against active workspace
loans and reports `write overlaps borrowed slice` at `capture_end` when
the committed cell span `[8 * dest, 8 * (dest + len))` intersects a live
borrowed slice.

This suite independently tests first-byte and last-byte overlaps,
zero-gap adjacent controls, written lengths versus storage capacity,
capture lifecycle transitions, diagnostic recovery, and real analysis
limits on both Linux x64 and Linux ARM64.

## Oracle and coverage

Each witness initializes its workspace window to uppercase ASCII
(`A`..`Z`) and writes non-uppercase captured bytes. Because `capture_end`
commits each captured byte `b` as an 8-byte little-endian cell
`[b, 0, 0, 0, 0, 0, 0, 0]`, every byte inside the committed cell range
changes in memory. Ordinary execution samples the borrowed slice before
and after `capture_end` and dumps the window; the Python oracle derives
both samples independently from absolute workspace addresses and asserts
that `before != after` matches exact byte-range overlap.

* **Exact byte boundaries (`edge.*`)**: Cell-straddling `[14, 18)`
  controls, exact 1-byte first overlap (`[15, 19)` hit at byte 15 by
  cell 1 or cells `0..2`), exact 1-byte last overlap (`[13, 17)` hit at
  byte 16 by cell 2), wide spanning `[15, 25)`, zero-gap adjacent
  controls around cell-aligned `[16, 24)` and single-byte edges
  `[16, 17)` / `[23, 24)`, empty loan `[16, 16)`, workspace start
  `[0, 1)`, and the 32 MiB workspace end `[33554431, 33554432)` (cell
  `4,194,303`) including capacity overflow and invalid storage bounds.
* **Written length vs storage capacity (`length.*`)**: A 4-cell capture
  at cell 0 (`[0, 32)`) strictly encloses the loan at cell 2
  (`[16, 24)`). Zero-byte and 1–2 byte commits stay adjacent and pass;
  3–4 byte commits reject at `capture_end`; 5-byte writes overflow
  (`err(27)`), commit nothing, and pass. Covers `write`/`print` strings,
  newlines, UTF-8 (`"λ"`), known-length `bytes` locals, `emit_byte`
  (including dynamic byte values), unsigned and signed decimal widths
  (including `-9`/`-10`, `-9223372036854775808`, and
  `print(18446744073709551615)`), `packed_write` (valid and invalid),
  `write_cells`, `write_error` on stderr, and runtime-variable lengths
  whose storage or runtime write stays disjoint.
* **Lifecycle and state transitions (`state.*`)**: `capture_begin` and
  writes before `borrow`, loans ended before `capture_end`, nested
  `capture_begin` (`err(16)`) while active and after overflow, invalid
  `capture_begin` (`err(22)`) leaving idle state, sequential captures
  resetting on unconditional `capture_end` (including after overflow),
  conditional `capture_end`, helpers with `capture_begin` dependencies
  preventing false positives, two simultaneous live loans, subslices,
  generic record fields, eager call arguments, grouped `(capture_end())`,
  `match capture_end()`, and unconditional exits (`process_exit(0)` and
  out-of-range `write_cells(0, 4097)`) before `capture_end`.
* **Ownership capture probes and recovery**: Directly verifies
  `transfer.capture-1` and `transfer.capture-2` from
  [ownership-probes](../ownership-probes/) reject at `capture_end` (byte
  561) with `write overlaps borrowed slice`, while `transfer.capture-3`
  remains stable. Also checks that a failed function body or missing
  effect on `capture_begin` / `capture_end` does not leak capture state
  into subsequent functions.

Every check verifies strict diagnostics agree with and without
`--must-use`. Rejected builds must exit 2 with exact
`write overlaps borrowed slice <byte>` on stderr and leave neither an
executable nor a `.map` file. Passing builds must agree byte for byte on
both the executable and `.map` between ordinary and strict modes.

## Reproduce

Run from the repository root with Bash and Python 3. Without a directory
argument, the [runner](verify.py) builds fresh compilers from
`bootstrap/oil.oil` using the native seed. Passing a directory selects
staged compilers named `oil-linux-x64` and `oil-linux-arm64`. Set
`QEMU_X86_64` on ARM64 for the other host.

```sh
suite=bootstrap/tests/capture-edge/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both /path/to/staged-compilers
"$suite" --emit edge.first1-hit-single
```

## The twelve additional cases

The [integrated verifier](../../../scripts/verify.sh) requires `--exact`.
On Linux x64, QEMU ARM64 and Apple silicon the `08aa53d3` seeds reject
all twelve `limit.*` cases at their marked sites. Ordinary executions
still produce the changed bytes. The suite also preserves 45 prior
rejections and 55 stable controls. It rechecks three programs from
the ownership suite separately.

| Cases | How the checker finds the write |
| --- | --- |
| `var-bytes`, `var-int`, `var-packed-write`, `var-dest`, `var-cap` | [Known workspace bytes](../capture-values/) select a length, destination or capacity. |
| `if-cond-end`, `branch-write`, `loop-write` | [Control flow](../capture-flow/) determines an eager end, an arm's output or a fixed trip count. |
| `helper-write`, `deferred-write` | A [known stdout count](../capture-output/) reaches the local commit through a direct call or a single-handler plan. |
| `helper-capture`, `borrow-param-capture` | The [helper's own commit](../capture-helpers/) reaches a live loan or borrowed argument at the caller. |

These checks are bounded. The compiler remembers three recent byte stores
and one eligible initialization loop. An unknown branch can cause a
conservative rejection. If the longer arm overflows later, the shorter
arm's commit may escape detection. Variable or interrupted loops, unknown
lengths, later helper commits and multi-step plans can also lose information.
