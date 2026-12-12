# Cooperative task groups

Pass [tasks.oil](tasks.oil) before your program to a
[Linux seed](../../README.md). The scheduler runs inside the caller's
event loop. Each poll hands the caller at most one task. The caller
executes a bounded step, records the next state and polls again. There
are no threads, background callbacks or automatic context switches.
A blocking call holds up the whole loop.

For a streaming example, the [UTF-8 workers](../../examples/workers/)
pair a task group with a bounded [channel](../channel/). Workers wake
the reader when space becomes available. The [lookup example](examples/lookup.oil)
uses [task scopes](#task-scopes-for-owned-storage) to release loans after
success, a failed lookup and a timeout.

## Try a file search

[First-zero](examples/first-zero.oil) reports the path and zero-based
offset of the earliest NUL byte across one to eight regular files of up
to 256 KiB each. Ties favor the earlier argument. From the project root
on Linux x64 or ARM64, run

```sh
cd bootstrap/lib/tasks
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d)
"../../seeds/oil-$target" build --strict-borrows --must-use tasks.oil \
    examples/first-zero.oil -o "$d/first-zero"
printf 'long\0' >"$d/a"
printf 'hi\0' >"$d/b"
"$d/first-zero" "$d/a" "$d/b"
```

The second path wins at offset 2. One task owns each file. It loads the
file synchronously on its first turn and examines up to 4096 bytes per
turn. A virtual tick represents one byte per file. Each task sleeps
until the next block or the exact tick of its match. This lets a later
argument win when its match occurs earlier in the same block. The winner
cancels the other searches and the loop joins every task.

Exit status 0 means a match, 1 means no match and 2 means invalid
arguments or a read failure. Reads happen at tick zero before any match
can win. The first read error stops the search and reports the path and
error number.

## Storage and ownership

All public calls return a bootstrap `result`. Arguments are `u64` except
the `result` passed to `task_finish` and the `bool` passed to `task_borrow`.
The size planners `task_cells` and `task_scope_cells` are pure.
All other calls require `needs { native }`. The caller controls any
additional effects, including clock and I/O access.

* `task_cells(capacity)` returns the required number of workspace cells,
  `13 + 6 * capacity`. Capacity must be 1 through 699048.
* `task_group(start, capacity)` initializes that span and returns the
  group handle `g`. Zero is a valid group handle. Keep the entire span
  private to this group and disjoint from all other live storage,
  including packed bytes. The library checks workspace bounds and
  trusts the contents of its reserved cells.
* `task_spawn(g, tag)` returns a positive task handle `t` and appends it
  to the ready queue. Use the tag to identify caller-owned state such
  as a buffer, argument or application record. Each task holds one slot
  through completion until joined. At capacity, spawn returns `err(11)`
  without replacing any task.
* `task_count(g)` counts all unjoined tasks. `task_tag(g, t)` returns
  the original tag. `task_state(g, t)` gives the current state code.

| Code | State | Next action |
|---|---|---|
| 1 | Ready | Wait for dispatch or cancel |
| 2 | Running | Yield, sleep, finish or cancel |
| 3 | Sleeping | Wait for the timer, wake early or cancel |
| 4 | Succeeded | Join for the success value |
| 5 | Failed | Join for the application error |
| 6 | Cancelled | Join for the cancellation reason |

A task handle includes a 41-bit serial and its slot address. Joined
handles stay stale when the slot is reused. Reopening an empty group at
the same start resets the clock and queues and retains the serial.
Discard all handles before repurposing or overwriting group storage.
Serial exhaustion rejects further spawns instead of wrapping.

## Drive the loop

1. Drain completed tasks with `task_completed` and `task_join` or
   `task_join_scoped`. If `task_count(g)` is zero, every task has been joined.
2. Call `task_next(g, now)` with nondecreasing ticks. It appends all
   expired timers to the ready queue in deadline order, with ties in
   sleep order. It removes the oldest ready task and returns its handle.
   An idle poll returns `ok(0)` and still advances the clock.
3. Execute one bounded step for the returned task. End the turn with
   `task_yield(g, t)` to rejoin the ready queue at the back,
   `task_sleep_until(g, t, at)` to wait until an absolute tick, or
   `task_finish(g, t, outcome)` to record an `ok(value)` or `err(code)`.
   Each returns `ok(0)`. Sleeping at or before the last poll tick
   behaves like yielding.

`task_finish` consumes the step's result on every path. Its return value
reports delivery. For example, delivering `err(5)` to a running task
returns `ok(0)`, sets state 5 and leaves payload 5 for the join. Pass
the whole step result to `task_finish` and check the delivery result.
Applying `try` to the step first could skip delivery on an error.

An invalid group gives `err(22)`, an unknown or stale task gives
`err(116)` and a live handle outside its running turn gives `err(16)`.
On any of these errors the supplied outcome goes unrecorded. The
current turn, queued completions and any prior outcome stay intact.

`task_deadline(g)` returns the last poll tick if work is ready, the
earliest timer tick if all active tasks are sleeping, or `err(11)` if
neither exists. A simulation can poll directly at that tick. For real
time, use `monotonic_ms()` and combine the timer with the application's
own I/O wait. `task_wake(g, t)` moves a sleeping task to the back of the
ready queue and returns `ok(1)`. A repeated wake of a ready task returns
`ok(0)` without adding a duplicate.

## Cancellation, deadlines and joining

`task_cancel(g, t, reason)` returns `ok(1)` on the first cancellation and
`ok(0)` for any terminal task. Cancelling a running task ends its turn.
The application must then stop executing that step. Cancellation cannot
interrupt a syscall or undo a side effect. `task_cancel_all(g, reason)`
cancels all currently active tasks in ascending slot order and returns
the number changed. Existing outcomes are preserved. New tasks may be
spawned when slots are available.

`task_next_until(g, now, deadline)` polls normally before the exclusive
deadline. At or past that tick, a valid poll advances the clock, cancels
all active tasks with reason 110 and returns `err(110)`. This takes
precedence over ready work and timers due at the same tick. Zero expires
immediately. Supply the deadline on every poll and cap any external wait
at the earlier of the deadline and `task_deadline(g)`. Match the timeout
and drain completions before leaving the loop. An unchecked early return
here would skip cleanup.

`task_completed(g)` peeks at the oldest terminal task, or returns
`ok(0)` for an empty completion queue. Read its tag and state before
joining. `task_join(g, t)` consumes a terminal task without a pending
scope, returns `ok(payload)` for all three terminal states and releases
its slot.
The state distinguishes a success value, an application error and a
cancellation reason even when their numeric values coincide. A second
join fails with `err(116)`. For resources managed by the application,
use the saved tag after a successful join to close a resource once.

## Task scopes for owned storage

Add [scope.oil](scope.oil) and the [owned storage](../owned/) table and
owner modules to keep allocations and loans across turns. The driver
explicitly calls cleanup or a scoped join. The compiler does no unwinding,
and a trap or process exit can skip cleanup. File handles and other
resources acquired outside these calls remain the caller's responsibility.

Run this from the project root on Linux x64, substituting
`oil-linux-arm64` on ARM64.

```sh
cd bootstrap/lib/tasks
d=$(mktemp -d)
../../seeds/oil-linux-x64 build --strict-borrows tasks.oil \
    ../owned/table.oil ../owned/owner.oil scope.oil examples/lookup.oil -o "$d/lookup"
"$d/lookup"
```

The example prints `value 17`, `error 5` and `cancelled 110`, then releases
the shared allocation. Each lookup borrowed it until that task's join.

1. Create a table with `own_new`. Reserve `task_scope_cells(capacity)`
   cells per live scope, or `5 + capacity` for 1–1023 handles. Both owners
   and loans count. Each also consumes a descriptor in the table.
2. Call `task_spawn_scoped(g, tag, start, table, capacity)`. The first cell
   at `start` must be zero. Keep the entire span private through successful
   cleanup. The library checks workspace bounds and overlap with the group
   and table. The caller must keep different scopes and other storage
   disjoint. Ordinary and scoped tasks can share a group.
3. For an active scoped task, `task_alloc(g, t, words)` creates a raw owner.
   `task_borrow(g, t, owner, exclusive)` takes a shared loan for `false` or
   a mutable loan for `true`. The owner can belong to the caller. Use the
   returned handles with the table's usual accessors. Failed acquisitions
   leave the stack untouched. Keep the table live. Do not move or release
   tracked owners, end tracked loans or reset the table before cleanup.
4. Pass the step's result to `task_finish`, including any error returned by
   `try` inside the step. On every terminal path, `task_join_scoped(g, t)`
   attempts all releases in reverse acquisition order before joining.
   It also works for ordinary tasks. Plain `task_join` returns `err(16)`
   while a scope remains attached.

To separate cleanup from joining, call `task_cleanup(g, t)` on a terminal
task or `task_cleanup_all(g)` on all terminal tasks in ascending slot
order. Both return `ok(0)` on success. Active tasks survive a group cleanup.
Neither call consumes outcomes or changes completion order. Repeated
cleanup before join is harmless.

A cleanup error leaves the task queued with its original state and payload.
Every entry still gets an attempt and the first error is returned.
Successful releases never repeat. For `err(6)`, end the outstanding
external loan and retry cleanup or scoped join. A handle consumed outside
the scope gives `err(4)` once. Retrying skips that stale handle and leaves
any replacement alone. See the [failure and retry tests](tests/scope.oil).

## Bounds and errors

All ticks, tags and payloads fit 63 bits, including zero. Initialization,
group cancellation and timeout take time linear in capacity. Timer insertion
scans backward through later deadlines. Increasing deadlines append in
constant time. Polling takes constant time plus the number of timers
promoted. Other base operations take constant time. Scoped acquisitions
add constant work to the underlying [owned operations](../owned/).
Cleanup scans the recorded handles once, plus the group slots for
`task_cleanup_all`. Acquisition and cleanup propagate owned errors.

| Error | Meaning |
|---|---|
| 11 | Group or scope full, or no next poll deadline |
| 16 | Occupied group or scope, polling or querying a deadline during a turn, pending scope on plain join, or incompatible task state |
| 22 | Invalid group, scope layout, table at spawn, dimensions or tick, or clock moving backward |
| 75 | Oversized tag or reason, or exhausted serial |
| 110 | Poll reached the supplied deadline and cancelled active tasks |
| 115 | Join or individual cleanup attempted before completion |
| 116 | Unknown, foreign or already joined task |

## Verification

Run `bootstrap/lib/tasks/verify.sh` from the repository root. It builds
both Linux targets with maps and runs the host. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to an absolute emulator path to execute both
seeds and both targets and compare images and maps byte for byte.

The base suite and file search build with `--strict-borrows --must-use`.
The [delivery tests](tests/tasks.oil) pass successful and failed reads
from a borrowed slice. The checker rejects a write during the loan,
an unread delivery status and a helper that can return before reading
the step result. The scope suite and lookup example use `--strict-borrows`.
Adding `--must-use` to those bundles currently reports an unread
`outcome` on the failed loan release path in
[`own_finish`](../owned/owner.oil), even though neither calls it.

The suite checks capability and type diagnostics, storage limits, stale
handles, fairness, timer ties, failed and cancelled tasks, scoped release
and retries, deadline ties and both examples' output and exit status.
A [20,000-turn replay](tests/replay.oil) also compares the
scheduler with an independent linear scan of a reference calendar.
