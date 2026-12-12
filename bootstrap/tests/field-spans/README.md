# Slice fields at scope and control flow boundaries

From the repository root on Linux x64, run

```sh
bootstrap/tests/field-spans/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/field-spans/verify.sh --both
```

On Linux ARM64 set `QEMU_X86_64` for the guest. An optional directory
argument selects staged Linux compilers. Otherwise the native seed builds
fresh stages from [oil.oil](../../oil.oil).

The [probes](verify.py) check both strict modes, with and without
`--must-use`, against exact diagnostic offsets. They cover slot 63,
the last workspace byte, guarded matches, changing folds, opaque calls,
record updates, and success versus error payloads at `try`. The ordinary
alias example prints `66` because both fields refer to a single descriptor
from an expired scope. Strict checking must reject the write even though
its byte address is dynamic.

Use [loan-records](../loan-records/) with `--exact` for the full set of
runtime traces. Unknown ranges remain unchecked by the span comparison.
An accepted probe with an unknown range does not establish disjointness.
