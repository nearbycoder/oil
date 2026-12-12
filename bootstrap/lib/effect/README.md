# Composing deferred effects

Use these modules with the [freestanding Oil compiler](../../README.md#deferred-effects).
Include each required source with your application. Oil resolves handlers
statically, so the caller constructs the plan and chooses [one or two services](../../tests/services/) when
calling `run`. All plans run synchronously. Values and errors in a `result`
each have 64 payload bits. The helpers below retain their own time and handle bounds.

Try the [streaming CRC-32 application](examples/stream-crc/). It combines
scoped file input, bounded retries and recovery to produce one result for
each input even if an earlier path fails. Its [build script](examples/stream-crc/build.sh)
shows the source order.

Run `bootstrap/lib/effect/verify.sh` from the repository root. It builds
both Linux targets and runs the host. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to an absolute emulator path to run both and
compare the effect test binaries built by the two compiler seeds.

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

## Driving retries from an application

Pass `failure.oil scope.oil schedule.oil retry.oil` in order. The
[driver](retry.oil) stores one job in ten cells and requires only
`native`. Call `fx_retry_new(start, scope, kind, attempts, initial, cap)`
for a fresh handle. Use a live scope and reserve the job's storage until
all completions have arrived. Keep the job disjoint from other jobs,
services and unrelated scopes. Construction checks ancestor overlap,
configuration and workspace bounds. Handles identify slots and may be
reused when you reinitialize a slot.

1. Call `fx_next(job, now)`. A positive `ok(attempt)` grants one attempt.
   `err(11)` means wait until `fx_wake(job)`'s absolute tick. Polling
   observes cancellation even before that tick. `ok(0)` means finished.
2. For a granted attempt, evaluate `run(plan, service)` once. Pass the
   result to `fx_complete(job, attempt, finish_tick, outcome)`. A return
   of `ok(0)` schedules a retry. `ok(1)` means finished. To use jitter,
   call `fx_complete_jitter` with one additional sample argument.
3. Once finished, read `fx_outcome(job)`. The result stays available.
   Calling this function early gives `err(115)`. Use the completion
   status to distinguish that case from an application error of 115.

Only errors tagged with the selected kind trigger another attempt.
Choose operations that are safe to repeat. A success, a different kind
or the final allowed attempt preserves the application's exact outcome.
Cancellation and deadlines govern further work. They do not discard a
completed success. A retry that cannot fit before the deadline settles
as `err(110)`. An unrepresentable next tick settles as `err(75)`.

Time must be nondecreasing across accepted polls and completions,
including early polls. Use one clock and consistent units. A backward
tick, bad handle or invalid configuration gives `err(22)`. Attempt
limits are positive 63-bit counts. Polling while running or querying
a wake tick outside the waiting state gives `err(16)`. A stale or
duplicate completion gives `err(116)` without changing the job.

See [test_live](tests/retry.oil) for a plan that succeeds on the third
attempt. The application controls the clock, waiting and dispatch.
There are no background workers or implicit retries.

## Finalization and scoped file input

[resource.oil](resource.oil) works alone. `fx_finally(body, release)` is a
pure result combiner. It preserves the body's failure, reports a release
failure after success, or returns the body's success value. Both arguments
are evaluated. Acquire first, then perform the body, then release in the
successful acquisition arm. An `and_then` release handler would skip
cleanup when the body fails.

For streaming a file without losing the caller's stdin position, pass a
path as the service for `fx_input_open(start, path)`. It saves stdin
before redirecting it and restores it on a failed redirect. On a
successful open, keep the returned handle and call
`fx_input_close(handle, body)` once, even on a failed or cancelled body.
Opening and closing require `native, fs, stdin`. A nested open returns
`err(16)`. The runtime has a single saved descriptor. Leave it under
this module's control until close. No finalizer runs on process exit.

```oil
fn first_block(path: bytes) -> result needs { native, fs, stdin } {
    match run(defer(fx_input_open, 0), path) {
        ok(h) {
            let body = fx_input_read(h, 8, 4096);
            fx_input_close(h, body)
        }
        err(code) { err(code) }
    }
}
```

* Reserve one cell at `start`. `fx_input_read(h, dest, count)` needs
  `native, stdin`. Its range counts packed bytes and must have positive
  length. Read counts may be short. Zero means EOF. A range outside
  the workspace or overlapping the ownership cell gives `err(22)`
  before reading. Other I/O errors propagate as Linux errno values.
* Invalid, closed and stale input handles give `err(9)`. The generation
  counter wraps after 2^41 successful opens on that cell. Keep the cell
  intact between opens for stale-handle detection. These checks assume
  trusted callers and exclusive ownership of the cell and descriptors.
* The [resource tests](tests/resource.oil) read binary data, reject
  overlapping buffers and reopen a slot, checking stdin position after
  success, acquisition failure and a failing body.

## Racing two retry jobs

Add [race.oil](race.oil) after `failure.oil scope.oil schedule.oil
retry.oil resource.oil`. A race selects the first successful attempt
whose cleanup also succeeds. It requires `native` and uses the caller's
event order to break ties at the same tick. All calls are synchronous.

1. Create two distinct child scopes of the same parent and one fresh
   retry job per child. Each can have its own deadline, retry kind and
   backoff. Call `fx_race_new(start, left, right)` with the job handles.
   Reserve four cells at `start`. Keep the jobs, their scopes and race
   storage disjoint and dedicated to this race through the join.
2. Poll either job with `fx_next` and use `fx_wake` as usual. Use one
   nondecreasing clock across both jobs. Cancellation and deadlines
   still govern new attempts. Guard work in progress with `fx_guard_at`.
3. For each grant, run the body and release any acquired resource once.
   Report both results with
   `fx_race_complete(race, job, attempt, now, body, release)`. Use
   `ok(0)` for an unnecessary release. This replaces `fx_complete` for
   both jobs. It returns `ok(0)` for a scheduled retry or `ok(1)` for
   a finished job. A failed release ends that job even for a retryable
   error. As in `fx_finally`, a body error takes precedence.
4. The first success cancels an unfinished peer with reason 125.
   A waiting peer settles immediately. A running peer must still release
   and report its attempt. Its late success cannot replace the winner.
   `fx_race_join(race)` returns `err(115)` until both jobs finish, then
   `ok(selected_job)`. Read the result with `fx_outcome(selected_job)`.
   If both fail, the left job is selected. Both outcomes remain available.

Invalid storage, handles, membership, scope relationships and backward
completion times give `err(22)`. Duplicate or stale completions give
`err(116)`. Save both results before reporting an attempt so you can
correct a rejected report without repeating I/O or cleanup. See the
[policy tests](tests/race.oil) and [cancelled file read](tests/race_input.oil).

The [first-byte example](examples/first-byte.oil) checks two files for a
status byte. It polls left then right for up to two rounds, retrying an
empty file once. Each round advances a logical tick without sleeping.
A successful read prints the unsigned byte. If neither succeeds it
prints the left error detail and exits 1. Run this from the repository
root on Linux x64, using `oil-linux-arm64` on ARM64.

```sh
d=$(mktemp -d)
bootstrap/seeds/oil-linux-x64 build \
    bootstrap/lib/effect/{failure,scope,schedule,retry,resource,race}.oil \
    bootstrap/lib/effect/examples/first-byte.oil -o "$d/first-byte"
touch "$d/empty"
printf A >"$d/ready"
"$d/first-byte" "$d/empty" "$d/ready"  # prints 65
```
