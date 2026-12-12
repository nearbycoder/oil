# Budgeted cooperative scheduling

[Schedule](schedule.oil) combines a [task group](../tasks/) with an
exclusive [deadline](../deadline/) for each job. The driver supplies
nondecreasing millisecond ticks and decides how many actions to allow
before returning to other work. Time advances only on `schedule_begin`.
The library needs `native` for workspace cells. It never samples a clock,
waits, performs I/O or calls a job handler. One call can cancel the
group. With [task scopes](scope.oil), check each job's resource release
separately from its outcome.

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
    ../owned/table.oil ../owned/owner.oil ../tasks/scope.oil scope.oil \
    ../codec/common.oil ../codec/checksum.oil example.oil \
    -o "$d/read" --target "$target"
"$d/read"
```

[The example](example.oil) races five simulated replicas of a block.
Each replica owns a byte count and a running CRC-32. Each turn reads
four bytes. The driver jumps to the next event and grants two actions
at a time. At tick 3 the origin times out just as its next chunk is due.
A stale replica finishes with a bad checksum. At tick 6 the first valid
block wins. The driver cancels both remaining backups in one call.
One ran a turn and went back to sleep. The other never ran. The program
checks all five releases and outcomes in completion order, joins every
job and reallocates the entire payload without resetting the table.
It exits silently on success.

For your own program, supply `../tasks/tasks.oil ../deadline/deadline.oil
schedule.oil` before the caller. The scheduler imports [queue.oil](queue.oil)
from its own directory. The second source line adds optional resource
scopes. Only the example needs the codec sources.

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
  or `err(code)` and returns `ok(0)` for either. It consumes the supplied
  outcome even if delivery fails. Check the returned status separately.
  An invalid scheduler (22) takes precedence over an oversized payload
  (75), then an invalid reference (116) or a job outside its turn (16).
  A rejected finish records nothing and leaves the current turn, credits,
  cutoffs and queued outcomes unchanged. A rejected sleep also leaves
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
* `schedule_cancel_all(s)` settles the entire active group at the current
  sample and returns the number newly settled. This includes ready jobs,
  sleepers and an open turn, even with no credits. Stop executing the
  turn. Existing completions stay first. New completions follow in order
  of their **previous** cutoffs, with the same tie rules as polling.
  An earlier timeout still reports 110. Cancellation wins a tie at the
  current tick. Repeating the call returns zero until more jobs arrive.
  Later submissions can run normally.
* `schedule_completed(s)` peeks at the oldest unjoined completion.
  `schedule_completed_after(s, job)` peeks at the next one. Both give
  error 11 at the end. Read the successor before joining the current job.
* `schedule_outcome(s, job)` reads a terminal job's
  `ScheduleOutcome.Success(value)`, `Failure(code)` or `Stopped(reason)`.
  Application errors can use 110 or 125 without ambiguity.
  `schedule_join(s, job)` returns that same outcome and consumes the
  job exactly once, freeing its slot and invalidating every copy of
  the reference. Release a scoped job before joining it.

## Release each job's resources

Add `../owned/table.oil ../owned/owner.oil ../tasks/scope.oil scope.oil`
after `schedule.oil`. This adapter uses the existing [task scopes](../tasks/#task-scopes-for-owned-storage).
Ordinary and scoped jobs can share one scheduler.

1. Create an [ownership table](../owned/) with `own_new`. For each
   scoped job, reserve `task_scope_cells(capacity)` cells, equal to
   `5 + capacity` for 1 through 1,023 handles. Start with a zero first
   cell. Pass `ScheduleScope(start, table, capacity)` as the last argument
   to `schedule_after_scoped` or `schedule_at_scoped`, following the
   usual submission arguments. The scheduler checks the table and scope
   against each other and its entire workspace. Keep separate scopes and
   unrelated storage disjoint, including packed bytes.
2. For an active job, `schedule_alloc(s, job, words)` creates an owner
   and `schedule_borrow(s, job, owner, exclusive)` creates a shared
   (`false`) or mutable (`true`) loan. Each success uses one scope entry
   and one table descriptor. Use the returned handle with the table's
   accessors. Keep the table live. Leave release of those handles to
   the scheduler and avoid moving owners or resetting the table.
3. Finish, expire or cancel the job. Check `schedule_outcome(s, job)`
   and `schedule_release(s, job)` independently. Release visits all
   entries in reverse acquisition order and reports the first error
   for **that job**. A clean pass returns `ok(0)`, detaches the scope
   and permits immediate scope reuse. Repeating release before join
   returns `ok(0)`, as does releasing an ordinary terminal job.
4. A failed release keeps the original outcome, tag and queue position.
   Join clean jobs and continue to other completions with
   `schedule_completed_after`. For error 6, end any outstanding loan on
   the busy owner and retry release. Error 4 reports a handle consumed
   outside the scope. A retry skips stale entries and prior successes,
   leaving replacements alone. Join after a clean pass.

The [group tests](tests/group.oil) show a failed write and a blocked
release on the same job. A peer expires and reports a stale handle in
the same drain. Cleanup is explicit. A trap, process exit or early
return can skip it. The driver remains responsible for resources
acquired outside these calls.

## Work bounds and errors

The budget covers automatic scheduling actions. Explicit calls such as
submission, early wake, cancellation, release and join consume no credits. The
driver must bound these calls and its own handler work. Scheduling is
cooperative and cannot interrupt a handler. Initialization is linear in
capacity. Inserting a new wake or cutoff scans backward over later
entries, taking constant time for nondecreasing insertions and linear
time in the worst case. Polling, immediate single-job cancellation,
completion, joining and deadline queries take constant time.
Group cancellation takes one iteration per unjoined job, at most
419,428, with no extra storage. Each release scans only that job's
recorded handles. The adapter in
[queue.oil](queue.oil) uses the task slot layout and queue helpers to
park a new job and promote just one due timer per credit.

| Error | Meaning |
| ---: | --- |
| 4, 6 | Stale owned handle or busy owner during release. Acquisitions also propagate [owned errors](../owned/). |
| 11 | Full scheduler or scope, no more completions or no next deadline |
| 16 | Occupied storage, open turn during begin, poll or deadline query, pending scope on join, or incompatible job state |
| 22 | Invalid scheduler, layout or capacity, backward sample or backdated cancellation |
| 75 | Out-of-range tick, duration sum, work count, tag or outcome, or exhausted generation |
| 115 | Outcome, successor, release or join requested before completion |
| 116 | Unknown, foreign or already joined job |

## Verify

Run `bootstrap/lib/schedule/verify.sh` from the repository root. It builds
both Linux targets with `--strict-borrows` and `--map` and runs the host.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute
emulator path to run both targets and compare images and maps from both
seeds byte for byte.

The core, capacity and replay suites also enable `--must-use`. The
checker rejects missing effects, incorrect handle and payload types,
out-of-range fields, dropped delivery results, early returns that
skip reading an outcome and writes during a slice loan. The group
suite and replica example include [owned storage](../owned/owner.oil).
That dependency still fails `--must-use` in `own_finish` on a failed
loan release, even for programs that never call it.

The [boundary suite](tests/core.oil) includes counter exhaustion, clock
overflow, stale references, delivery error precedence, cancellation races
and 10,000 single-credit turns. The [capacity test](tests/capacity.oil)
fills all 419,428 slots, drains a simultaneous expiry, then refills
and cancels the entire group.
The [group tests](tests/group.oil) cover cancellation before, during and
after a turn, cutoff order, separate release errors, partial retries,
workspace boundaries and reuse of scopes, owners, slots and schedulers.
The [calendar replay](tests/replay.oil)
checks 49,152 polls against a linear scan near zero and the maximum tick,
including early wakes, changing cutoffs, replenishment and slot reuse.
All inputs and time samples are deterministic.
