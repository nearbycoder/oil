# oscope

Register a cleanup immediately after a successful acquisition. The
`oscope` command expands `on_exit` statements into ordinary Oil. It needs
Python 3.8+ and works with the v0.3.0 Linux compiler.

```oil
fn first(path: bytes) -> result needs { native, fs, stdin, stdout } {
    let saved = try stdin_save();
    on_exit restore();
    let opened = try redirect_input(path);
    ok(read_byte())
}
```

Here [restore](redirect.oil) handles both arms of `stdin_restore()` and
returns `unit`. A failed save leaves the caller's slot alone. A failed
redirect runs `restore()` before propagating the open error. On success
the program reads from the replacement stream before restoring stdin.

## Run it

From the repository root in Bash on Linux x64, run the following.
Choose `oil-linux-arm64` on Linux ARM64.

```bash
set -euo pipefail
work=$(mktemp -d)
tool=bootstrap/tools/oscope
oil=bootstrap/seeds/oil-linux-x64
"$tool/oscope" "$tool/redirect.oil" > "$work/first.oil"
"$oil" check --json --all --checked "$work/first.oil"
"$oil" build --checked "$work/first.oil" -o "$work/first"
printf A > "$work/feed"
printf B | "$work/first" "$work/feed" "$work/missing"
```

The program prints the following.

```text
restored
byte 65
restored
error 2
original 66
```

For a program combining this syntax with other extensions, use the
[oextend driver](../oextend/). For example, run
`bootstrap/tools/oextend/oextend run bootstrap/tools/oscope/exits.oil`
to see the acquisition and cleanup trace for each exit.

`oscope INPUT.oil` reads one file and writes source to stdout. Use a fresh
output path. Imports stay in the output. Lower any other inputs separately
and keep their original order. Files without registrations pass through
byte for byte, including comments, escaped strings and ordinary calls to
a function named `on_exit`. A rejected registration produces a nonzero
status and a diagnostic on stderr with a one-based line and byte column.
The tool finishes lowering before writing output. Run the compiler on
the generated source for syntax, type, effect, result and borrow checks.
Compiler locations refer to that generated file.

## Which cleanups run

Write `on_exit name(arg, ...);` as a standalone statement in a function
body, branch, match arm or loop body. Use a named function returning
`unit`. Zero arguments work. Arguments run once, left to right, at the
registration site. Each value goes into a fresh immutable binding. Passing
a slice saves the descriptor and leaves its backing storage shared.
Bind a complex argument first if it needs a type annotation, `try` or a
block. A cleanup that can fail needs a wrapper that handles the failure.

| Exit | Order of evaluation |
| --- | --- |
| Last expression, including `ok` or `err` | Save the value, run this block's registrations in reverse order, yield the saved value |
| End after a semicolon | Run this block's registrations in reverse order and yield unit |
| Failed `let x = try operation();` | Run registrations already reached in this block and propagate the original tagged result |
| `break` or `continue` | Run registrations from the innermost block through the nearest loop body, then transfer control |

Oil's [try binding](../../tests/try/) exits its **innermost block**.
In [blocks.oil](blocks.oil), `recover_arm` catches an inner error,
runs its recovery arm and then releases the outer resource. A failed
fold iteration sends the error to the next iteration. Each iteration
registers its own cleanups. Nested loops leave the surrounding loop's
registrations active. For early success, use an `if` or `match` arm ending
in the value to return, as in [exits.oil](exits.oil). Oil has no explicit
`return value;` statement.

The lowering saves each guarded `try` operand once and passes that same
result to native `try` through a `match`. Only the error arm includes the
cleanup calls. This preserves typed error payloads and leaves the native
error-type check in place. Oil's `defer` and `run` effect plans retain
their existing meaning.

## Limits

- Each registration schedules one call. Register each resource once and
  avoid releasing or transferring it manually. Cleanup functions must
  return normally. The tool cannot prove that a helper releases a resource
  or that a returned handle is still usable.
- Cancellation and deadlines work when code observes them and exits the
  block. Direct `process_exit`, `fault` and `fault_status` calls in a
  scoped function are rejected. Process termination in a callee, traps,
  blocking operations and external interruption can prevent cleanup.
- Place parentheses around a match guard containing another control
  expression. Keep statement blocks out of cleanup arguments. Use
  `let name = try expression;` without a type annotation.
- Generated bindings consume the compiler's 64 live slots, and repeated
  cleanup calls increase source size. The lowerer permits 128 nested
  delimiters and checks the 4 MiB source limit during expansion.
  In a nested block without a type context, bind an ambiguous tail such as
  `ok(none)` to an explicitly typed local and yield that local.
- Existing loans remain active where cleanup calls are inserted.
  End a conflicting borrow in a smaller block before the cleanup runs.

## Verification

```bash
bootstrap/tools/oscope/verify.sh --release
bootstrap/tools/oscope/verify.sh
```

The first command extracts the host seed from the local `v0.3.0` Git tag,
checks its [release size and SHA-256](../../../docs/releases/v0.3.0.md)
and reports the revision. The second checks the checkout seed against
[SHA256SUMS](../../SHA256SUMS). Both run `check --json --all --checked`,
build with `--checked` for Linux x64 and ARM64, validate both ELF layouts
and execute each host trace twice.

[verify.py](verify.py) predicts the successful acquisition prefix and
reverse release order for seven exits, including cooperative cancellation
and deadline errors. It also checks the real stdin descriptor, nested
recovery, loop jumps, fold failures, deferred effects, argument order,
fresh names, guards and unchanged input. Rejections cover malformed
registrations, unsupported exits, omitted effects, incompatible errors,
discarded cleanup results and writes through a live borrow.
