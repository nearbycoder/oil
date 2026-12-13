# Nested task scopes (FX-2)

[scope.oil](scope.oil) ties a stack of cooperative [tasks](../tasks/) to
one [ownership table](../owned/). A child can borrow its parent's
allocation. Closing the parent first drains any children still on the
stack, even when the parent is first in the scheduler's completion queue.
Each frame releases its loans and owners in reverse acquisition order.

## Try a lookup

From the repository root in Bash on Linux x64, run the following.
Choose `oil-linux-arm64` on ARM64.

```bash
set -e
out=$(mktemp -d)
oil=bootstrap/seeds/oil-linux-x64
src=(bootstrap/lib/{tasks/tasks,owned/table,owned/owner,tasks/scope,scope/scope}.oil)
flags=(--must-use --strict-borrows)
"$oil" check --json --all "${flags[@]}" "${src[@]}" bootstrap/lib/scope/lookup.oil
"$oil" build "${flags[@]}" "${src[@]}" bootstrap/lib/scope/lookup.oil -o "$out/lookup"
"$out/lookup"
```

[lookup.oil](lookup.oil) prints `value 42`, `error 5` and `pending 0`.
A publisher prepares a reader with a loan, then returns from the
publisher's turn before the reader gets a turn. The same exit handles
a valid index and an out-of-range read.

```oil
let done = try scope_finish(s, running, lookup(s, publisher, index));
```

Pass the **whole body result**. A `try` on `lookup` before the call to
`scope_finish` would bypass the exit on failure. A `try` inside the body
can return early because the caller still receives that result.

## Reserve and enter

* Create a group with `task_group` and a table with `own_new`.
  `scope_stack(group, table, start, cells)` returns a `ScopeStack` in a
  result. Reserve two header cells plus `scope_frame_cells(capacity)`
  for each simultaneous frame. The pure planner returns `ok(7 + capacity)`
  for 1–1023 handles. Two frames of capacities 2 and 3 need 21 cells.
  Reserve one scheduler slot per frame and enough table descriptors
  and payload words for the peak across frames.
* Use a private contiguous span of at least 10 cells with the first
  cell zero. Opening checks workspace bounds and overlap with the group
  and table. Keep separate stacks, packed buffers and other live storage
  disjoint. An empty stack can be reused at different frame sizes.
* `scope_enter(s, parent, tag, capacity)` spawns a scoped task and returns
  its ID. Pass parent zero for a root on an empty stack. Otherwise pass
  the active innermost task. `scope_top(s)` returns that ID directly or
  zero when empty. A failed spawn leaves the previous top unchanged.
* `scope_alloc(s, task, words)` and `scope_borrow(s, task, owner, exclusive)`
  accept only the innermost active task. They reserve a slot before the
  acquisition and record only successes. Use the returned handles with
  `own_get`, `own_set` and `own_len` on `s.table`. A shared loan uses
  `false`, an exclusive loan uses `true`.

All operations except the planner need `native`. Result errors are `u64`.

## Finish, cancel and retry

| When | Call |
| --- | --- |
| End a running turn and consume its outcome immediately | `scope_finish(s, task, body)` delivers the scalar result with `task_finish` and joins |
| Keep the outcome for a driver | Use `task_finish`, `task_cancel` or `task_next_until` on `s.group`. Then call `scope_join(s, task)` on the terminal task |
| Release resources while keeping this completion queued | `scope_cleanup(s, task)` returns `ok(0)`. Repeat safely, then use `scope_join` |

A terminal exit walks down from the innermost frame to the requested
task. It cancels unfinished descendants with reason 125 and consumes
each descendant's completion. Completed descendants keep their original
state and payload until joined. Join a child separately first if you need
its value. Tasks outside this stack are left alone. A group deadline
still cancels every active task in the group, so drain other stacks too.

Both finish and join return `result<ScopeExit, u64>`. On success,
`done.state` is 4 for success, 5 for failure or 6 for cancellation.
`done.value` holds the value, application error or reason respectively.
For example, a group timeout yields state 6 and value 110. The
[transit driver](tests/transit.oil) maps that pair to `TransitError.Timeout(110)`.

An outer `err` reports a delivery, validation or cleanup failure.
Invalid spans or capacities give 22, exhaustion of stack space, handle
entries or task slots gives 11, and an incompatible parent or turn gives 16.
A join on a live task gives 115. A foreign or consumed ID at exit gives
116. [Task](../tasks/) and [owned](../owned/) errors propagate.

When an external loan blocks an owner, cleanup reports 6. The blocked
frame and its ancestors remain on the stack. End the external loan and
retry **`scope_join` on the original task**. A delivered body must not
run again. The task library skips entries already released. A failed
attempt on the busy owner can repeat until it succeeds.

## Verification and limits

Run [verify.sh](verify.sh) with Bash, Python 3.8+ and an executable
temporary directory. On ARM64 set `QEMU_X86_64` instead.

```bash
work=$(mktemp -d)
bootstrap/lib/scope/verify.sh --trace timeout --report "$work/scope.json"
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/lib/scope/verify.sh --both --trace parent-first
```

The verifier checks the [v0.2.0 release hashes](../../../docs/releases/v0.2.0.md),
uses `check --json --all` and `build --map NEW` with both strict flags,
builds Linux x64 and ARM64 and runs the host. With QEMU it also runs the
guest compiler and programs and compares images and maps for each target.
`--both` requires both runs. The optional new JSON file records the compiler
revision, hashes, flags, execution modes and observed traces.

* The unchanged [FX-1 oracle](../../tests/resource-exits/oracle.py) drives
  [all eleven exits](../../tests/resource-exits/README.md) on a nonblocking
  pipe. It checks handle identity, order, status and multiplicity, including
  setup failures after zero through three acquisitions. It checks the
  channel, saved stdin slot, scheduler counts, stale tasks and a full
  refill without resetting the ownership table.
* [Three more exits](tests/retained.oil) use **one outer call** to drain
  three frames. `parent-first` queues the cancelled parent before a
  successful leaf with a sleeping task between them. `failed-take` and
  `retained-return` return the same number through error and success.
  [Join observations](tests/joins.oil) interleave `joined TAG STATE VALUE`
  with [actual releases](../../tests/resource-exits/hooks.oil). Each
  trace must end with no live handles, frames, tasks, completions or
  timers, and all three IDs stale.
* Every trace runs twice with and without hooks. Removing hook rows must
  recover the plain output. Compiled mutations must expose a missed join
  and an attempted release after a failed allocation at the expected events.
  [Contracts](tests/contracts.oil) cover bounds, isolation, stale IDs,
  cleanup retry and closing a middle frame while its parent stays live.

This is an explicit, cooperative Linux API. Keep stack records intact and
discard all copies before repurposing the reserved storage. Use one driver
at a time and a separate stack for independent branches.
Do not move or release tracked handles, reset live storage, or call raw
task cleanup or join on a managed task. The driver owns I/O, channel
shutdown and descriptor restoration. A skipped exit, process termination,
trap or blocking syscall can prevent cleanup. The tests cover bounded
schedules and make no claim about automatic compiler unwinding or fairness.
