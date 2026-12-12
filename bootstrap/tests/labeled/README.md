# Labeled record constructors

Run `bootstrap/tests/labeled/verify.sh [SEEDS_DIRECTORY]` with Python 3.
The default directory is `bootstrap/seeds`. Linux builds both x64 and
ARM64 images. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
the path of the other architecture's emulator to run both compilers
and compare their images for each target.

The [effect trace](pass/effects.oil) checks that nested expressions run
once in written order, including values discarded by a projection.
The [enum case](pass/events.oil) checks conditional expressions and
bounded fields. The [eight-field example](pass/wide.oil) passes and
returns records across calls. The runner also checks all permutations
of one to five similarly named fields, compares the bytes emitted for
positional and declaration-order labeled calls, and checks the
[expected diagnostics](fail/expected.tsv) in both `check --json` and `build`.

The [telemetry regression](../../../docs/agent-review.md#priority-0--stop-silent-regressions)
runs the real example in a temporary directory. With only the two
`u64` declarations in `Sample` swapped, a request at time 100 with
duration 14 must still produce `101,1,0,14,14` at the next heartbeat.
