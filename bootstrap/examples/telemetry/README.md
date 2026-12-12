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

## Compare windows with latency budgets

The [companion program](deltas/main.oil) compares up to three consecutive
window means with budgets of 20, 20 and 100 ms. Pass the request count
and mean from each output row, in order. For example, the sample's
first window beats its budget by 9 ms. The second is empty. The last
exceeds its budget by 37 ms. The average of −9 and 37 is +14 ms.

Continue from the example directory in Bash, using the same `tmp` and
`target` as above.

```bash
set -euo pipefail
./deltas/lower.sh > "$tmp/deltas.oil"
"../../seeds/oil-$target" build --strict-borrows --must-use "$tmp/deltas.oil" -o "$tmp/deltas"
"$tmp/deltas" 2 11 0 0 3 137
```

The [expected output](deltas/requests.out) gives each selected window
equal weight. The average is in microseconds and rounds to nearest,
with ties to even. Input means have already been rounded down to whole
milliseconds by the streaming program.

```text
windows 2
min delta ms -9
max delta ms 37
mean delta us 14000
```

To use the actual output, collect columns two and four. The optional
`--busy` filter keeps only windows with at least three requests. In
this example only the third window qualifies.

```bash
"$tmp/telemetry" < requests.csv > "$tmp/windows.csv"
fields=()
while IFS=, read -r time count failed mean peak; do
    fields+=("$count" "$mean")
done < "$tmp/windows.csv"
"$tmp/deltas" --busy "${fields[@]}"
```

Counts and means must be unsigned decimal integers. The maximum mean
is 1,000,000 ms. An empty window must have mean zero. Every pair uses
its original budget slot, including filtered windows. No matches prints
`no matching windows` and succeeds. A bad pair or a fourth window
exits 1 with a diagnostic on stderr and no partial report. For example,
`"$tmp/deltas" 2 11 0 0 3 137 1 20` reports `missing budget for window 3`.
Indices start at zero.

### How the comparison works

* [compare.oil](deltas/compare.oil) uses ordinary Oil. The named pure
  callbacks `nonempty` and `busy` choose which samples to include.
  `option<u64>` distinguishes `some(0)` for a measured zero from `none`
  for a skipped window. The comparison converts the bounded unsigned
  value to `i64` one bit at a time because Oil has no implicit cast.
  The [statistics library](../../lib/statistics/) tracks signed differences.
* A fold carries `result<Stats, DeltaError>`. A failed `try` preserves
  the first error. Only the CLI needs effects for arguments, output
  and process status. Comparison and aggregation use no workspace.
* [budgets.oil](deltas/budgets.oil) uses the repository's
  [oarray](../../tools/oarray/) extension for a fixed signed array.
  Dynamic `array_get` returns the offending index on failure. The seeds
  cannot parse this syntax directly. [lower.sh](deltas/lower.sh) bundles
  the Oil sources, builds the tool with the host seed and emits ordinary
  checked Oil. The resulting program needs no runtime helper.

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
The verifier also feeds the sample's actual counts and means to the
budget comparison, checks both callbacks and exercises invalid numbers,
empty windows, incomplete pairs and a missing budget.
