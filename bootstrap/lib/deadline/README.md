# Monotonic deadlines

Use [deadline.oil](deadline.oil) for a fixed time budget shared by retries,
task timers and I/O waits. The functions are pure and use no workspace
cells. Add [clock.oil](clock.oil) for two helpers that require `clock`.
Both modules use whole milliseconds. Keep every tick in the same monotonic
clock domain, including any [task group](../tasks/) that shares the budget.

## Keep one cutoff

A `Deadline` holds the latest sample `now_ms`, the exclusive cutoff
`stop_ms` and a flag `cancel_at_stop` identifying the cause of that cutoff.
Every tick must fit `0..=9223372036854775807` (`DEADLINE_MAX_MS`).
Zero is a real tick. There is no unlimited timeout.

These operations return `result<Deadline, u64>`. Keep the returned record
for the next turn. Earlier records remain unchanged.

| Call | Behavior |
| --- | --- |
| `deadline_at(now_ms, stop_ms)` | Use an absolute cutoff. A past or equal cutoff is already expired. |
| `deadline_after(now_ms, timeout_ms)` | Add a relative budget once. A sum beyond the tick range returns `err(75)`, including unsigned overflow. |
| `deadline_advance(d, now_ms)` | Replace the sample. Equal ticks are valid. Going backwards returns `err(22)`. |
| `deadline_cancel_at(d, at_ms)` | Keep the earliest cutoff. Cancellation wins ties. Pass `d.now_ms` for immediate cancellation. |
| `deadline_start(timeout_ms)` | Sample `monotonic_ms()` and call `deadline_after`. |
| `deadline_sample(d)` | Sample `monotonic_ms()` and call `deadline_advance`. |

All out-of-range ticks return `err(75)`. Clock errors propagate unchanged.
Sampling succeeds even after the cutoff so callers can inspect the final
tick. `deadline_remaining(d)` returns the milliseconds left as a `u64`,
clamped to zero. `deadline_check(d)` returns `ok(remaining)` while live,
`err(110)` at or after expiry, or `err(125)` at or after cancellation.

## Schedule one turn

`deadline_retry_at(d, failed, attempts, delay_ms)` gives the absolute tick
for a retry. Count the first attempt as one. Use a fixed delay or pass the
result of [fx_backoff](../effect/schedule.oil). Zero delay is valid. The
checks run in this order.

1. Either count is zero → `err(22)`.
2. The budget has stopped → `err(110)` or `err(125)`.
3. `failed >= attempts` → `err(11)`.
4. The retry would reach or pass the cutoff → the cutoff's error, even
   if the current sample is still live. The comparison happens before
   addition, so even a full-width `u64` delay is safe.

`deadline_timeout(d, wake_ms, cap_ms)` returns a relative timeout for
one [local_wait or local_poll](../../README.md#local-streams-and-time).
Pass `some(absolute_tick)` for a pending timer or `none` for no timer.
An invalid wake tick returns `err(75)` first. A stopped budget returns its
error. Otherwise the wait is the least of the remaining budget, time
until the timer, the caller's cap and 60,000 ms (`DEADLINE_MAX_WAIT_MS`).
A due timer or a zero cap gives `ok(0)` for a nonblocking poll.

For example, this function checks the cutoff again before accepting
readiness. A successful zero means only that this slice found no input.

```oil
fn poll_once(stream: u64, d: Deadline, wake: option<u64>) -> result needs { clock, local } {
    let before = try deadline_sample(d);
    let wait = try deadline_timeout(before, wake, 25);
    let ready = try local_wait(stream, wait);
    let after = try deadline_sample(before);
    let left = try deadline_check(after);
    ok(ready)
}
```

Cancellation is cooperative. A new cancellation cannot interrupt a
blocking call. Choose a small cap for the interval between checks. On
interruption or an early wake, sample again against the original cutoff
before retrying. The helpers never sleep or loop. The cap bounds the
requested wait, and the OS can resume the caller later.

## Run the task example

From the repository root on Linux x64 or ARM64, run

```sh
cd bootstrap
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d)
"./seeds/oil-$target" build lib/deadline/deadline.oil lib/effect/schedule.oil \
    lib/tasks/tasks.oil lib/deadline/example.oil -o "$d/job" --target "$target"
"$d/job"
```

[example.oil](example.oil) uses cells 0 through 18 for one task. It
advances virtual time to each event. After failures at ticks 0 and 2,
the job succeeds at tick 6. A budget ending at 6 rejects the last retry
with 110. In the last two runs cancellation at 5 or 6 stops the queued
retry with 125. Every run joins the task once.

## Verify

Run `bootstrap/lib/deadline/verify.sh` from the repository root. Add
`--clock` to bracket real samples with `monotonic_ns()` readings. The
default suite checks field bounds and required effects, runs the example
and compares 65,536 waits and 8,192 retries with a deterministic model near
zero and the maximum tick. It builds both Linux targets and runs the host.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute emulator
path to run both targets and compare both seeds' images byte for byte.
