# Cancelling a batch of hex decoders

[Seven jobs](main.oil) each decode one byte, one hex digit per turn.
Before the first poll, each job borrows the input and allocates one word
of scratch space through its [scheduler scope](../../lib/schedule/).
Cancellation can leave two handles to release even if the job never ran.
An error during setup can leave just one, or an empty scope.

## Run

From the repository root in Bash on Linux x64 or ARM64, run

```bash
(
    cd bootstrap/examples/cancel-group
    case "$(uname -m)" in
        x86_64) target=linux-x64 ;;
        aarch64) target=linux-arm64 ;;
    esac
    d=$(mktemp -d)
    trap 'rm -rf -- "$d"' EXIT
    "../../seeds/oil-$target" build --strict-borrows --must-use --map "$d/decode.map" \
        ../../lib/ascii.oil ../../lib/tasks/tasks.oil ../../lib/deadline/deadline.oil \
        ../../lib/schedule/schedule.oil ../../lib/owned/{table,owner}.oil \
        ../../lib/tasks/scope.oil ../../lib/schedule/scope.oil main.oil \
        -o "$d/decode" --target "$target"
    "$d/decode"
)
```

The [trace](expected.txt) shows three decodes and two failed starts on the
same scheduler, scopes and [ownership table](../../lib/owned/). The driver
fixes one bad digit between decodes. Each decode withdraws job 6 before
its first turn.

| Start tick | Input | What happens |
| ---: | --- | --- |
| 0 | `?a10200x00ff60` | Job 0 rejects `?` with error 84 and cancels five ready siblings. |
| 5 | Exclusive writer | The first input loan fails with 6. Job 0 joins with zero retirements. The writer still works. |
| 6 | Four words reserved | Job 3 borrows input but runs out of scratch space (3). All four jobs join and give back seven handles. |
| 10 | `2a10200x00ff60` | Job 0 finishes with 42. Job 1 times out at 12. At 13, job 2's scheduled cancellation wins a tie with its timeout. At 14, job 3 rejects `x` and cancels ready job 4 and sleeping job 5. |
| 20 | `2a10200f00ff60` | The same deadlines apply. Jobs 3, 4 and 5 now finish with 15, 0 and 255. |

Each turn checks that reentering `schedule_begin` fails with 16.
Repeating a cancellation changes nothing. A stop reason of 110 means
timeout and 125 means cancellation.

## Roll back a failed start

`submit` records each handle before the next acquisition can fail.
By the time `try` propagates a borrow or allocation error, the scheduler
already has the job. The caller, `start_group`, cancels the whole group
and drains every submitted scope before returning the original error.
Both failed starts take zero polls. The caller retains its own writer
or reservation and releases it separately.

## Read the cleanup trace

[Cleanup](cleanup.oil) saves the next completion before trying to release
and join the current job. In the batch starting at tick 10, four jobs
need a retry. The other three join on the first pass. Follow the timeout
and the tied cancellation through all three passes.

```text
pass=1 job=1 stopped=110 cleanup=6 retired=1 joined=0
pass=1 job=2 stopped=125 cleanup=6 retired=1 joined=0
pass=2 job=1 stopped=110 cleanup=6 retired=0 joined=0
pass=2 job=2 stopped=125 cleanup=6 retired=0 joined=0
pass=3 job=1 stopped=110 cleanup=ok retired=1 joined=1
pass=3 job=2 stopped=125 cleanup=ok retired=1 joined=1
```

* Readers keep the scratch owners of jobs 0, 1 and 2 busy (6). The
  first pass still ends all three input loans. Job 0's reader reads
  42 and ends its loan before pass two. The other readers stay through
  pass two, check the saved high digits and end their loans. Only the
  scratch owners remain for pass three. Both stop reasons survive.
* The driver deliberately ends job 3's input loan early and reuses
  its descriptor. Cleanup reports the stale handle (4) and releases
  the scratch owner. The retry detaches the scope with zero retirements.
  The original decoder error (84) survives and the replacement loan
  remains readable.

## Check exactly-once release

Each job has separate acquired and retired masks. One bit tracks the
loan and another tracks the owner. Before every release, `own_len`
must find precisely the acquired handles that have yet to retire.
Afterward, only a live handle becoming stale (4) contributes to
`retired`. The masks must agree at join. A clean release repeated
before join adds zero. Join fails with 16 while cleanup is pending,
succeeds once and then fails with 116.

The five batches check **26 joins and 49 handle retirements**. Scopes
retire 48 handles and the injected early end accounts for one. After
each batch the driver releases its own resources, reallocates all 21
payload words and fills all 18 descriptors simultaneously. It checks
that the old handles stay stale during reuse. No table reset is needed.

## Bounds and verification

Time is simulated. Each batch takes at most 16 single-credit polls and
three cleanup passes, with at most seven completions per pass and two
entries per scope. The example reserves 321 workspace cells. The checks
observe handle lifetimes for these runs. Cancellation is cooperative.
The driver must end the readers' loans for retries to succeed. Cleanup
is explicit and cannot run after a trap or process exit.

Run `bootstrap/examples/cancel-group/verify.sh` from the repository root.
It checks the example and builds both Linux targets with
`--strict-borrows --must-use`. The host run must exit successfully with
empty stderr and match the complete trace. Four temporary variants skip
rollback, skip the timed-out job's last release, end the cancelled job's
loan twice or omit the early end from accounting. Each must compile and
exit 2 with the expected diagnostic.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute
user-mode emulator path to execute both targets and compare the images
and source maps from both seeds byte for byte.
