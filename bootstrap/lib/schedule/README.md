# Budgeted cooperative scheduling

[Schedule](schedule.oil) combines a [task group](../tasks/) with an
exclusive [deadline](../deadline/) for each job. The driver supplies
nondecreasing millisecond ticks and decides how many actions to allow
before returning to other work. Time advances only on `schedule_begin`.
The library needs `native` for workspace cells. It never samples a clock,
waits, performs I/O or calls a job handler.

## Run a replica race

From the repository root on Linux x64 or ARM64, run

```sh
cd bootstrap/lib/schedule
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d)
"../../seeds/oil-$target" build --strict-borrows --map "$d/read.map" \
    ../tasks/tasks.oil ../deadline/deadline.oil schedule.oil \
    ../codec/common.oil ../codec/checksum.oil example.oil \
    -o "$d/read" --target "$target"
"$d/read"
```

[The example](example.oil) races four simulated replicas of a block.
Each turn reads four bytes and updates a CRC-32. The driver jumps to
the next event and grants two actions at a time. At tick 3 the origin
times out just as its next chunk is due. A stale replica finishes with
a bad checksum. At tick 6 the first valid block wins, and the driver
cancels the remaining backup. The program checks every outcome, joins
all four jobs and exits silently on success.

For your own program, supply `../tasks/tasks.oil ../deadline/deadline.oil
schedule.oil` before the caller. The scheduler imports [queue.oil](queue.oil)
from its own directory. Only the example needs the codec sources.

## Reserve storage and submit jobs

All operations return results with `u64` errors. Only `schedule_cells` is
pure. Ticks, tags, work counts and outcome payloads range from zero to
9,223,372,036,854,775,807 inclusive. A zero timeout expires immediately.

| Call | Success |
| --- | --- |
| `schedule_cells(capacity)` | Required workspace cells, `17 + 10 * capacity`. Capacity is 1 through 419,428. |
| `schedule_new(start, capacity)` | A scheduler handle `s`, initially at tick zero with no credits. |
| `schedule_at(s, tag, wake_ms, limit)` | A `ScheduleRef` for a job with an absolute first wake and a `Deadline`. The scheduler advances a copy of the limit to its current tick, rejecting a sample from the future. |
| `schedule_after(s, tag, delay_ms, timeout_ms)` | A `ScheduleRef` with both durations measured from the current tick. The timeout includes the initial delay and every subsequent sleep. |
| `schedule_tag(s, job)` | Original application tag, available until join. Tags need not be unique. |
| `schedule_limit(s, job)` | Current `Deadline` snapshot for an active job. For example, pass it to `deadline_retry_at` before retrying. |
| `schedule_count(s)` | Number of unjoined jobs, including completed ones. |

Reserve the whole span exclusively, including its packed bytes. Start
with zeroed storage. Reopening an empty scheduler at the same start
issues a new handle, resets its clock and credits and preserves the
task serial. The old scheduler handle is invalid. Generation exhaustion
fails closed after 67,108,863 scheduler creations or 2,199,023,255,551
task issues at that start. Discard all references before overwriting or
repurposing storage.

Pass `ScheduleRef` values unchanged. The type keeps raw numbers out of
cancellation calls. The implementation checks the issuing scheduler,
slot bounds, alignment and generation before using a reference. Oil
sources share one namespace. The opaque handle convention protects
against mistakes and stale references. Callers with direct cell access
must respect the private workspace, including the embedded task group.

## Drive a batch

1. `schedule_begin(s, now_ms, work)` advances the sample and replaces
   any unused credits. It returns the new allowance. Equal ticks and
   zero credits are valid. A rejected call leaves time and credits
   untouched. `schedule_budget(s)` returns the remaining credits.
2. Call `schedule_next(s)` and match its `ScheduleEvent`. Each call does
   at most one charged action. Only `Run` gives you a running job.
3. End each running turn before advancing time or polling again.
   Drain completions as slots are needed. Use `schedule_deadline(s)` to
   find the next absolute tick, independent of credits. It returns the
   current tick for ready or overdue work, otherwise the earliest wake
   or cutoff. A scheduler with only completed jobs has no next tick.

