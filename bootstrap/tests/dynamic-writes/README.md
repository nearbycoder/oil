# Dynamic writes to borrowed workspace bytes

The Linux compiler tracks the destination of `packed_copy`, `packed_read`,
`packed_remove` and `bytes_to_cells`. A read reserves the requested output
even if stdin supplies fewer bytes. A removal reserves the input window
that can be compacted. A copy can read from the loan. For text, the full
capacity must fit, but only the decoded bytes occupy cells, eight workspace
bytes per cell.

For example, a loan covers bytes 14 through 17. A copy starts at byte 12
and uses a length `n` read from stdin and masked with 7.

| Request | `--strict-borrows` | `--checked` |
| --- | --- | --- |
| Copy `n` bytes to 12 | Pass | Refuse because lengths 3 through 7 can overlap |
| Copy `n` bytes to 12 under `if n <= 2` | Pass | Pass |
| Copy `n` bytes to 18 | Pass | Pass |
| Copy `3 + (n & 1)` bytes to 12 | Reject | Reject |

The compiler uses inclusive integer bounds and half-open byte spans.
For a destination in `[lo, hi]` and length in `[min, max]`, any successful
write stays inside `[lo, hi + max)`, clipped to the workspace. When all
requests fit, each reserves the common bytes in `[hi, lo + min)` if this
interval is nonempty. Overlap there gives `write overlaps borrowed slice`.
An unresolved intersection gives `cannot prove write disjoint from borrowed
slice` in checked mode, with `helper` before `write` for a call or `run`.

Bounds survive argument reordering, masked arithmetic, guards and bounded
`wrap_add`. The initial handler of a deferred plan receives both input and
service bounds. A forwarded borrow parameter gets its span from the outer
caller. The checker can still refuse disjoint inputs when it loses a bound
or correlations between operands. Later deferred handlers and general
alias analysis are outside these tests.

## Run the suite

From the repository root, run the native host or set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to require both Linux hosts.

```sh
bootstrap/tests/dynamic-writes/verify.sh
bootstrap/tests/dynamic-writes/verify.sh --both
bootstrap/tests/dynamic-writes/verify.sh /path/to/staged-compilers --both
```

The [runner](verify.py) builds fresh compilers by default. Each host runs
its compiler and matching images. It replays 19 non-capture transfers
from the [ownership model](../ownership-model/), the
[copy-length repro](../ownership-model/repros/dynamic-copy-length.oil)
and 36 more cases covering interval endpoints, invalid requests, reordered
helpers, mixed stores, deferred calls and borrowed parameters.

Of 56 ordinary traces, 7 have a definite conflict, 22 require a checked
refusal and 27 are controls. The runner checks diagnostics with and without
an explicit `--must-use`, verifies source offsets and compares each accepted
image, source map and runtime trace with the ordinary build. Rejections
must exit 2 before creating either output.
