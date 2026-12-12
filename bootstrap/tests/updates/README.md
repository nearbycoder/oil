# Record updates

Run `bootstrap/tests/updates/verify.sh [SEEDS_DIRECTORY]` with Python 3.
The default is `bootstrap/seeds`. On Linux the runner builds for x64 and
ARM64 and executes the host target. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to the other target's emulator to run both
compilers and compare the images for each target byte for byte.

In `Point(y: 7, ..old)`, the final expression must return a `Point`.
The [effect trace](pass/effects.oil) checks that each override runs once
in written order, followed by the base, even when a projection discards
values or every field is replaced. The [copy tests](pass/preserve.oil)
check that the original stays unchanged and that booleans, full-width
integers and bounds survive nested updates, calls, folds and enum payloads.
The base can use `continue` to skip an iteration only when there are no
[pending overrides](fail/loop-control.oil).

The [runner](verify.py) exercises all 510 subsets across record widths
one through eight, passing the original and updated values in one call. The
[invalid programs](fail/expected.tsv) must fail both `check --json` and
`build` with the expected diagnostic and leave no executable.