| Event | Credits | Driver action |
| --- | ---: | --- |
| `Exhausted(now)` | 0 | Return to the outer loop. Grant a new batch when appropriate. |
| `Stopped(job)` | 1 | An exclusive cutoff was reached. Join now or drain later. |
| `Ready(job)` | 1 | A sleeper moved to the ready tail. Poll again to dispatch work. |
| `Run(job)` | 1 | Execute one bounded application step and end the turn. |
| `Idle(now)` | 0 | No action is due. Wait for input or advance to the next deadline. |

With credit available, each poll first settles the earliest due cutoff
across **all** active jobs. A late sample can therefore prevent a job
from running even if its wake was earlier. Equal cutoffs keep insertion
order. Moving a cutoff earlier inserts it after existing ties. Changing
only the cause preserves its position.

After due stops, polls promote one sleeper at a time in wake order,
breaking ties in enqueue order. Already ready jobs stay ahead of these
arrivals. Dispatch takes the FIFO head. Yielding always goes to the tail,
including across batches of one credit. For a fixed set of jobs, a
continuously yielding job cannot monopolize turns.

## End turns and collect outcomes

* `schedule_yield(s, job)`, `schedule_sleep_until(s, job, at_ms)` and
  `schedule_sleep_for(s, job, delay_ms)` end a running turn with `ok(0)`.
  A past or current wake yields. Sleeping past a cutoff is allowed.
  `schedule_wake(s, job)` moves a sleeper to the ready tail early,
  returning one for a move or zero if already ready.
* `schedule_finish(s, job, outcome)` records the running job's `ok(value)`
  or `err(code)` and returns `ok(0)`. A rejected sleep or finish leaves
  the turn open. No clock advance can race a running turn.
* `schedule_cancel_at(s, job, at_ms)` requests cancellation at the current
  or a future tick. The earliest cutoff wins and cancellation wins a tie.
  A new earlier cutoff or a change of cause returns one. An ineffective
  request returns zero. Past requests fail with 22.
* `schedule_cancel(s, job)` and cancellation at the current tick settle
  immediately, even for a running job. Stop executing that turn. An
  earlier timeout keeps reason 110. Cancellation uses 125. Settlement
  returns one and repeating it before join returns zero. Prior outcomes
  are preserved.
* `schedule_completed(s)` peeks at the oldest unjoined completion.
  `schedule_join(s, job)` consumes any terminal job exactly once and
  returns `ScheduleOutcome.Success(value)`, `Failure(code)` or
  `Stopped(reason)`. Application errors can use 110 or 125 without
  ambiguity. Joining frees the slot and invalidates every copy of the
  reference.

The budget covers automatic scheduling actions. Explicit calls such as
submission, early wake, cancellation and join consume no credits. The
driver must bound these calls and its own handler work. Scheduling is
cooperative and cannot interrupt a handler. Initialization is linear in
capacity. Inserting a new wake or cutoff scans backward over later
entries, taking constant time for nondecreasing insertions and linear
time in the worst case. Polling, immediate cancellation, completion,
joining and deadline queries take constant time. The adapter in
[queue.oil](queue.oil) uses the task slot layout and queue helpers to
park a new job and promote just one due timer per credit.

| Error | Meaning |
| ---: | --- |
| 11 | Full scheduler, empty completion queue or no next deadline |
| 16 | Occupied storage, open turn during begin, poll or deadline query, or incompatible job state |
| 22 | Invalid scheduler, layout or capacity, backward sample or backdated cancellation |
| 75 | Out-of-range tick, duration sum, work count, tag or outcome, or exhausted generation |
| 115 | Join before completion |
| 116 | Unknown, foreign or already joined job |

## Verify

Run `bootstrap/lib/schedule/verify.sh` from the repository root. The
script checks effect, nominal handle and range diagnostics, builds both
Linux targets with `--strict-borrows` and `--map`, and runs the host.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute
emulator path to run both targets and compare images and maps from both
seeds byte for byte.

The [boundary suite](tests/core.oil) includes counter exhaustion, clock
overflow, stale references, cancellation races and 10,000 single-credit
turns. The [capacity test](tests/capacity.oil) fills all 419,428 slots and
drains a simultaneous expiry. The [calendar replay](tests/replay.oil)
checks 49,152 polls against a linear scan near zero and the maximum tick,
including early wakes, changing cutoffs, replenishment and slot reuse.
All inputs and time samples are deterministic.
