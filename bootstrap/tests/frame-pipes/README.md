# Resume a frame on a live Linux pipe

Can a reader keep a partial payload through a timeout and finish it on
the same pipe? The [Oil probe](probe.oil) saves the wire prefix, releases
its job's resources and joins the stopped job. The writer then sends the
remaining bytes and two more frames together. The next job must deliver
all three exactly once.

Run from the repository root with Bash, Python 3.8+ and an executable
temporary directory.

```sh
bootstrap/tests/frame-pipes/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/frame-pipes/verify.sh --both
bootstrap/tests/frame-pipes/verify.sh --trace
```

The [verifier](verify.py) checks the host seed hash, runs
`check --json --all --must-use --strict-borrows`, then builds and checks
both Linux ELFs and source maps with both policies. By default it runs
the host. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the
other seed and executable and compare both seeds' images and maps byte
for byte per target. Use `--both` to require both executions.

## Delivery and timing

The [frame deadline tests](../frame-deadlines/) supply arrivals as
arguments. Here each process reads binary stdin from a fresh Linux
`O_NONBLOCK` pipe. Python scripts the bytes, fragmentation, when to
close the writer, which wait to interrupt and whether to resume. No
frame bytes travel in arguments. The reads, would-block errors, EOF,
clock samples, scheduler decisions and writes to stdout are live.

* On the first turn for a new read Oil must observe `err(11)` (EAGAIN).
  Only after Python receives `wait` does it write one fragment or close
  the pipe. Each write is at most 32 bytes, fits a single atomic pipe
  write and has a reader with room for the whole fragment. No two
  writes are outstanding together. This makes even bytewise delivery
  reproducible without sleeps.
* In the stop cases the second job prints `stall` instead. Python keeps
  the writer open and empty. Oil yields and retries nonblocking reads
  until the [scheduler](../../lib/schedule/) stops the job. The job
  starts with `deadline_start(5)`. Cancellation, when requested, is
  scheduled in advance at that same cutoff and wins the tie.
* The first turn uses the saved start tick. Later turns use
  `deadline_sample`. Python checks the reported start, cutoff and
  stop sample against Linux `CLOCK_MONOTONIC` around the exchange.
  The cutoff must be five ticks after the start and the stop sample
  must reach or pass it. Overshoot is allowed. QEMU observes the host
  clock. No case requires the writer to run within five milliseconds.
* After a recoverable stop, a replacement job must observe EAGAIN
  again before requesting more input. A terminal stop or malformed
  length must exit while the writer is still open.

## Checks and bounds

The [reference decoder](cases.py) concatenates retained bytes with each
write and extracts whole messages using the four-byte big-endian length.
It compares each cursor, missing count, accepted and rejected wire frame,
job outcome, accepted count and retained prefix. The trace shows binary
fields as Python byte strings, including embedded newlines. Each process
must also return the expected exit code with empty stderr and no extra
stdout.

| Exit | Cases per target | Meaning |
| ---: | ---: | --- |
| 0 | 49 | Clean EOF, including successful retries |
| 61 | 14 | EOF inside a header or payload, with exact bytes missing |
| 90 | 15 | Declared length above eight, with the exact length reported |
| 110 | 1 | Timeout with a partial payload and no retry |
| 125 | 1 | Cancellation with a partial payload and no retry |

The 80 processes per target check 273 joins and 32 live stops. Thirty
stops resume, including both stop reasons at every internal split of a
12-byte frame. A leading payload byte of `ff` causes an application
failure (74). All 14 such rejections resume at the known next boundary,
even inside a single read. An oversized header ends the stream. The
probe never scans an unread tail for a plausible header.

Each job gets one scheduler action per turn and at most one nonblocking
read or one [frame feed](../../lib/frames/) per turn. A completed read
drains before the next one. The driver keeps disjoint 32-byte input
and 12-byte frame buffers. A scoped exclusive loan holds the retained
length and accepted count. Join must fail before release, both handles
must become stale, and join must preserve the outcome and empty the
scheduler before reuse.

There are at most 64 jobs per process and one million turns per job.
Ordinary jobs have a 60-second deadline. Python uses a separate five-second
guard for the entire exchange and 30 seconds per compiler invocation.
A timeout kills and reaps the process and fails the test. This exercises
cooperative polling with a draining stdout reader. It provides no
latency bound, preemption, socket coverage or guarantee of cleanup
after a trap.
