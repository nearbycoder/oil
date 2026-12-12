# Live scoped deadlines on Linux

Run from the repository root with Bash, Python 3.8+ and an executable
temporary directory.

```sh
bootstrap/tests/live-deadlines/verify.sh
bootstrap/tests/live-deadlines/verify.sh --control-only
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/live-deadlines/verify.sh --both --trace
```

The [verifier](verify.py) checks the host seed hash, runs the JSON check
with `--all --must-use --strict-borrows` and builds both Linux ELFs with
both policies. By default it runs the host. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to run the guest too. This also checks the guest
seed and compares images and maps built by both seeds byte for byte per
target. Use `--both` to require both executions.

Every case runs in a fresh process and must exit zero with empty stderr.
A 30-second hang guard kills and reaps a stuck compiler or probe. The
temporary build directory is removed on success, failure or timeout.
The probe uses no sockets, files, threads or external time service.

## What the clock measures

The [Oil probe](probe.oil) supplies samples to the [scheduler](../../lib/schedule/).
The default run checks the same cases twice.

* The deterministic control supplies ticks 1000, 1005 and 1010. It lands
  exactly on both cutoffs. Use `--control-only` to skip live waits.
* The live run starts each interval with [deadline_start(5)](../../lib/deadline/clock.oil).
  It calls `deadline_sample` against that fixed cutoff, yielding the CPU
  between early samples for up to one million iterations. It samples
  again and passes the actual tick to `schedule_begin`. Both helpers use
  [monotonic_ms](../../oil.oil), Linux `clock_gettime(CLOCK_MONOTONIC)`
  truncated to whole milliseconds. Under QEMU user mode this observes
  the Linux host clock. Python brackets each process with
  `clock_gettime_ns(CLOCK_MONOTONIC) // 1_000_000`.

With `--trace`, each pair prints two rows of `start cutoff sample outcome`
followed by `blocked` or `drained`. Each cutoff must equal its start plus
five ticks. Samples must reach or pass the cutoff, remain in order and
fall within the enclosing clock readings. Equal adjacent ticks and late
resumption are valid. The initial idle poll uses the saved start tick
even if setup took longer than five ticks. These checks measure neither
dispatch latency nor a minimum duration of five full milliseconds.
Scheduling is cooperative and time changes only at batch boundaries.

## Outcomes and cleanup

Each job wakes at its five-tick cutoff. Read jobs have a separate
60-second expiry, longer than the hang guard. The other jobs must stop
before their wake can dispatch. The verifier pairs success with timeout
and failure with cancellation, in both orders.

| Case | Required observation |
| --- | --- |
| Success | Ready, run and read word 0 through a scoped loan. Success carries 41 for the first job or 42 for its peer. |
| Failure | Ready, run and read word 1 of a one-word allocation. Delivery succeeds and the job reports failure 5. |
| Timeout | Wake and expiry coincide. The scheduler reports stopped 110. |
| Cancellation | A scheduled cancellation ties expiry. The first request changes the cause, a duplicate changes nothing and the job reports stopped 125. |

An outside shared reader holds the first job's owner. Four explicit
release attempts span the peer's setup, deadline and join. Each returns
busy (6). The [task scope](../../lib/tasks/scope.oil) retires its loan
on the first attempt. Its owner and the outside reader stay readable,
writes fail, join returns 16 and the original outcome stays at the head.
The peer reuses the freed descriptor and joins behind that head.

* **Held** ends the process with the reader, owner and unjoined
  completion still present. No active deadline remains.
* **Late** ends the outside loan once. A second end fails with 4.
  Only a clean retry permits the first job to join. Two replacements
  then fill both slots, both scopes, all four descriptors and both
  payload words without resetting storage. Old handles stay stale.
  Group cancellation stops one running and one sleeping replacement,
  and both drain.

Each mode on each target checks eight traces, four observations of
each outcome, 12 joins and 28 scoped handle retirements. Four owners
remain blocked and four outside readers end late. These totals exclude
the four refill checks. A retirement is an observed change from a
readable handle to stale (4). Repeating a clean release must succeed
without reviving anything. Join must preserve the outcome and a second
join or release after join must fail with 116.

The checks observe public state changes. They cannot count redundant
internal calls with no visible effect. The held runs cover a finite
prefix of a reader that never releases. They establish no eventual
cleanup guarantee, including after a trap or process exit. For a larger
deterministic model see [task retirement](../task-retirement/).
