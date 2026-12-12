# Directory suffix filtering in odu

The [new walker](../../../bootstrap/tools/odu/walk.oil) filtered the same
packed directory listing faster in all 41 pairs for each of five patterns.
**The complete command did not consistently improve.** For `*.r?`, only
the first of three command studies showed a paired interval entirely below
zero. In the longest run the new executable finished later in 129 of 251
rounds. Its standalone Linux x64 image grew from 81,559 to 83,335 bytes.

For listings of at least 64 bytes, the walker checks 64 bytes at a time
for name terminators and a required literal near each terminator. It tests
the complete suffix at each candidate and copies runs of retained names
together. This works for literal suffixes without slashes, optionally
ending in one `?`. The individual checks still handle patterns that can
cross a slash. Every retained entry still needs a metadata lookup.

All times below are milliseconds. Each **change** is the median of
after minus before within each pair, with an individual 95% sign-test
interval. **Wins** count pairs where the new Oil image finished sooner.
Each column of elapsed times is a separate median. Subtracting those
columns can yield a different answer.

## Filtering a listing in memory

The [driver](filter.oil) replaces only the walker's entry point. It reads
one 1,632-byte listing from a regular file. The [128 names](pkg000.txt)
preserve the observed tmpfs order in `pkg000`. Each packed record starts
with byte 8 for a regular file and ends with NUL. The driver restores and
filters this listing **4,096 times per process** and writes the last result.
The old driver calls `du_filter_suffix` and the new driver calls
`du_filter_blocks`. The harness checks the exact retained records against
Python's byte-oriented `fnmatchcase`. These timings include restoration,
startup and output but exclude directory enumeration and file metadata.
The [raw pairs](isolated.json) measure the cost of the two routines.

| Series | Pattern | Before | After | Change [95% interval] | Wins |
|---|---|---:|---:|---:|---:|
| isolated | `*.r?` | 3.436 | 2.254 | -1.181 [-1.201, -1.155] | 41/41 |
| isolated | `*.rs` | 3.622 | 1.974 | -1.643 [-1.668, -1.627] | 41/41 |
| isolated | `*.rust` | 3.857 | 1.566 | -2.294 [-2.313, -2.275] | 41/41 |
| isolated | `*.zzz` | 2.508 | 0.728 | -1.779 [-1.803, -1.751] | 41/41 |
| isolated | `*t` | 3.644 | 1.966 | -1.677 [-1.695, -1.654] | 41/41 |

## Complete walks on tmpfs

The [first](first.json), [repeat](repeat.json) and [long](long.json)
series each used a fresh [command fixture](../commands/run.py) of 128
directories with 128 files of 4,096 bytes each. The runner finished all
rounds of one workload before starting the next. The
[five-command study](../../updates/command-followup.json)
interleaved different workloads and measured an earlier pair of revisions.
Its times are not directly comparable to these focused measurements.

The two filtered workloads use `-skl --exclude=PATTERN .`. Blood uses
`-j 1 -skl --exclude PATTERN .`. The unfiltered controls use `-skl .`
for allocated KiB and `-sbl .` for apparent bytes, again with `-j 1` for
Blood. For `*.r?`, the fixture sums retained allocation blocks independently,
including directories, and checks for changes after timing. GNU du supplies
the other three oracles. Every invocation must return zero, leave stderr
empty and match stdout exactly.

| Series | Workload | Before | After | GNU du | Blood bdu | Change [95% interval] | Wins |
|---|---|---:|---:|---:|---:|---:|---:|
| first | `*.r?` | 2.938 | 2.909 | 4.348 | 4.553 | -0.049 [-0.066, -0.011] | 62/101 |
| first | `allocated` | 4.489 | 4.432 | 5.320 | 5.988 | -0.031 [-0.094, +0.034] | 56/101 |
| first | `apparent` | 6.258 | 6.293 | 7.209 | 7.947 | +0.023 [-0.156, +0.178] | 49/101 |
| first | `*.rs` | 4.658 | 4.693 | 6.297 | 6.251 | -0.046 [-0.202, +0.056] | 54/101 |
| repeat | `*.rs` | 8.754 | 8.485 | 10.437 | 10.365 | -0.082 [-0.226, +0.047] | 57/101 |
| repeat | `apparent` | 8.941 | 9.019 | 9.689 | 10.256 | +0.092 [-0.096, +0.209] | 46/101 |
| repeat | `allocated` | 8.520 | 8.513 | 9.271 | 10.056 | +0.060 [-0.104, +0.196] | 46/101 |
| repeat | `*.r?` | 4.009 | 3.842 | 5.448 | 5.853 | -0.105 [-0.187, +0.014] | 59/101 |
| long | `*.r?` | 8.347 | 8.421 | 9.819 | 10.196 | +0.019 [-0.075, +0.065] | 122/251 |
| long | `*.rs` | 8.835 | 8.660 | 10.636 | 10.173 | -0.083 [-0.163, +0.001] | 141/251 |
| long | `allocated` | 9.914 | 9.882 | 10.724 | 11.479 | -0.050 [-0.139, +0.043] | 133/251 |
| long | `apparent` | 4.283 | 4.299 | 5.163 | 5.785 | -0.067 [-0.100, -0.018] | 145/251 |

These warm runs used logical CPU 8 on a shared AMD Ryzen AI Max+ 395,
GNU du 9.12 and Blood bdu 0.1.1. Each series discards two warmup rounds
per workload. The runner shuffles the Oil pair internally and shuffles the
pair as a group with each external command. The isolated study shuffles
only the two drivers. The clock spans process launch, execution, pipe
collection and exit. Input opening and verification are outside the timer.
Each JSON file retains the original round order, raw nanoseconds including
warmups, seed and image hashes. Each sample is a one-element row. The
saved commands use executable basenames in place of local paths.

Both Oil builds were faster than the external commands by median on all
twelve full-walk rows. That comparison cannot establish an effect of this
change. The `*.rs` intervals include zero in all three studies. The
unfiltered apparent-size control improved in the long run even though it
skips filtering. Shared load, serial correlation and multiple comparisons
limit conclusions about small changes. The intervals use
[paired_wall](../../gaps.py) without correction for multiple comparisons.

## Verify or reproduce

From the repository root, [check.py](check.py) checks the recorded
configuration, order, sample counts, medians, paired results and table
rows without building programs or taking timings.

```sh
python3 -B -m bench.agent.suffix.check
```

The [runner](run.py) extracts the walker and dependencies from local
commits `eda50d27393af5a4cd99948c768096dc96d9a5e4` and
`639e21d6c7547c9ed635d4fee82f3e44925dd170`. Both use the measured
Linux x64 seed at `1e0e2619b1093ef319f6d583dfc8a45e1d6bacad`. The runner
checks the seed and built executable hashes before execution.

Use Python 3.11+, Linux x64, local Git history and an executable temporary
filesystem. The complete walks also need GNU du at `/usr/bin/du`, GNU
coreutils, at least 128 MiB free on tmpfs and the matching pinned
[Blood binary](../../results/freestanding.json) at `out/bdu` or in the
directory given by `--blood-dir`. The runner never downloads a binary.
The original Oil binaries and isolated listing were on Btrfs. The replay
builds and stores its inputs under `TMPDIR`, so filesystem placement can
differ. Choose an available CPU and run one series at a time. Use
`--runs 1` for a smoke check.

```sh
export TMPDIR=/tmp
for series in isolated first repeat long; do
    python3 -B -m bench.agent.suffix.run "$series" --core 8 > "/tmp/odu-$series.json"
done
```
