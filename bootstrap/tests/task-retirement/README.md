# Scoped task retirement on Linux

Run from the repository root with Bash, Python 3.8+ and an executable
temporary directory.

```sh
bootstrap/tests/task-retirement/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/task-retirement/verify.sh --both
```

On Linux ARM64 set `QEMU_X86_64` instead. The [verifier](verify.py)
checks the seed hashes and runs `check --json --all` and `build` with
`--must-use --strict-borrows`. The host builds both Linux targets and
runs its own. With QEMU the guest seed also builds both targets. Images
and maps must match byte for byte per target, and both programs must run.
Use `--both` to make guest execution mandatory. Each trace gets a fresh
process, a five-second timeout and checks for exit zero and empty stderr.

## What decides a pass

The [Oil probe](probe.oil) submits two jobs to the real
[scheduler](../../lib/schedule/) with [task scopes](../../lib/tasks/)
and an [ownership table](../../lib/owned/). It keeps the returned
references and handle copies outside library storage. After every action
it prints the return value, pending count, budget, next deadline,
completion head, both tags, outcomes and successors, reads through
all acquired handles and a cumulative poll count. It never reads library
workspace directly.

The [Python model](model.py) predicts these observations before execution.
It sorts active jobs by effective cutoff and insertion order, tracks
turns and completions, and represents each scope by sets of issued, live
and pending handles. A reader outside the scope can block the scratch
owner while the other handles retire. A stale entry reports an error
once. The first error follows reverse acquisition order. Only a clean
pass permits a join. Neither the model nor the probe consumes the
[cancellation example](../../examples/cancel-group/) or its expected trace.

The verifier counts transitions from a readable value to error 4 by job
and handle. Every tracked handle must retire once or be an explicitly
expected blocked owner. Each clean job must join once with its original
outcome and no live tracked handles. Another join must fail with 116.
The 662 fully drained traces then reoccupy both slots, both scopes, all
three payload words and all nine descriptors at once without resetting
storage. Old handles and references must stay stale. The refill jobs
and caller-owned resources have separate checks and are excluded from
the counts below.

## When a reader never releases

The caller needs a poll limit even with a finite scheduler budget.
`Idle` and `Exhausted` consume no credits. The probe's `retry j n` loop
makes at most `n` calls to `schedule_next`. Each round polls once, then
requests cancellation, release and join for job `j` in that order.
Only a busy join (16) permits another round. The model predicts each
action before running the probe. The poll counter includes calls whose
result the caller might discard.

The suite runs 96 pairs of traces. Job 0 or 1 succeeds, fails, times
out, receives immediate or scheduled cancellation, or stops in a group
cancellation. The last case pins both owners. With one blocked owner,
the peer wakes, runs, gets cancelled and joins behind the blocked head.
At the maximum tick the caller grants zero or three credits and allows
0, 1, 8 or 64 more polls per blocked job.

* The first run ends with the readers still held. Release keeps returning
  6, the scoped loans stay stale and each owner and reader stay readable.
  The completion keeps its outcome and queue position. No blocked job
  can join, and the scheduler has no active deadline.
* The second run repeats that prefix and ends the readers one at a time,
  starting with the successor when both jobs are blocked. Join must
  still fail until release succeeds. The next retry stops after one
  poll even with 64 allowed. All storage must pass the refill check.

## Coverage and bounds

The [758 deterministic traces](cases.py) matched on Linux x64 and QEMU
ARM64. Each target ran 48,548 actions including 11,766 polls. In each
trace the two original jobs use at most three scope entries each, 573
actions total, 138 polls and 73 release calls per job including stale
calls. Each poll can charge at most one credit.

| Observation per target | Count |
| --- | ---: |
| Failed setups after zero, one, two or three acquisitions | 16 |
| Joins returning success | 85 |
| Joins returning application failure | 60 |
| Joins returning timeout (110) | 584 |
| Joins returning cancellation (125) | 675 |
| Handles retired by scoped cleanup | 4,356 |
| Tracked loans ended early by the caller | 56 |
| Owners still held at the end of a trace | 112 |

* Setup exercises conflicting loans, payload exhaustion and scope
  exhaustion. A failed `try` leaves its acquired prefix visible. The
  driver explicitly cancels and drains both submissions.
* A real read succeeds or returns early on a bounds error. Direct
  deliveries also exercise zero, 110, 125, the largest 63-bit payload
  and oversize rejection. Delivery, cleanup and join results stay separate.
* The 432-case timing grid varies the first wake, timeout, scheduled
  cancellation, sample tick and first action. It includes a late sample,
  exact ties, zero credit, repeated polls and an existing peer cutoff.
  Other cases cancel a running job, revise a sleeper's cutoff, retry
  while a peer runs or join a peer while cleanup is blocked.
* Outside readers can keep both owners busy. Ending either tracked loan
  early and borrowing again tests error priority, partial progress,
  repeated cleanup and preservation of the replacement.

These are bounded cooperative runs with simulated ticks. They observe
public effects, so a redundant internal call with no visible effect
can escape detection. A reader held for the whole run tests a finite
prefix only. These tests cannot establish eventual cleanup and do not
cover arbitrary schedules, real time, preemption, traps or process exit.

## Replay a discrepancy

```sh
bootstrap/tests/task-retirement/verify.sh --replay '0 1 0 1, setup 0 0, begin 0 1, poll, read 0 1, release 0, join 0'
bootstrap/tests/task-retirement/verify.sh --replay '0 3 0 3, setup 0 0, pin 0, all, begin 0 1, retry 0 2, unpin 0, retry 0 64, join 0'
```

The first four numbers give delay and timeout for job 0, then job 1.
Commands are comma-separated. A prefix may end before the final drain.
The first example returns `failure=5` at join. The second takes three
idle polls, joins once with `stopped=125` and rejects a duplicate join
with `!116`. In the trace, `!n` means API error, a plain number means
success and `-` means no handle was acquired.

| Command | Meaning |
| --- | --- |
| `setup j mode` | Borrow input, allocate scratch and borrow scratch. Mode 0 completes. Modes 1–4 fail after 0–3 acquisitions. Mode 1 needs a peer reader. |
| `pin j`, `unpin j` | Hold or end an external scratch reader. |
| `replace j slot`, `drop j` | End input loan 0 or scratch view 2 early and borrow input again, or end that replacement. |
| `begin tick credits`, `poll`, `sleep j tick` | Set the batch, request an event or end a turn with an absolute wake. |
| `read j index`, `success j n`, `failure j n` | Deliver the read result or an explicit tagged result. |
| `at j tick`, `cancel j`, `all` | Request cancellation at a tick, now or for all active jobs now. |
| `release j`, `join j`, `reuse` | Attempt cleanup, consume an outcome or perform the final refill. |
| `retry j n` | Allow 0–64 rounds of poll, cancel, release and join. Zero performs no actions. |

On disagreement the verifier prints the first differing field and a
replay. It greedily deletes commands and tries lowering initial times,
batch ticks and secondary arguments to 0 or 1. Each accepted edit must
rerun with the same operation, field, expected value and actual value.
Reduction stops at a local minimum within this grammar. A process
timeout reports the original replay immediately.

Eight controls compile temporary copies of a library or the probe.
Both the original and reduced inputs must pass on unmodified sources.
The controls expose a leaked owner, a repeated stale error, a lost join
payload, a wrong cancellation tie, an idle poll charging credit, a
forgotten busy owner, an extra uncharged poll and a duplicate successful
join. Compilation failure cannot satisfy a control.
