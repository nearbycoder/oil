# Native block cleanup on Linux and Apple silicon

Register a named function returning `unit` with `on_exit name(arguments);`.
Linux x64, Linux ARM64 and Apple silicon accept the statement directly. An ordinary call to
a function named `on_exit` keeps its existing meaning.

```oil
fn restore() -> unit needs { native, fs, stdin, stdout } {
    match stdin_restore() {
        ok(done) { print("restored") }
        err(code) { print(code) }
    }
}

fn first(path: bytes) -> result needs { native, fs, stdin, stdout } {
    let saved = try stdin_save();
    on_exit restore();
    let opened = try redirect_input(path);
    ok(read_byte())
}
```

The [complete program](../../tools/oscope/redirect.oil) restores the
original input after both a successful read and a failed redirect. A
failed save leaves the previous state alone. From the checkout root on
Linux x64, run the following with Bash. On ARM64 use `oil-linux-arm64`.

```bash
set -euo pipefail
work=$(mktemp -d)
oil=bootstrap/seeds/oil-linux-x64
src=bootstrap/tools/oscope/redirect.oil
"$oil" check --json --all --checked "$src"
"$oil" build --checked "$src" -o "$work/redirect"
printf A > "$work/feed"
printf B | "$work/redirect" "$work/feed" "$work/missing"
```

Arguments evaluate once from left to right at registration. A slice
captures the descriptor and shares the backing bytes. Each block runs
its active calls in reverse registration order.

| Exit | When the calls run |
| --- | --- |
| Tail expression | After saving the value, including every word of a tagged result |
| End after a semicolon | Before yielding unit |
| Failed `let x = try operation();` | Before forwarding the original error from the innermost block |
| `continue` or `break` | Before the jump, through the nearest loop body |

Each loop iteration starts fresh. In a fold a failed `try` passes the
error to the next iteration. The existing restrictions on jumps across
folds and pending operands still apply. The [nested example](../../tools/oscope/blocks.oil)
combines these rules with `defer` and `run`, whose semantics are unchanged.

## Checks and limits

The ordinary call parser checks argument types, ranges and effects.
Handle a fallible cleanup in a wrapper that matches both outcomes.
Callback parameters cannot serve as cleanup targets. A named function
can itself accept a callback. For [interpolation](../native-interpolation/),
put the interpolated `print` or `write` in a named wrapper, or register a
saved `bytes` value from `format`. Direct interpolated cleanup calls are
unsupported. The [route example](mixed.oil) registers a complete
`format` result, reuses the same workspace and returns an enum. When
the route label exceeds four cells, the earlier registrations still
run and the caller receives error 27.

With `--checked`, writes are checked against
loans live at the exit, even when the loan starts after registration.
Place the loan in a smaller block if it must end before cleanup.

Each active registration uses one of 64 entries. Its arguments occupy
ordinary local slots until block exit, including all product words and
tags. The 64-slot limit includes parameters and other locals. The
emitter saves the outgoing value on the expression stack. Multiple exits
can increase code size. Compiler cells 547200 through 547905 hold the
per-function state, registrations, argument facts and region keys.

The compiler rejects direct `process_exit`, `fault` and `fault_status`
calls in a function containing registrations. With result tracking it
also rejects a cleanup whose summary records an explicit process exit.
Cleanup functions must return normally. External interruption, traps,
nonreturning calls and process termination inside other callees can
prevent cleanup. Resource ownership still needs separate review.

## Verification

```bash
bootstrap/tests/native-cleanup/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/native-cleanup/verify.sh --both
```

Supply a directory containing staged `oil-linux-x64` and `oil-linux-arm64`
as the optional positional argument. On ARM64 set `QEMU_X86_64` to
exercise the other compiler. Each available compiler checks the original
sources and builds ordinary, checked and checked reachable executables
for both Linux targets. The suite compares images and maps, runs the
matching target and checks diagnostic locations and failed publication.
The [value tests](values.oil) exercise wide returns, errors, callbacks
and signed output. The [lifetime tests](lifetimes.oil) distinguish a
copied value from a shared view. The verifier also covers late loans,
region reset, conditional capture, capacity and `--all` recovery.

With `oil-macos-arm64` in the seed directory and ARM64 execution available,
the suite also exercises the same programs and rejection sites with
`--checked` through the [Darwin adapter](../../targets/macos/verify_shared.py).
It translates system calls to Linux and leaves native macOS launch untested.
