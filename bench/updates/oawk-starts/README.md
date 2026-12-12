# Skipping impossible regex starts in freestanding oawk

On 8,000 log records, grouping the rows selected by `^ERROR|timeout`
took **3.474 ms**, down **91.80%** from 42.348 ms. GNU awk took
3.940 ms and bawk took 6.972 ms. The updated oawk finished first in
each of 51 rounds on the shared Linux x64 host.

```awk
/^ERROR|timeout/ {s[$2]+=$3} END{print s["west"],s["east"],s["south"]}
```

All four commands printed `161640 165587 165263`. Across the 51 rounds,
the median paired difference for oawk relative to GNU awk was −0.391 ms
with a 95% interval of [−0.483, −0.304] ms. Against bawk it was
−3.542 ms [−3.736, −3.441]. The matching scalar sum, `mixed_branches`,
fell from 42.172 to 3.361 ms.

## Where the filter works

The [matcher](../../../bootstrap/tools/oawk/regex.oil) examines the
compiled instructions at the start of each top-level alternative. For a
case-sensitive pattern, each branch must require a literal byte, possibly
after a begin assertion. A 256-entry table records those bytes. If every
branch sharing a first byte also requires the same second byte, a mismatch
on that second byte rules out a start too.

With no active paths the matcher can scan directly to a candidate. With
live paths it still advances them one byte at a time and checks the table
before starting another. A final candidate byte reaches the matcher so a
partial record separator can survive a page boundary. The matcher follows
the entry jump once per search and skips a direct begin assertion at the
only legal start, byte zero. The ordinary matching rules still choose the
winning span and captures.

Three scripts gave identical regional totals of `326085 331063 332129`
on these logs. The scripts select the same records here, though the
patterns can disagree on other input.

| Case | Pattern | oawk before → after (ms) | GNU awk (ms) | bawk (ms) |
|---|---|---:|---:|---:|
| `shared_totals` | `ERROR\|time\|timeout\|^WARN` | 70.489 → 4.230 | 4.964 | 8.998 |
| `branches_totals` | `ERROR\|WARN\|timeout` | 55.358 → 4.132 | 3.379 | 1.371 |
| `group_totals` | `^(ERROR\|WARN)\|timeout` | 40.414 → 34.926 | 4.090 | 6.263 |

Both peers remained faster on `branches_totals` despite the 92.54%
reduction. The capture at the beginning of `group_totals` disables the
table. The optional `t` in `ERROR|time|t?x` also disables it. That case,
`nullable_totals`, still took 75.455 ms. Other fallback cases cover a
leading class, an empty match and case folding. The new matcher also
changes how it enters each search and updates state, so the timings
measure all these changes together.

## Controls and uncertainty

The [previous 31 cases](../oawk-lookup/) appear first in the table. The
remaining 19 use the same log generator for five grouped sums, twelve
pattern filters and a dynamic pattern, plus a separate dense input with
32 near misses per line. In `dynamic` the pattern alternates every row.
The [runner](run.py) defines all programs and inputs.

Across all 50 cases, 25 paired intervals were below zero, 22 above
zero and three included zero. **Unfiltered grouping slowed 4.19%** and
the 1,024-account `many_keys` case slowed 4.17%. The largest increase
was 4.78% on `length_64_use_1`. These regressions occurred even on paths
that never invoke the regex matcher. The study does not isolate their
cause. The packed sum changed by 0.40% with an interval spanning zero.

Each command column reports median wall milliseconds from the
[51 saved rounds](samples.json). Change compares the two unrounded
oawk medians. The paired column reports the median of the 51 within-round
differences, after minus before, with a [95% sign-test interval](../../gaps.py).
These two statistics can disagree in sign. Wins count rounds with a
lower time for the new build. Intervals apply to individual comparisons
without correction for the number of cases. Earlier trials on this host
informed the implementation. The shared CPU, concurrent work and warm
caches limit how well the numbers predict another machine or workload.

