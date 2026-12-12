# Summarize request latency

Pipe a request log into this self-hosted Oil program. Each heartbeat
writes a summary immediately, so a reader can monitor a running service
without waiting for the log to close.

From the repository root on Linux x64 or ARM64, run

```sh
cd bootstrap/examples/telemetry
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
"../../seeds/oil-$target" build main.oil -o "$tmp/telemetry"
"$tmp/telemetry" < requests.csv
```

The [sample log](requests.csv) produces these [three rows](requests.out).

```csv
101,2,1,11,14
102,0,0,0,0
105,3,1,137,400
```

## Format

Read one event per line from stdin, with no header, spaces or quotes.

| Input | Meaning |
| --- | --- |
| `R,time,elapsed_ms,success` | Record one completed request. Use `1` for success or `0` for failure. |
| `H,time` | Report all requests since the last heartbeat and reset the counters. |

Timestamps and durations are unsigned 64-bit decimal integers. Leading
zeros are allowed. Times can use any consistent unit and must never
decrease, including across heartbeats. Lines may contain up to 64 bytes
before the LF. The final LF is optional.

Output columns are `end_time,requests,failed,mean_ms,max_ms`. Latencies
include failed requests. In the first row, 14 ms and 9 ms average to
11.5 ms, rounded down to 11. An empty interval has zero counts and
latencies. At EOF the program reports any remaining requests using the
last request's time. Empty input produces no output.

Malformed data, decreasing timestamps and overflow of a number, request
count or duration sum stop the program with exit status 1 and a one-based
line number on stderr. Already emitted rows remain on stdout. For example,
[late.csv](late.csv) emits `4,1,0,8,8` before rejecting line 3. A failed
stdin read reports its Linux error number and exits 2.

## Implementation and tests

[events.oil](events.oil) decodes each row into `result<Event, Problem>`.
A reading carries a `Sample` record and a heartbeat carries just its time.
The generic `fallback<T, E>` maps a missing input byte to 256.
`checked<T>` returns `result<T, Problem>` for both numeric digits and
Boolean success flags. A failed `try` propagates the same `Problem` into
the window update in [main.oil](main.oil).

Memory use stays fixed as the log grows. The program keeps a 4 KiB read
buffer, a 64-byte line buffer and eight workspace cells for the current
window and input position.

Run `./verify.sh` here or pass a directory of rebuilt seeds as the first
argument. It builds both Linux targets, runs the host tests and checks
that a heartbeat produces output while stdin is still open. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator path to
run both suites and compare the two compilers' output byte for byte.
