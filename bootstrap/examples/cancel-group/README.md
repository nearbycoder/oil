# Cancelling a batch of hex decoders

[Seven jobs](main.oil) each decode one byte, one hex digit per turn.
Before the first poll, every job acquires a shared loan on the input
and a one-word scratch owner through its [scheduler scope](../../lib/schedule/).
Even a job cancelled before it runs has two handles to give back.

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

The [trace](expected.txt) shows three batches on the same scheduler,
scopes and [ownership table](../../lib/owned/). The driver fixes one bad
digit between batches. Job 6 is always withdrawn before its first turn.

| Start tick | Input | What happens |
| ---: | --- | --- |
| 0 | `?a10200x00ff60` | Job 0 rejects `?` with error 84 and cancels five ready siblings. |
| 10 | `2a10200x00ff60` | Job 0 finishes with 42. Job 1 times out at 12. At 13, job 2's scheduled cancellation wins a tie with its timeout. At 14, job 3 rejects `x` and cancels ready job 4 and sleeping job 5. |
| 20 | `2a10200f00ff60` | The same deadlines apply. Jobs 3, 4 and 5 now finish with 15, 0 and 255. |

Each turn checks that reentering `schedule_begin` fails with 16.
Repeating a cancellation changes nothing. A stop reason of 110 means
timeout and 125 means cancellation.

## Read the cleanup trace

[Cleanup](cleanup.oil) saves the next completion before trying to release
and join the current job. In the middle batch, two releases fail. The
other five jobs join on the first pass.

```text
pass=1 job=0 success=42 cleanup=6 retired=1 joined=0
pass=1 job=3 failure=84 cleanup=4 retired=1 joined=0
pass=2 job=0 success=42 cleanup=ok retired=1 joined=1
pass=2 job=3 failure=84 cleanup=ok retired=0 joined=1
```

* A reader holds job 0's scratch owner busy (6). The first pass still
  ends its input loan. The reader reads 42 and ends its loan, so the
  retry can release the owner.
* To demonstrate misuse, the driver ends job 3's input loan early and
  reuses its descriptor for another loan. Cleanup finds the stale handle
  (4) and releases the scratch owner. The retry detaches the scope with
  no more handles to release. The replacement loan remains readable.

`retired` counts handles that changed from live to stale, measured with
`own_len` before and after each operation. Repeating a clean release adds
zero. Each job must retire both handles and join exactly once. Across the
three batches, the scopes retire 41 handles and the injected early end
accounts for one. The driver separately releases the input, reader and
replacement, then reallocates all 21 payload words after each batch.

## Bounds and verification

Time is simulated. Each batch takes at most 16 single-credit polls and
two cleanup passes, with at most seven completions per pass and two
entries per scope. The example reserves 285 workspace cells, including
16 ownership descriptors. Cancellation is cooperative. Cleanup is
explicit and cannot run after a trap or process exit.

Run `bootstrap/examples/cancel-group/verify.sh` from the repository root.
It builds both Linux targets, then checks the host's exit status, empty
stderr and complete trace. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on
ARM64 to an absolute user-mode emulator path to execute both targets
and compare the images and source maps from both seeds byte for byte.