| Workload | Before | After | Change | Paired ms [95% interval] | Wins | GNU awk | bawk |
|---|---:|---:|---:|---:|---:|---:|---:|
| records | 2.515 | 2.079 | -17.37% | -0.432 [-0.477, -0.420] | 51 | 1.688 | 0.528 |
| long | 1.423 | 1.431 | +0.57% | +0.017 [+0.005, +0.032] | 18 | 1.436 | 0.620 |
| grouped | 4.001 | 3.891 | -2.75% | -0.139 [-0.154, -0.113] | 50 | 2.235 | 0.921 |
| field | 4.176 | 4.016 | -3.84% | -0.149 [-0.160, -0.136] | 51 | 2.128 | 1.535 |
| all_match | 6.632 | 5.917 | -10.78% | -0.719 [-0.771, -0.692] | 51 | 2.662 | 0.718 |
| mixed_branches | 42.172 | 3.361 | -92.03% | -38.714 [-40.567, -37.591] | 51 | 3.886 | 7.167 |
| unfiltered | 3.250 | 3.386 | +4.19% | +0.087 [+0.067, +0.118] | 4 | 1.883 | 0.735 |
| packed | 2.986 | 2.998 | +0.40% | -0.040 [-0.058, +0.043] | 28 | 15.126 | 3.380 |
| many_keys | 7.787 | 8.112 | +4.17% | +0.227 [+0.190, +0.255] | 1 | 3.358 | 1.402 |
| nested | 34.334 | 34.909 | +1.68% | +0.933 [+0.362, +1.218] | 12 | 7.388 | — |
| delimited | 12.843 | 12.678 | -1.28% | +0.026 [-0.075, +0.121] | 23 | 4.843 | 1.669 |
| wide | 8.682 | 8.950 | +3.09% | +0.239 [+0.200, +0.275] | 2 | 4.311 | 2.299 |
| count_records | 1.311 | 1.289 | -1.64% | -0.030 [-0.050, -0.007] | 35 | 1.155 | 0.563 |
| counter | 2.081 | 2.144 | +3.00% | +0.018 [-0.003, +0.043] | 20 | 1.198 | 0.566 |
| counter_map | 2.687 | 2.700 | +0.49% | +0.051 [+0.036, +0.065] | 6 | 1.635 | 0.633 |
| sum_map | 3.193 | 3.276 | +2.60% | +0.093 [+0.072, +0.108] | 6 | 1.901 | 0.678 |
| key_4_16 | 4.773 | 4.837 | +1.35% | +0.079 [+0.059, +0.104] | 2 | 2.522 | 0.838 |
| key_4_1024 | 5.162 | 5.201 | +0.75% | +0.075 [+0.059, +0.107] | 6 | 2.954 | 0.999 |
| key_16_16 | 5.560 | 5.674 | +2.05% | +0.082 [+0.070, +0.107] | 3 | 2.849 | 0.958 |
| key_16_1024 | 5.870 | 5.960 | +1.55% | +0.102 [+0.083, +0.115] | 6 | 3.206 | 1.082 |
| key_64_16 | 9.329 | 9.577 | +2.65% | +0.259 [+0.232, +0.313] | 4 | 4.125 | 1.098 |
| key_64_1024 | 9.709 | 9.863 | +1.59% | +0.190 [+0.123, +0.266] | 9 | 4.512 | 1.261 |
| value_unsigned | 5.282 | 5.318 | +0.70% | +0.054 [+0.042, +0.075] | 12 | 2.783 | 0.927 |
| value_signed | 6.343 | 6.555 | +3.35% | +0.150 [+0.139, +0.167] | 2 | 2.768 | 0.989 |
| value_decimal | 7.707 | 8.063 | +4.62% | +0.259 [+0.241, +0.300] | 3 | 3.075 | 1.022 |
| length_4_use_1 | 6.350 | 6.421 | +1.11% | +0.086 [+0.077, +0.102] | 4 | 3.121 | 1.344 |
| length_4_use_2 | 6.383 | 6.469 | +1.35% | +0.094 [+0.075, +0.114] | 11 | 2.985 | 1.326 |
| length_16_use_1 | 7.542 | 7.700 | +2.09% | +0.139 [+0.122, +0.166] | 4 | 3.429 | 1.546 |
| length_16_use_2 | 6.957 | 7.086 | +1.86% | +0.155 [+0.132, +0.173] | 6 | 3.148 | 1.455 |
| length_64_use_1 | 12.302 | 12.890 | +4.78% | +0.306 [+0.266, +0.364] | 3 | 4.800 | 1.700 |
| length_64_use_2 | 8.735 | 9.049 | +3.59% | +0.250 [+0.199, +0.306] | 5 | 3.633 | 1.423 |
| mixed_totals | 42.348 | 3.474 | -91.80% | -38.903 [-41.361, -37.329] | 51 | 3.940 | 6.972 |
| branches_totals | 55.358 | 4.132 | -92.54% | -51.248 [-52.047, -50.036] | 51 | 3.379 | 1.371 |
| shared_totals | 70.489 | 4.230 | -94.00% | -66.346 [-69.489, -64.958] | 51 | 4.964 | 8.998 |
| nullable_totals | 81.746 | 75.455 | -7.70% | -7.377 [-8.128, -6.962] | 49 | 5.556 | 1.425 |
| group_totals | 40.414 | 34.926 | -13.58% | -5.323 [-5.500, -5.089] | 49 | 4.090 | 6.263 |
| branches | 53.745 | 3.853 | -92.83% | -49.858 [-52.928, -48.467] | 51 | 3.375 | 1.308 |
| shared | 70.804 | 4.036 | -94.30% | -66.911 [-71.979, -65.888] | 51 | 5.029 | 9.170 |
| tail | 46.491 | 9.446 | -79.68% | -37.020 [-39.153, -35.800] | 51 | 3.772 | 8.103 |
| prefix | 31.749 | 12.008 | -62.18% | -19.479 [-20.067, -19.228] | 51 | 4.003 | 1.681 |
| empty | 38.012 | 32.554 | -14.36% | -5.333 [-5.668, -5.152] | 51 | 11.403 | 3.976 |
| class | 38.461 | 32.086 | -16.57% | -6.321 [-6.563, -6.097] | 50 | 4.489 | 6.863 |
| allanchors | 34.760 | 3.360 | -90.33% | -31.401 [-33.588, -30.554] | 51 | 2.095 | 3.824 |
| case | 45.375 | 38.379 | -15.42% | -7.030 [-7.358, -6.776] | 50 | 5.167 | — |
| disagree | 61.974 | 11.654 | -81.20% | -50.245 [-51.687, -48.602] | 51 | 4.372 | 8.828 |
| any_suffix | 14.956 | 5.984 | -59.99% | -8.880 [-9.403, -8.533] | 51 | 3.150 | 2.354 |
| rare | 56.758 | 6.239 | -89.01% | -50.519 [-52.422, -48.920] | 51 | 4.272 | 8.237 |
| word | 39.027 | 3.681 | -90.57% | -35.334 [-38.067, -33.923] | 51 | 3.761 | — |
| dense | 12.487 | 6.045 | -51.59% | -6.476 [-6.807, -6.247] | 51 | 2.970 | 2.747 |
| dynamic | 60.917 | 25.665 | -57.87% | -34.862 [-36.424, -33.558] | 51 | 9.963 | 9.065 |

