# FX-1 · Transit subscriber exits

From the repository root on Linux x64 or ARM64, use Bash, Python 3.8+
and an executable temporary directory.

```sh
fx=bootstrap/tests/resource-exits
work=$(mktemp -d)
"$fx/verify.sh" --trace timeout --report "$work/exits.json"
QEMU_AARCH64=/path/to/qemu-aarch64 "$fx/verify.sh" --both
```

On ARM64 set `QEMU_X86_64` instead. The [verifier](verify.py) checks the
Linux seeds against [SHA256SUMS](../../SHA256SUMS), uses
`check --json --all` and `build --map NEW` with `--must-use --strict-borrows`,
and builds both targets. By default it runs the host. With QEMU it runs
both targets and requires both compilers to produce identical images and
maps per target. Use `--both` to require that coverage. The optional new
JSON file records seed and image hashes, execution modes, flags, observed
traces and detected mutations. Each trace must agree byte for byte across
two fresh processes and across executed targets.

## Workload and exit injection

The [Oil probe](probe.oil) saves a real duplicate of stdin. A scoped
publisher (task tag 1) owns route 42, borrows it and queues a one-byte
update. A second send hits the limit of the [channel](../../lib/channel/).
During that turn the publisher spawns a scoped subscriber (tag 2) and
sleeps until tick 9. The subscriber borrows the publisher's route,
allocates a snapshot and borrows the snapshot. That cross-scope loan
prevents the publisher from releasing its owner first.

The [oracle](oracle.py) starts each process with one mode argument and a
nonblocking Linux pipe on stdin. It feeds and closes the pipe before
launch for a request or EOF, or holds the empty pipe open for a stall.
The input byte selects a stop. The same `normal` code path handles five
different inputs. Ticks come from the driver, independent of elapsed time.

| Case | Mode | Input or injection | Typed result as printed |
| --- | --- | --- | --- |
| success | normal | Stop 0 receives the pending route | `ok 42` |
| early-return | normal | Byte 255 unsubscribes before receive | `ok 0` |
| early-try | normal | Stop 1 fails a bounds check through `try` | `bad-stop 5` |
| disconnect | normal | EOF before the first byte | `disconnect 61` |
| timeout | normal | Reads would block at 0 and 3, deadline at 5 | `timeout 110` |
| deadline-tie | tie | Deadline wins over retry at 3 | `timeout 110` |
| cancel | cancel | Cancel the sleeping subscriber at 2 | `cancelled 125` |
| loan-conflict | loan | Exclusive loan conflicts with publisher's reader | `setup 6` |
| no-storage | storage | Two words requested with one free | `setup 3` |
| scope-full | scope | Only two subscriber entries available | `setup 11` |
| descriptor-busy | descriptor | Second stdin save hits the occupied slot | `setup 16` |

The last four exits fail after zero through three successful subscriber
acquisitions. All paths drain the child before the parent. A group deadline
cancels both tasks. Otherwise the driver wakes the parent after joining
the child. A stalled read returns `err(TransitError.Timeout(110))` from
`serve`. A cancelled subscriber and a failed setup have separate variants.
The driver discards any pending update, restores stdin and checks the saved
descriptor slot by saving and restoring again.

## Reuse for FX-2

Run the same executable oracle against an instrumented candidate that
accepts the modes and pipe above. It needs only Python and the executable.

```sh
bootstrap/tests/resource-exits/oracle.py /path/to/fx2-probe
bootstrap/tests/resource-exits/oracle.py --case timeout --trace /path/to/fx2-probe
bootstrap/tests/resource-exits/oracle.py "$QEMU_AARCH64" /path/to/arm64-probe
```

Use `verify.sh --trace CASE` to see the complete line protocol for one
exit. The oracle predicts these rows before running the candidate. It
uses an abstract stack of named resources, one pending frame and a
calendar of retry and cutoff ticks. Each process must exit zero with empty
stderr within five seconds. A mismatch reports the first differing event.

* `poll TICK TAG` records dispatch, with zero for idle. `!N` denotes an
  API error throughout. `done TAG STATE` records success (4), failure (5)
  or cancellation (6) separately from the payload in `join`.
* `take NAME HANDLE` binds a fresh positive 63-bit ID. A failed take
  binds nothing. `drop owner HANDLE STATUS` and `drop loan HANDLE STATUS`
  report every release attempt, including ignored errors. The oracle
  permits different handle encodings and checks identity, order, status
  and multiplicity. Only the successful acquisition prefix can unwind.
* `counts STAGE OWNERS LOANS TASKS HEAD DUE MESSAGES BYTES STATE` uses
  public handle reads, the unjoined count, completion head tag, next
  scheduler deadline and channel observations. A drained group has
  zero tasks, head zero and `!11` for the deadline. The empty terminal
  channel is closed (1) after delivery or cancelled (2) after abandonment.
* After the service result, task 3 reuses the group and scope storage.
  It occupies both payload words and all five ownership descriptors at
  once without resetting the table. It must also drain cleanly.

The test build renames only the definitions of `own_end` and `own_release`
in a temporary copy of [owner.oil](../../lib/owned/owner.oil).
[Hooks](hooks.oil) record the underlying calls and preserve their results
and effects. The probe flushes the records after cleanup, after scoped join
and at counts. Removing just the drop rows must reproduce the unmodified
library run. A second cleanup happens inside the scoped join, and another
join must reject the stale task.

The eleven compiled mutations cover a leaked owner, an ignored second
loan release, release after failed acquisition, a hidden reservation,
wrong unwind order, skipped early error, lost timeout reason, wrong error
variant, retained task count, queued frame and saved descriptor. Each must
exit normally and fail at its specified event.

These tests cover bounded cooperative schedules on Linux. The 0.2 driver
explicitly drains the scopes. The oracle observes the instrumented release
APIs and public resource state. It does not prove automatic unwinding,
kernel descriptor accounting, fairness, trap recovery or network behavior.
