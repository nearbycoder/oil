# Freestanding oawk grouped totals

On shared Linux x64 CPU 13, unfiltered grouping fell from **11.148 to
3.329 ms** for 8,000 log records. That saves 70.13% against the binary
that regressed in the [anchored filter study](../oawk-followup/).
GNU awk still finished in 1.811 ms and bawk in 0.656 ms. The new
measurements cover the combined changes below. They do not identify the
cause of the earlier 2.66% regression.

The updated interpreter beat the baseline in **561 of 561 pairs**.
GNU awk beat the update in all 561 interpreter comparisons. Pinned
bawk beat it in all 510 interpreter comparisons it could run and
rejected the nested array program with a syntax error.

## Results

Times are median wall milliseconds over [51 paired rounds](samples.json).
Change compares the two oawk medians. The paired column gives the median
of after minus before within each round and its two-sided 95% sign-test
interval, in milliseconds.

| Grouping workload | Before | After | Change | Paired difference [95% interval] | GNU awk | bawk |
|---|---:|---:|---:|---:|---:|---:|
| Unfiltered totals | 11.148 | 3.329 | -70.13% | -7.814 [-7.890, -7.690] | 1.811 | 0.656 |
| Record filter | 8.719 | 3.953 | -54.66% | -4.798 [-4.827, -4.712] | 2.069 | 0.843 |
| Field filter | 10.676 | 4.294 | -59.78% | -6.405 [-6.465, -6.346] | 2.126 | 1.513 |
| 1,024 keys | 23.136 | 8.296 | -64.14% | -14.796 [-14.957, -14.577] | 3.236 | 1.344 |
| Comma-delimited totals and counts | 36.242 | 13.644 | -62.35% | -22.544 [-22.815, -22.311] | 4.623 | 1.573 |
| Nested arrays | 52.000 | 35.778 | -31.20% | -16.103 [-16.404, -15.950] | 7.023 | — |
| Last of 128 fields | 12.881 | 8.978 | -30.30% | -3.889 [-3.951, -3.844] | 4.128 | 2.283 |

| Other workloads | Before | After | Change | Paired difference [95% interval] | GNU awk | bawk |
|---|---:|---:|---:|---:|---:|---:|
| Error records | 6.518 | 2.548 | -60.91% | -3.967 [-4.053, -3.890] | 1.588 | 0.508 |
| Long error records | 6.571 | 1.713 | -73.93% | -4.866 [-4.924, -4.775] | 1.275 | 0.572 |
| Every record matches | 13.322 | 6.868 | -48.45% | -6.507 [-6.588, -6.464] | 2.553 | 0.724 |
| Mixed branches | 44.332 | 40.246 | -9.22% | -4.209 [-4.398, -4.112] | 3.504 | 6.710 |
| Packed sum | 3.153 | 3.112 | -1.29% | -0.092 [-0.122, +0.082] | 14.658 | 3.421 |

The separate packed sum path is unchanged. It won 30 pairs and lost
21 against baseline, with an interval spanning zero. It beat GNU awk
in all 51 rounds and bawk in 49, losing twice to bawk. The x64 executable
grew by 3,420 bytes, from 178,324 to 181,744.

## What changed

The [interpreter](../../../bootstrap/tools/oawk/engine.oil) resolves
constant field numbers at parse time and evaluates simple operands
without creating expression frames. Standalone arithmetic updates such
as `s[$2] += $3` can read a field directly and update an existing
scalar or array slot with the usual checked binary64 arithmetic.
Raw keys keep their exact byte spelling. Edited fields still use their
stored type and value. Nested arrays, dynamic subscripts and expressions
that consume the result of an update use the general evaluator.

The [reader](../../../bootstrap/tools/oawk/main.oil) copies input cells
in bulk and scans for single-byte record separators with a local cursor.
For [whitespace records](../../../bootstrap/tools/oawk/records.oil)
the interpreter finds fields only as far as needed. A literal regex can
test the record or a fixed field directly before an action requests
more fields. Reading `NF` or rebuilding a record finishes the split.

## Inputs and checks

The [runner](run.py) reuses all eight [original fixtures](../oawk-followup/run.py),
including the 150,000-row packed sum. The three regional totals group
field three by field two. The filters select error and warning records
using either the record prefix or field one.

Three new programs read 16,384 rows with 1,024 account keys. One sums
signed integers and checks the number of keys and the sum of squared
totals. The comma-delimited program combines counts with sums of signed
quarter units. The nested program visits all 13,312 account and consumer
pairs. A fourth program groups `$NF` by the first field of 4,096
128-field records, forcing a full split.

The [verification suite](../../../bootstrap/tools/oawk/verify.sh)
passed on Linux x64 and emulated ARM64. Each target passed 707 CLI
and 373 interpreter comparisons with GNU awk, invalid-input checks,
record edits, the number suite, and 15,237 regex matches and 26 invalid
patterns. The ARM64 seed reproduced the cross-built ARM64 executable
byte for byte. QEMU 11.1.4 also ran all 12 updated workloads against
the GNU awk outputs outside the timer.

## Protocol and reproduction

Both builds use the manifest-checked Linux x64 seed from
`c4a08aab07568a1df8e7ccb795de5694ee0448f4`. The second build replaces
only `records.oil`, `engine.oil` and `main.oil` with checkout copies.
The baseline executable's SHA-256 matches the prior study's updated
executable. Both images pass the ELF layout check. GNU awk 5.4.1 supplied
expected output. The runner checks the SHA-256 of bawk 0.1.1 against
the [command study](../../agent/commands/) and probes each program before
timing it. Every timed execution must return success, empty stderr
and the exact reference stdout.

The host was a shared AMD Ryzen AI Max+ 395 running Linux x64. The
runner pinned itself and its children to logical CPU 13. Seed 73547
shuffled workloads, the order within each adjacent oawk pair and the
position of the peers in every round. Two warmup rounds preceded the
51 measured rounds. Each process read a tmpfs file through stdin.
Elapsed time covers startup, execution, output capture and exit.
Warm caches and concurrent work can affect results. The
[intervals](../../gaps.py) assume independent rounds with a common
median and have no adjustment for multiple comparisons.

Run from the repository root with the baseline available locally.
Set `LD_LIBRARY_PATH` if the emulator needs a separate library directory.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
bootstrap/tools/oawk/verify.sh
TMPDIR=/tmp python3 -B -m bench.updates.oawk-groups.run \
  --core 13 --runs 51 --bawk /path/to/bawk > /tmp/oawk-groups.json
```
