# Typed errors in deferred effects

[lookup.oil](lookup.oil) builds a reusable lookup plan. A missing entry can
use the cache. An access denial goes back to the caller with its enum tag
and payload intact.

```oil
enum LookupError { Missing(u64), Denied(bool) }

fn find(id: u64, allowed: bool) -> result<u64, LookupError> {
    if allowed { err(LookupError.Missing(id)) } else { err(LookupError.Denied(false)) }
}

fn fallback(problem: LookupError, allowed: bool) -> result<u64, LookupError> {
    match problem {
        LookupError.Missing(id) { ok(id) }
        LookupError.Denied(retry) { err(problem) }
    }
}

fn main() -> unit needs { stdout } {
    let plan = recover(defer(find, 41), fallback);
    match run(plan, true) {
        ok(id) { print(id) }
        err(problem) { print("denied") }
    }
}
```

- `defer` and `and_then` take handlers with a `u64` input. Each handler in
  the plan returns the same `result<u64, E>`. The error type can be
  `u64`, `bool`, `bytes`, `slice`, a record or an enum. Its payload must fit
  in seven words. The [scalar examples](../typed/pass/recovery.oil)
  show recovery from a permission flag, a text error and a short packet.
  Bare `result` still means `result<u64, u64>`.
- `recover` takes a handler whose first parameter is exactly `E`. Distinct
  names stay distinct even when their fields have identical layouts.
  Success skips recovery. An error skips `and_then`.
- All handlers take the same one or two services in the same order.
  Services can be `u64`, `bool` or `bytes`. Generic functions and handlers
  with restricted integer parameters cannot be callbacks.
- `run` requires the combined capabilities of every handler. Its result
  keeps the exact pair through bindings, calls, `match` and `try`.
  [records.oil](records.oil) forwards a seven-field error through `try`
  into a function with a different success type.

## Verify on Linux

From the project root, run `bootstrap/tests/typed-effects/verify.sh`.
It builds temporary x64 and ARM64 compilers from the current source.
To use existing provisional compilers, pass a directory containing
`oil-linux-x64` and `oil-linux-arm64` as its first argument.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run both compilers
and compare the images they emit for each target. Without an emulator the
host compiler still builds for both targets. Tests check the two examples,
32-step recovery, numeric syscall results and rejection by both `check`
and `build`. A rejected build must leave no image.
