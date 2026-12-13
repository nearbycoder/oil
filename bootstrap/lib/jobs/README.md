# Scheduled background jobs on Linux

[Jobs](jobs.oil) keeps up to 127 submissions and their outcomes in the
[embedded store](../store/). Submit work now or for a future time. A
dispatcher polls the queue, runs a handler or sends work to a worker,
then reports the outcome. The dispatcher can exit between any of those
steps. The next process can recover unfinished work from the same file.

## Run a worker

From the repository root in Bash, use the current checkout's Linux seed.

```bash
(
  set -eu
  case "$(uname -m)" in
    x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
    *) exit 1 ;;
  esac
  work=$(mktemp -d)
  src=(bootstrap/lib/store/store.oil bootstrap/lib/jobs/{jobs,examples/count}.oil)
  "$oil" check --json --checked "${src[@]}"
  "$oil" build --checked "${src[@]}" -o "$work/count"
  mkdir "$work/data"
  cd "$work/data"
  "$work/count" submit a
  printf 'banana\n' >input.txt
  "$work/count" work
  "$work/count" work
)
```

The three processes print `queued 1`, `matches 3` and `idle`. The
[example](examples/count.oil) counts one byte in the current `input.txt`
(up to 256 KiB). Each `work` invocation takes at most one job with a
30-second lease. A read error schedules another attempt five seconds
later, up to three attempts total. Invoke `work` again at the printed
Unix millisecond time. The example retains completed jobs in `count.kv`.

## Own the queue

Include `store.oil` and `jobs.oil` in that order before the caller.
Reserve packed bytes `[24000000, 30000048)` for both libraries. Use one
private working directory and leave `.oil.tmp` and `.oil.init` to the store.
All calls need `native, fs` except `jobs_id` and `jobs_get`, which need
only `native`. Each returns a result with a `u64` error.

* `jobs_open(name)` takes a single filename as `bytes`. It initializes an
  empty store or validates the header and every job. The queue owns the
  singleton store until `jobs_close()` releases the directory lock.
  Serialize calls and keep other store operations out of this interval.
  Both calls return zero on success.
* `jobs_enqueue(tag, due_ms, limit)` returns a positive, increasing ID.
  The full-width `u64` tag identifies application work. A past time makes
  work eligible immediately. The limit counts the first attempt and must
  be 1 through 65,535.
* `jobs_id(i)` returns `some(id)` in submission order from index zero,
  or `none` at the end. `jobs_get(id)` returns a `Job` with `id`, `tag`,
  `attempt`, `limit` and the fields below. `jobs_remove(id)` deletes a
  terminal row and returns zero. Removing shifts later indices. Even
  removing every row preserves the last issued ID.

| State | `at_ms` | `value` |
| --- | --- | --- |
| `JOB_PENDING` | First due time or scheduled retry | Zero before attempt one, then the last worker error |
| `JOB_RUNNING` | Exclusive lease deadline | Zero |
| `JOB_DONE` | Completion time | Worker success value |
| `JOB_FAILED` | Final failure time | Worker error code |
| `JOB_EXPIRED` | Deadline missed on the last attempt | Zero |

## Dispatch one attempt

Call `jobs_claim(now_ms, lease_ms)` with a positive lease. It scans active
jobs by earliest due time or lease deadline. The lower ID wins a tie.
Match the returned `JobPoll`.

| Event | Action |
| --- | --- |
| `Idle(now)` | No pending or running work. Wait for a submission. |
| `Wait(at)` | Poll at this absolute time or on a new submission. |
| `Run(claim)` | The attempt is committed. Dispatch `claim.tag`. Keep the full `JobClaim` with its ID, attempt number and `until_ms`. |
| `Expired(id)` | The final lease elapsed. The job is terminal. Poll again for other work. |

Pass the unchanged claim back to the same queue with
`jobs_finish(claim, now_ms, outcome, retry_ms)`. A worker's `ok(value)`
records `JOB_DONE`. An `err(code)` schedules `JOB_PENDING` for
`now_ms + retry_ms` while attempts remain, otherwise it records
`JOB_FAILED`. Zero delay is valid. Check the returned state separately
from the handler's result. A failed write or commit rolls back the change.

A worker that exits or misses its deadline consumes an attempt. At or
after the deadline another poll can reclaim the job immediately.
Completion at the deadline, a duplicate reply or a reply for a previous
attempt gives error 116. A worker can perform an external action and
exit before reporting it. Make that action idempotent using the queue
and job ID. Discard outstanding claims when replacing or restoring a
queue file. The store covers process restarts and has no power-loss
durability guarantee.

Use a consistent, nondecreasing millisecond clock across processes.
The example samples `unix_ms()`. A backward wall-clock adjustment may
require waiting until the last committed sample. Only a successful
dispatch, expiry or finish advances the stored sample. Ticks and IDs
are bounded by `JOBS_MAX` (2⁶³ − 1). Due times and retries must leave
room for a positive lease.

| Error | Meaning |
| --- | --- |
| 2, 9 | Missing job or closed store |
| 16 | Store busy or removal of a live job |
| 22 | Invalid limit, zero lease or sample earlier than the last committed one |
| 28 | Queue full, including retained outcomes, or filesystem full |
| 74 | Invalid queue or store image |
| 75 | Time out of range, duration overflow or ID exhaustion |
| 116 | Stale, missing or mismatched claim |

Other [store errors](../store/#api) propagate. Key zero holds the
`OILJ` version 1 header, last issued ID and clock sample. Each remaining
key stores six little-endian 64-bit words in the order `tag`, `state`,
`at_ms`, `attempt`, `limit`, `value`.

## Verify

Run `bootstrap/lib/jobs/verify.sh` from the checkout root. It verifies
seed hashes, checks and builds with `--checked` for Linux x64 and ARM64,
and runs the host binaries. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to execute both targets and compare both seeds' outputs.
[The tests](tests/verify.py) restart after a committed claim, inject
short writes, check queue bytes against an independent encoder and
reject malformed rows with valid store checksums. They also cover
stale replies, retry timing, final lease expiry, clock bounds, full
capacity and removal.
