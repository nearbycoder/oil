# Skipping impossible starts in oawk filters with groups and classes

On 8,000 log records the following grouped sum took **3.668 ms** on
Linux x64, down **88.97%** from 33.242 ms. The updated oawk won 17 of
17 pairs against the baseline and 16 of 17 against GNU awk. Both oawk
versions on both targets and GNU awk printed `326085 331063 332129`.

```awk
/^(ERROR|WARN)|timeout/ {s[$2]+=$3} END{print s["west"],s["east"],s["south"]}
```

## Profile

The [earlier study](../oawk-literals/) found this filter much slower than
a list of literal alternatives. The group prevented the compiler from
determining where a match could start. The interpreter started a new
regex search path at almost every byte, including the bytes of each
failed candidate.

The [runner](run.py) built separate x64 images with counters for regex
compilations, new paths started by `ar_search` and calls to `ar_transition`.
These are counts of work per invocation, independent of the wall timer.
Each pattern below compiled once. The [raw samples](samples.json) include
the full profiles and hashes of the instrumented and timed executables.

| Filter | Starts before | Starts after | Transitions before | Transitions after |
|---|---:|---:|---:|---:|
| `group_totals` | 335,316 | 2,493 | 1,091,245 | 28,128 |
| `nullable_totals` | 384,009 | 38,404 | 2,730,803 | 349,568 |
| `class` | 353,915 | 2,728 | 1,129,610 | 18,965 |
| `case` | 385,764 | 9,759 | 1,209,202 | 36,172 |
| `empty` | 336,320 | 336,320 | 1,065,185 | 1,065,185 |

The [matcher](../../../bootstrap/tools/oawk/regex.oil) now follows
non-consuming instructions in the compiled program to find every possible
first byte. It reuses the existing stack and visit marks to bound the walk
even when a loop can match empty. A required second byte can rule out
more positions. A final candidate byte still reaches the matcher to
preserve partial record separators. The normal matcher chooses the winning
span and captures. A reachable empty match, end assertion, word boundary
or wildcard before the first byte disables the filter.

An exploratory version analyzed every pattern immediately. It slowed
short inputs with changing classes, particularly negated classes. For
fewer than 256 remaining bytes the new walk waits for a cache hit.
The `dynamic` control changes negated classes every two-byte record.
Both versions compiled 8,000 patterns and executed 36,000 transitions.

## Paired timings

Times are median wall milliseconds per process. Change compares unrounded
medians. Paired ms gives the median of after minus before within each
round and the [95% sign-test interval](../../gaps.py). Wins count faster
oawk pairs. The first ten inputs come from the [earlier suite](../oawk-starts/).
The `dense` control has 32 near misses for `(abc|abd)` on each of 1,000 lines.

| Case | Before | After | Change | Paired ms [95% interval] | Wins | GNU awk |
|---|---:|---:|---:|---:|---:|---:|
| group_totals | 33.242 | 3.668 | -88.97% | -29.595 [-30.625, -28.803] | 17 | 3.896 |
| nullable_totals | 72.343 | 13.159 | -81.81% | -59.462 [-61.295, -57.455] | 17 | 5.381 |
| class | 32.737 | 3.281 | -89.98% | -29.436 [-29.910, -28.856] | 17 | 4.312 |
| case | 37.741 | 4.017 | -89.36% | -33.657 [-34.476, -32.583] | 17 | 5.127 |
| empty | 32.816 | 31.493 | -4.03% | -1.187 [-1.746, -0.861] | 16 | 11.356 |
| grouped | 3.562 | 2.647 | -25.70% | -0.915 [-0.929, -0.872] | 17 | 2.203 |
| branches_totals | 2.813 | 2.671 | -5.06% | -0.120 [-0.171, -0.048] | 16 | 3.363 |
| unfiltered | 2.899 | 2.789 | -3.81% | -0.097 [-0.123, -0.039] | 15 | 1.817 |
| value_decimal | 7.210 | 7.175 | -0.48% | -0.019 [-0.071, +0.038] | 11 | 3.063 |
| packed | 3.127 | 3.036 | -2.92% | -0.084 [-0.112, +0.072] | 11 | 15.491 |
| dense | 16.641 | 9.084 | -45.41% | -7.478 [-7.685, -7.050] | 17 | 3.877 |
| dynamic | 20.949 | 20.410 | -2.57% | -0.729 [-0.851, -0.433] | 14 | 5.910 |

No measured median increased. The intervals for decimal aggregation and
packed sums include zero. Even the unfiltered control moved 3.81% with
no regex calls, so small changes may reflect shared load or code layout.
The optional prefix in `ERROR|time|t?x` still leaves many candidates.
That case, dense misses and the empty-match fallback `^(ERROR|WARN)|$`
all lost to GNU awk in every round. The x64 image grew by 1,280 bytes
and the ARM64 image by 1,512 bytes.

Both versions used the checksum-verified Linux x64 seed and sources
from `967db0a8d8e8c98d6b6dd7c945b9565d7905783c`. The updated build
replaces only `regex.oil` from this checkout. GNU awk 5.4.1 supplied
the reference output. Every timed process had to return zero with
identical stdout and empty stderr. Untimed checks repeated each workload
on both ARM64 images under QEMU 11.1.4.

The host was a shared AMD Ryzen AI Max+ 395 running Linux 7.2.10.
All timed processes ran on logical CPU 12. One-minute load averages were 12.00 at
the start and 12.68 at the end. Seed 73547 randomized workload order,
the adjacent oawk pair and the position of GNU awk in each of two
warmups and 17 measured rounds. Timing starts after opening regular-file
stdin on Btrfs and includes process startup, output capture and exit.
The intervals assume independent rounds with a common median. They
have no adjustment for multiple comparisons. Exploratory runs on this
host informed the implementation and choice of controls.

## Verification and reproduction

The [tool suite](../../../bootstrap/tools/oawk/verify.sh) passed per
target with 707 CLI and 410 interpreter comparisons, number and record
checks, 15,713 regex comparisons and 26 malformed patterns. The ARM64
seed reproduced the cross-built interpreter. Both versions on both
targets returned identical spans, pending flags and error codes for all
13,578 [ambiguity probes](../../../bootstrap/tools/oawk/regex/survey.py).
The [known GNU awk differences](../../../bootstrap/tools/oawk/regex/README.md)
remain. The CLI retains status 2 and earlier output for malformed dynamic
patterns, regex capacity failures and division by zero. For example,
`(a){5000}` exceeds oawk's instruction limit even though GNU awk accepts it.

Run from the repository root. The offline check needs only Python 3.10+.
Replay needs the baseline in local Git, this checkout's updated matcher,
the matching GNU awk on PATH and a working QEMU executable. Set
`LD_LIBRARY_PATH` if required by that executable. Use `--core` to override
CPU 12. Measurement checks all 12 workloads on both targets before timing.

```sh
python3 -B -m bench.updates.oawk-numeric-next.run --check
export QEMU_AARCH64=/path/to/qemu-aarch64
bootstrap/tools/oawk/verify.sh
python3 -B -m bench.updates.oawk-numeric-next.run --replay
python3 -B -m bench.updates.oawk-numeric-next.run --measure > /tmp/oawk-fresh.json
```
