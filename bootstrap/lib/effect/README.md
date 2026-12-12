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

## Cooperative cancellation and deadlines

[scope.oil](scope.oil) works alone. Each scope owns four consecutive
workspace cells. Call `fx_scope(start, deadline)` for a root or
`fx_child(start, parent, deadline)` for a child. Match `ok(handle)`
before use. A deadline is an exclusive 63-bit time, with zero meaning
unlimited. A child inherits the earlier nonzero deadline and observes
cancellations made to any ancestor, including after creation.

Use the handle as the service in a plan. For example,
`run(and_then(defer(fx_guard, task), perform), handle)` checks cancellation
before invoking `perform`. Insert guards at further boundaries as needed.
A guard cannot interrupt a blocking call or undo a completed action.

* `fx_check(handle, now)` returns the effective deadline on success.
  `fx_guard_at(value, handle, now)` instead forwards the input value.
  Both take explicit ticks, allowing deterministic tests. `fx_guard`
  reads `monotonic_ms()` and requires `clock` in addition to `native`.
  Use absolute monotonic milliseconds throughout when using this handler.
* `fx_cancel(handle, reason)` records and returns the first local reason.
  Any 63-bit cause including zero works. A check reports the nearest
  cancellation, otherwise `err(110)` at or past the deadline.
* Scope operations need `native`. Reserve distinct storage for every
  live scope and keep ancestors live. Reinitializing a slot reuses its
  handle. The library checks for overlap with ancestors during child
  creation. It cannot see unrelated reservations or concurrent writes.
* Invalid handles, invalid storage, deadlines outside the 63-bit range
  and nesting beyond 32 scopes give `err(22)`. Oversized cancellation
  reasons and values forwarded by a guard give `err(75)`. A clock error
  propagates to the plan.

See the [scope tests](tests/scope.oil) for cancellation between handlers.

## Bounded retry schedules

[schedule.oil](schedule.oil) works alone, has no effects and uses no
workspace. All durations use the same ticks as the supplied clock.

* `fx_backoff(failed, initial, cap)` returns
  `min(cap, initial * 2^(failed - 1))` after a one-based failure count.
  Work is bounded by 63 doublings, even for a full-width count.
* `fx_retry_at(now, failed, attempts, initial, cap, deadline)` returns an
  absolute next tick. The attempt limit includes the first try. A zero
  initial delay allows immediate retries. A zero deadline disables expiry.
* `fx_retry_jitter` takes the same arguments and a final caller-provided
  sample. It shortens delay `d` by `sample % (floor(d / 2) + 1)`.
  Supply varied samples to spread requests. The modulo reduction may
  introduce bias. This function neither sleeps nor samples randomness.

For example, a limit of four attempts, initial delay 3 and cap 5 gives
waits of 3, 5, 5. `fx_retry_at(13, 2, 4, 3, 5, 20)` returns `ok(18)`.
Zero counts, initial delay above cap, or a cap or deadline over 63 bits
produce `err(22)`. Exhaustion gives `err(11)`, a retry falling at or after
the deadline gives `err(110)`, and a next tick outside the result range
gives `err(75)`, checked in that order.

The verifier uses Python 3 to [generate expected ticks](tests/schedule.py)
with integer arithmetic independent of the bootstrap compiler.
