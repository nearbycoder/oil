# Local capture output across control flow

With `--strict-borrows`, the [Linux compiler](../../oil.oil) checks an
eager `capture_end()` against the loans live at that call. This includes
the condition of an `if`, either side of a comparison and a logical
operand known to execute. A skipped end leaves the capture open.

Each `if` arm starts at the same output length. A known condition picks
one arm. For an unknown condition with two known lengths the checker
keeps the longer possible output. An arm that exits the process cannot
reach the commit. For example, after `if flag { write("xy") }`, a
capture starting at cell 2 can replace bytes 16 through 31. A loan at
byte 32 stays clear even when the capacity extends past it.

A fixed `for` or `fold` repeats the body's byte count, leaving the
prefix outside the loop untouched. Zero visits restore the entry count.
The checker bounds the product before adding it to the prefix and drops
overflowing captures. The branch entry and first arm use words 1 and 2
of the continuation's existing call-loan row. A counted loop uses words
0 and 1 for its lower bound and entry count.

## Limits

An unknown condition can cause a rejection even if one execution takes
the shorter arm. The checker keeps one length, so it can miss a shorter
commit if later output makes the longer one overflow. It does not track
correlations between tests. Unknown output sizes, nonuniform loop bodies,
variable trip counts, `break`, `continue` and `while` can lose the proof.
A begin or end inside a conditional arm or loop is outside this check.

## Reproduce

Run from the repository root with Bash and Python 3. On an ARM64 host
set `QEMU_X86_64` for the other compiler. The optional directory contains
staged compilers named `oil-linux-x64` and `oil-linux-arm64`.

```sh
bootstrap/tests/capture-flow/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/capture-flow/verify.sh --both
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/capture-flow/verify.sh --both /path/to/staged
```

The [runner](verify.py) requires exact rejections for the original
[three control-flow probes](../capture-edge/) and checks 54 ordinary
executions per host. It uses the same byte oracle for 18 strict
rejections and 36 accepted controls, checking diagnostics with and
without `--must-use`, rejected build cleanup, accepted images, maps
and runtime traces. A separate check uses 2^63 + 1 iterations without
executing the loop.
