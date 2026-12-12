# Composing deferred effects

Use these modules with the [freestanding Oil compiler](../../README.md#deferred-effects).
Pass each required source before your application. Oil resolves handlers
statically, so the caller constructs the plan and chooses the service when
calling `run`. All plans run synchronously. Values and errors in a `result`
have 63 payload bits.

Run `bootstrap/lib/effect/verify.sh` from the repository root. It builds
both Linux targets and runs the host. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to an absolute emulator path to run both.

## Classifying and recovering failures

[failure.oil](failure.oil) is pure and uses no workspace. Pass a kind
(1–65535) and a detail (0–140737488355327) to `fx_fail` to make a tagged
error. The top 16 bits encode the kind, the low 47 bits the detail.
Use `fx_kind(cause)` and `fx_detail(cause)` on a matched error payload.
Kind zero is reserved for raw errors such as Linux errno values.
Applications must agree on kind assignments. A raw number at least
2^47 already looks tagged.

* `fx_tag(outcome, kind)` adds context to a raw error. A success or
  previously classified error passes through unchanged.
* `fx_catch(cause, kind, fallback)` returns `ok(fallback)` only on a match
  and propagates every other valid cause. Call it inside a `recover`
  handler. The fallback argument is evaluated eagerly within the handler.
* An invalid kind when classifying or catching gives `err(22)`. An
  oversized detail, cause or selected fallback gives `err(75)`.

For example, the [lookup test](tests/failure.oil) handles a missing value
(kind 1) while preserving failures from other services.

```oil
fn use_default(cause: u64, fallback: u64) -> result {
    fx_catch(cause, 1, fallback)
}
```

Use `run(recover(defer(lookup, key), use_default), 17)` to supply the
default. Neither handler needs access to global state.
