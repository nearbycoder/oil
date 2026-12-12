# Count visible tiles on Linux

Run from the repository root on Linux x64 or ARM64 with Python 3 and an
executable temporary directory.

```sh
bootstrap/tests/tile-project/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/tile-project/verify.sh --both
```

On ARM64 set `QEMU_X86_64` instead. The script builds the locked
[tiles example](../../examples/tiles/) for both Linux targets. It runs
the native target and any configured guest. Use `--both` to require both.

The [verifier](verify.py) checks the demo output, the four discovered
tests and the focused `test_clipped` run with `--must-use` and
`--strict-borrows`. Since `oproject test` runs on the host, the verifier
also runs the packager, discovery helper, generated runners and reporter
on each available CPU. It compares the reports with the host results,
checks that a stale lock fails and verifies that neither private
`edge` is visible to a third file.

In a temporary copy, the verifier renames the demo entry point and links
the [probe](probe.oil) with the original tile functions. It sends pairs
of unsigned 64-bit endpoints and checks both edge results and the count
for `[left, right)`. For positive widths Python shifts the first tile
to zero and counts tile starts in steps of 64. Empty and reversed spans
must return zero. Cases include all endpoint pairs in three 130-pixel
windows near zero, 2⁶³ and the largest `u64`, plus full-width and
deterministically generated spans.
