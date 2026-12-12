# Resume a fragmented frame after a deadline

What happens if the last bytes of a message arrive exactly at expiry?
The [Oil reader](probe.oil) stops before feeding those bytes. It saves
the prefix length, releases the job's resources and joins the job. A new
job finishes that same message and reads the next one from the same
fragment. The driver owns the input, cursor and frame buffer throughout.

## Run on Linux

From the repository root, use Bash, Python 3.8+ and an executable temporary
directory.

```sh
bootstrap/tests/frame-deadlines/verify.sh
bootstrap/tests/frame-deadlines/verify.sh --control-only --trace
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/frame-deadlines/verify.sh --both
```

The [verifier](verify.py) checks the host seed's SHA-256, runs
`check --json --all --must-use --strict-borrows` and builds both Linux
targets with both policies and source maps. It runs the host by default.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the guest,
check its seed and compare both seeds' executables and maps byte for
byte per target. Use `--both` to require both executions.

Each probe receives a finite list of timestamped hex fragments as
arguments. An empty argument delivers zero bytes. A separate `eof` ends a
stream. There are no sockets or blocking input reads. Each process must
exit zero with empty stderr and exact stdout, including the final newline.
A compiler gets 30 seconds and a probe gets five. A timeout kills and reaps
that process and fails verification.

## Reading a trace

The first six controls have [checked output](expected.txt). Run with
`--trace` for all cases. The verifier adds the case headings. Each reader
row starts with the tick, zero-based fragment number and byte cursor.
For example, the timeout control produces

```text
0 0 0 pending 6 6 0 0 0 8 0 255
join 5 stopped 110 0 6 0 0 0 8 0 255
5 1 0 accept 6 8 0 255 128 1 127 16 254 0
5 1 6 accept 10 0
5 2 0 eof
join 5 success 2 2 0
```

* `pending` gives bytes missing, bytes retained and the retained wire
  bytes. Here the four-byte big-endian length declares eight payload
  bytes. Two have arrived.
* `accept` and `reject` give the next cursor **in this fragment**, payload
  length and decimal payload bytes. The replacement takes six bytes,
  then reads the empty frame at cursor six. Both frames count.
* `join` gives the tick, outcome, value or reason, accepted count for
  that job, prefix length and prefix bytes. The probe prints it only
  after checking release, join and stale handles.

The [independent decoder](cases.py) concatenates the saved prefix with
each arrival and cuts out complete messages using Python byte strings.
It computes the first stop from the supplied calendar. It compares every
dispatch tick, cursor, byte, missing count and outcome with the Oil run.
Each of 107 controls runs two jobs. The second must reach clean EOF.

| First job | Cases | What the driver does next |
| --- | ---: | --- |
| Clean EOF | 27 | Return the accepted count and start a fresh stream. |
| Rejected payload | 7 | A leading `ff` is an application error (74). Resume at `frame.next`, even inside the same fragment. |
| Partial EOF | 12 | Report the exact bytes missing from the header or payload (failure 61). Start a fresh stream. |
| Oversized header | 13 | Report the declared size (failure 90). Discard the unread tail and start at an independently supplied stream boundary. |
| Timeout | 24 | Stop with 110. Resume the saved prefix with the unread fragment. |
| Cancellation | 24 | Stop with 125. Cancellation wins an expiry tie. A later request leaves the timeout intact. |

The controls vary timing independently of fragmentation. Every internal
split of a 12-byte frame runs under five calendars and at truncated EOF.
Other cases include one-byte fragments, several frames at one tick,
an empty feed between fragments, expiry before input and cancellation
at EOF. Earlier accepted frames stay counted once.

## Cleanup and limits

Each turn dispatched by the [scheduler](../../lib/schedule/) calls
[`frame_feed` or `frame_finish`](../../lib/frames/) once. Each job has
a fixed cutoff and a 128-turn guard. An [exclusive loan](../../lib/owned/)
covers two words holding the prefix length and accepted count. Input and frame buffers
are disjoint. The probe allows 32 bytes per fragment and eight per
payload. It assumes the supplied starting boundary. It cannot recover
an unknown boundary by scanning after a malformed length.

Active release must fail with 115. At completion the loan still works,
direct owner access fails with 6 and joining before release fails with 16.
Release makes both handles stale (4). Repeating release succeeds and
join preserves the original outcome. Old jobs reject release and join
with 116, including after the second job fills the same slot, scope,
two descriptors and two words without resetting storage. Each drain
leaves zero jobs, no completions and no scheduled wake. These are public
observations. They cannot count invisible internal calls or guarantee
cleanup after a trap or process exit.

Unless `--control-only` is set, the verifier repeats the timeout example
once per target using [deadline_start(5) and deadline_sample](../../lib/deadline/).
The first feed uses the saved start tick. Between fragments the probe
yields for at most a million iterations. The `clock` row gives the start,
cutoff and actual sample in whole milliseconds. Python brackets those
readings with Linux `CLOCK_MONOTONIC`. The sample must reach or pass the
cutoff and the scheduler must use that sample, including any overshoot.
QEMU user mode observes the host clock. Only the clock is live. Arrival
times are scripted, cancellation is cooperative and this test gives no
latency bound or guarantee of interrupting a running handler.