## Timing and validation

The host ran Linux 7.2.10-1-cachyos on an AMD Ryzen AI Max+ 395.
All native timings used logical CPU 13, regular-file stdin on Btrfs,
`LC_ALL=C` and `TZ=UTC`. Seed 73547 shuffled case order every round,
the order inside each adjacent pair of oawk runs and the positions of
the peers. Two warmup rounds preceded the 51 measured rounds. The
timer started after opening stdin and covered process startup, execution,
output capture and exit. Validation ran outside the timer.

GNU awk 5.4.1 supplied the expected stdout. Every timed command had
to reproduce those bytes with status zero and empty stderr. Three
untimed bawk 0.1.1 probes failed this check and appear as dashes.

- `nested` produced a syntax error and exited with status 2.
- `case` printed `0` instead of `492490` with `IGNORECASE=1`.
- `word` printed `538809` instead of `804832` for `^WARN|timeout\y`.

Both oawk versions also ran all 50 fixtures under QEMU AArch64 11.1.4
outside the timer. The [tool suite](../../../bootstrap/tools/oawk/verify.sh)
passed on Linux x64 and emulated ARM64, including 707 GNU awk CLI
comparisons, 388 generated interpreter comparisons, 15,237 regex
matches and 26 malformed expressions per target. The
[matcher notes](../../../bootstrap/tools/oawk/regex/README.md)
describe remaining differences on ambiguous expressions.

