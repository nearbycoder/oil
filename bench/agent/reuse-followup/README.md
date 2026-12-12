# First response and full rechecks in ocheck

Across six programs on this Linux x64 host, the median paired reduction
in time to the first response was **17.3–35.7%** in default mode.
For the packet decoder the median fell from **278 to 195 µs**. Its six
requests fell from **749 to 503 µs**. Both checkers rechecked all four
packet functions on every successful request.

The [body-reuse study](../body-reuse/) found regressions on first checks,
resizes and an ineligible program. This [follow-up](run.py) compares
two checkers that already support reuse. Both use the signed-integer
seed, compiler and inputs from the base commit
[`8d822e80b956ea03289a95ef103cd54b53533f49`](https://github.com/nearbycoder/oil/tree/8d822e80b956ea03289a95ef103cd54b53533f49).
The updated checker was measured before it was committed in
[`1f625e79159df3463e4bed782c8ff5211ced0b6c`](https://github.com/nearbycoder/oil/tree/1f625e79159df3463e4bed782c8ff5211ced0b6c/bootstrap/tools/ocheck).
The runner extracts the two checkers from these local Git commits into
sibling directories so both build scripts use the same base compiler.
It verifies the updated build script, Oil sources and test suite against
the SHA-256 digest of a sorted, compact JSON map of file names to SHA-256
digests. The measured map hashes to
`ed3d0502c4253b86473896303131748c767e9d892a0b58c25cfd5f09d1198b6a`.
The [report](linux-x64.json) records the map and its digest in
`inputs.checker_sha256.after` and `inputs.after_checker_sha256`.
No timings from the older study enter the pairs.

## Default mode

Times are medians in microseconds, base → updated. Changes are medians
of 101 within-round percentages, with separate 95% intervals in brackets.
Negative changes favor the update.

| Program | Cold µs | Cold change % | Six requests µs | Session change % |
|---|---:|---:|---:|---:|
| Smoke | 237 → 154 | −35.7 [−36.9, −33.9] | 597 → 357 | −39.3 [−41.2, −37.3] |
| Levenshtein | 564 → 462 | −18.1 [−19.6, −17.0] | 2,062 → 1,673 | −18.9 [−19.5, −18.3] |
| `opaste` | 550 → 456 | −17.8 [−18.8, −16.9] | 1,952 → 1,646 | −16.1 [−16.4, −15.4] |
| Packet decoder | 278 → 195 | −30.4 [−32.1, −29.5] | 749 → 503 | −31.6 [−34.2, −29.7] |
| Record prefix | 537 → 439 | −18.9 [−20.0, −17.8] | 2,295 → 1,920 | −16.2 [−16.6, −15.8] |
| Local option | 549 → 458 | −17.3 [−18.1, −16.2] | 2,340 → 2,014 | −14.1 [−14.6, −13.3] |

| Program | Repeat µs | Edit µs | Resize µs | Error µs | Repair µs |
|---|---:|---:|---:|---:|---:|
| Smoke | 44 → 33 | 38 → 9 | 42 → 14 | 165 → 125 | 47 → 17 |
| Levenshtein | 102 → 85 | 93 → 63 | 322 → 268 | 569 → 488 | 356 → 318 |
| `opaste` | 115 → 96 | 121 → 91 | 314 → 265 | 427 → 409 | 437 → 330 |
| Packet decoder | 76 → 59 | 62 → 32 | 60 → 31 | 177 → 144 | 69 → 37 |
| Record prefix | 347 → 297 | 329 → 279 | 327 → 277 | 315 → 302 | 464 → 345 |
| Local option | 359 → 313 | 342 → 294 | 339 → 293 | 310 → 305 | 473 → 363 |

The local option error was inconclusive in both modes. In default mode
the paired median was **−0.9% [−2.4, 0.9]**, with 54 wins out of 101.
Levenshtein's zero divisor still costs a speculative attempt followed by
a mandatory full retry.
Reset work can fall on either side of a response. Session totals sum
six durations within each round before taking medians.

## Matched runs with `--stats`

Both sides also ran with statistics enabled, in separate pairs. Skips
are the exact counts required on both sides for repeat and same-width
edit. Cold, resize and repair always skip zero bodies. Failures must
match fresh diagnostics byte for byte.

| Program | Bodies | Skips repeat / edit | Cold µs | Edit µs | Six requests µs | Session change % |
|---|---:|---:|---:|---:|---:|---:|
| Smoke | 2 | 2 / 1 | 241 → 155 | 39 → 9 | 608 → 383 | −38.6 [−40.8, −36.0] |
| Levenshtein | 12 | 12 / 11 | 560 → 460 | 93 → 63 | 2,051 → 1,668 | −18.6 [−19.2, −18.0] |
| `opaste` | 28 | 28 / 27 | 547 → 455 | 121 → 91 | 1,939 → 1,639 | −15.8 [−16.3, −15.3] |
| Packet decoder | 4 | 0 / 0 | 281 → 198 | 63 → 32 | 745 → 538 | −29.2 [−31.1, −27.1] |
| Record prefix | 501 | 0 / 0 | 541 → 438 | 331 → 280 | 2,310 → 1,930 | −16.1 [−16.7, −15.8] |
| Local option | 501 | 0 / 0 | 547 → 457 | 339 → 294 | 2,345 → 2,015 | −14.3 [−14.6, −13.9] |

## What changed

* The stream checker counts trusted hex instruction templates. It keeps
  the compiler's size limits, instruction choices, patch checks and string
  checks. It never reads the emitted image, so it no longer snapshots or
  restores those bytes.
* Successful resets undo user registrations from last to first using the
  previous links. This avoids copying a 64 KiB bucket table. Reset cost
  now depends on the number and spelling lengths of user functions.
* Type and constant prefixes and non-scalar signatures stop further cache
  bookkeeping. The local option and slice scan filters packed tokens by
  kind and length before the same exact spelling checks. Every request
  still lexes all bytes and uses the same eligibility and retry rules.
* A success line uses one buffered write. Diagnostics keep the seed's
  writer. Pipe scheduling and the number of writes can matter especially
  for short programs. The timings measure the combined changes.

## Inputs and validation

The first four workloads use the [original edits](../body-reuse/run.py).
The two generated programs each have 500 division functions and a main.
One declares a record before any functions. The other constructs an
option only in main, testing late rejection of the cache. Both change
the divisor in function 250 from 2 to 3, then 10, then 00, then 10.
The initial repeat is byte-identical.

The [raw report](linux-x64.json) records the Git inputs, SHA-256 digests,
frame identities, exact fresh JSON and every session. The x64 compiler
rebuilt its manifest-checked seed byte for byte. Both checkers passed the
[expanded suite](https://github.com/nearbycoder/oil/blob/1f625e79159df3463e4bed782c8ff5211ced0b6c/bootstrap/tools/ocheck/verify.py) before timing.
Each binary passed 950 consecutive seed comparisons, 228 edits in both
modes and protocol checks. These cover colliding names and builtins, stale
bounds and guards, signed inputs, failed reuse before a forward call,
recovery and fragmented frames.

Each of the 36 input frames got an independent fresh `check --json`.
The runner checks the expected error code, message, file, byte, line
and column, then compares complete response bytes on all **14,544**
measured requests and 288 warmup requests. The only allowed difference
is the expected success counter with `--stats`. No application runs.

## Timing and limits

The [client](../changes/run.py) and children shared logical CPU 28 on an
AMD Ryzen AI Max+ 395. CPU 12 shares its physical core. Neither was
reserved. Scratch files were on tmpfs. Each round shuffled the 12
program/mode pairs and randomized which side ran first within each pair,
using seed 73547. Two warmup rounds precede the 101 measured rounds.

Cold includes process launch through the first complete line with normal
OS file caching. Subsequent times run from line to line. Input preparation,
validation and shutdown are outside the clock. The [analysis](../regression/compare.py)
uses `100 × (after − before) / before` within each pair. The sign-test
interval spans ordered values 41 through 61 and assumes independent
rounds with a common median. Intervals apply individually. These figures
cover one shared host, one client scheduling arrangement and six single-file
sessions per mode. They do not estimate ARM64 speed, independent client
cores, multi-file checks or general editor latency.

## Reproduce locally

Use Python 3.11+ and Git from the repository root with both pinned commits
available locally. Changes to the checkout's checker files do not affect
replay or measurement. The runner checks that its imported benchmark
helpers still match the base commit. The first two commands
validate the saved inputs, pair schedule and samples without executing Oil.
Replay rebuilds both checkers, runs the expanded suite and rechecks every
program and mode against fresh output. Replay and measurement require
Linux x64, Bash, GNU stat and an executable temporary filesystem. Choose
an available CPU and a new report path for measurement.

```sh
python3 -B -m unittest bench.agent.reuse-followup.test_run
python3 -B -m bench.agent.reuse-followup.run
export TMPDIR=/tmp
python3 -B -m bench.agent.reuse-followup.run --replay
d=$(mktemp -d)
python3 -B -m bench.agent.reuse-followup.run --measure --core 28 "$d/new.json"
python3 -B -m bench.agent.reuse-followup.run --replay "$d/new.json"
```
