# Boolean fold outcomes in `--must-use`

Run `bootstrap/tests/fold-truth/verify.sh` from the repository root on Linux
x64 or ARM64 with Bash and Python 3. The runner builds a temporary compiler
or accepts a directory containing staged `oil-linux-x64` and
`oil-linux-arm64` compilers. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on
ARM64 to run the other compiler and its programs as well.

```oil
fn submit(ticket:result)->unit {
    let paid=fold i in range(2) with b=true{b};
    if paid{match ticket{ok(x){}err(e){}}}
}
```

The first visit starts with `true`. If every visit starting with `true`
can only return `true`, the same holds for all later visits. The checker
tests this property while still checking both accumulator values for
reads and exits inside a repeated body. With at most one visit it can
use the initializer directly. A possible empty range contributes the
initializer and its own pending reads.

[The runner](folds.py) uses the [result-paths](../result-paths/) trace
checks on 233 functions and 1,628 executions per host. It checks both
boolean values, reads on either outcome, fixed and bounded counts,
copies, calls, short circuiting, nested folds, loop jumps, `try`, slot
reuse and a fold occupying the final local slot. A `v` marks each visit
in the matrix. The final number reports the returned boolean. A second
visit can skip a fresh read or exit before a later read. These programs
run without the optional check so the trace witnesses each rejection.

With `--must-use` the tests require 93 acceptances and 140 rejections at
the marked binding, with and without `--strict-borrows`. The accepted
programs must build to identical bytes with both checks off and both on.
The tests make no claim that the checker can prove iteration parity,
resolve opaque callback returns or exclude exits solely by assuming an
accumulator invariant.