## Pinned inputs and binaries

The [manifest](manifest.json) pins the sources, compiler seeds, checksum
list and earlier fixtures. The raw file's `revision` identifies the
baseline checkout and compiler, `e6d51ff884d7e002d482a5c55bd42afb45c14064`.
The revised sources are at `35540f852855338f3c9ef5145962f71adbb5b511`.
Only `regex.oil` changed among the five compiled files. Both builds
used the same pinned x64 seed. The x64 binary grew by 1,520 bytes.
The raw [samples](samples.json) have SHA-256
`ebbd4bfe7ed83f0b87bab0e69e5dcaa6cb46db29afd2e135d5e52b0f5f911911`.

| Executable | Bytes | SHA-256 |
|---|---:|---|
| `before` | 181,844 | `44f582e97079f0fb70fb40c69d9b7bf98600f22ba37db28166e853f3b181b7d8` |
| `after` | 183,364 | `0fed866ac68ea2a4dcb83582ec2b35b16813e65eb6d2880184ac4612b5e62d69` |
| `before-arm64` | 208,952 | `8f97badf790b857a7c2175d2ea199bb408b706cf9b3a163655973877dca8762a` |
| `after-arm64` | 210,652 | `34a8510b4611d83f3cea512133f5ea7f8d260f4f004f8485aaf1e13b14a87517` |
| `gawk` | 1,459,216 | `19deee5f93180e2ffd1ee02c13d29391a2513499661234545c279fd14b360dfe` |
| `bawk` | 1,596,336 | `35e31cca4edb795b48c98275f274681673013db97c426f2593e52c6bea98beeb` |

## Reproduction

Run from the repository root with Python 3.10 or later. The offline
check needs only the source tree and Python's standard library. It
regenerates the inputs, checks the first 31 expected outputs against
the pinned lookup study and computes the new 19 in Python. It checks
the three exclusions, the randomized order within every saved trial,
all paired statistics and the full results and executable tables.

```sh
python3 -B -m bench.updates.oawk-starts.run --check
```

For an untimed replay, use Linux x64 with both commits present in the
local Git history, the matching GNU awk on `PATH` and the indicated
bawk and QEMU executables. Replay extracts the pinned files into a
temporary directory, verifies their hashes, rebuilds both versions for
both targets and checks the ELF layouts and all six executable hashes.
It compares every output and reproduces the exact bawk exclusions.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
python3 -B -m bench.updates.oawk-starts.run --replay --bawk /path/to/bawk
```

To collect fresh timings, set `TMPDIR` to a directory on Btrfs and
choose an available logical CPU. Measurement performs the replay first
and writes a separate JSON report with the archive revisions to stdout.

```sh
python3 -B -m bench.updates.oawk-starts.run --measure --core 13 --bawk /path/to/bawk > oawk-starts-fresh.json
```
