# Output from helpers during a stdout capture

The [Linux compiler](../../oil.oil) counts exact stdout bytes across
direct calls and single-handler plans. With `--strict-borrows`, the
following program fails at `capture_end()`. The helper appends one byte
to a private buffer. Committing that byte replaces cell 2, including
the borrowed byte at offset 23.

```oil
fn say() -> unit needs { stdout } { write("!") }

fn main() -> unit needs { native, stdout } {
    borrow view = packed_slice(23, 1);
    let _discard_begin = capture_begin(2, 1);
    say();
    let _discard_end = capture_end();
}
```

Moving the loan to offset 24 makes it adjacent. Calling `say()` twice
exceeds capacity, so the end returns `err(27)` and writes nothing.
For a deferred call, constructing the plan evaluates its input. Each
`run` evaluates the services and then counts the handler's output once.

## What the checker records

The last operand of the root frame (cell 1942015) already counts the
prefix for an [incoming capture](../capture-relay/). A helper needing
only `stdout` can contribute to that prefix. If its length stays exact,
no end occurs and no dependency can begin a capture, the checker can
publish `(130, byte_count, 0)` in the existing loan table. Parameter
pairs, stores and copies retain priority. Publication follows successful
body checks and the counter resets on every attempt.

Calls add the count to both a known [local capture](../capture-loans/)
and a pending incoming prefix. Only a commit checks live loans. Another
helper may commit the combined prefix, in which case the diagnostic
points at the closing call. Unknown lengths, conditional or repeated
control flow, a preceding `try`, and plans with `and_then` or `recover`
can still prevent a proof. The check assumes earlier calls return
normally and a valid begin can succeed.

## Verification

Run from the repository root with Bash and Python 3. On ARM64 set
`QEMU_X86_64` for the other compiler host. An optional directory selects
staged compilers named `oil-linux-x64` and `oil-linux-arm64`.

```sh
bootstrap/tests/capture-output/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/capture-output/verify.sh --both
```

The [runner](verify.py) requires both [capture-edge](../capture-edge/)
helper-output probes to reject at the marked end. It uses the same byte
model to check the last committed byte, its untouched neighbor and
overflow across 13 output sequences. Further cases exercise plan reuse,
nested calls, eager operands, 16 arguments and the final workspace cell.

Each host runs 60 ordinary programs and 40 strict controls, comparing
the accepted images and maps byte for byte. Each of the 20 strict
rejections must have the exact diagnostic and byte, exit 2 on build
and leave neither file. Checks run with and without `--must-use`.
A separate recovery test checks diagnostic order and summary priority.
