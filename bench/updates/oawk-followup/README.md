# Freestanding oawk anchored filters

A filter that requires a match at byte zero used to retry at every later
byte after a miss. The [matcher](../../../bootstrap/tools/oawk/regex.oil)
now checks whether the compiled entry jump points directly to a
beginning-of-input assertion. It then starts the search only at zero and
follows active paths until they finish. This distinction keeps the second
branch of `^ERROR|timeout` eligible anywhere in the record.

In [31 paired rounds](samples.json), the update beat `1462112` in all
155 pairs across the five anchored filters. The largest savings came
from rejecting long records. **GNU awk and bawk were still faster in
every round on the seven interpreter workloads.** The packed sum beat
GNU awk in 31 rounds and bawk in 30.

## Timings

Wall times are medians in milliseconds. Change compares the two Oil
medians. The difference column gives the median of within-round after
minus before times and a two-sided 95% sign-test interval in milliseconds.

| Workload | Before | After | Change | Paired difference [95% interval] | GNU awk | bawk |
|---|---:|---:|---:|---:|---:|---:|
| Error records | 23.376 | 6.572 | −71.88% | −16.817 [−17.306, −16.700] | 1.820 | 0.543 |
| Long error records | 52.052 | 6.580 | −87.36% | −45.397 [−46.538, −44.974] | 1.511 | 0.641 |
| Grouped totals, record filter | 25.310 | 9.018 | −64.37% | −16.429 [−16.923, −16.304] | 2.265 | 0.926 |
| Grouped totals, field filter | 12.361 | 10.994 | −11.06% | −1.454 [−1.503, −1.386] | 2.301 | 1.518 |
| Every record matches | 15.270 | 14.213 | −6.92% | −1.024 [−1.086, −0.924] | 2.712 | 0.751 |
| Mixed branches | 44.273 | 44.559 | +0.65% | +0.010 [−0.192, +0.257] | 3.586 | 6.680 |
| Unfiltered grouped totals | 11.297 | 11.598 | +2.66% | +0.271 [+0.185, +0.408] | 1.970 | 0.687 |
| Packed sum | 3.136 | 3.129 | −0.22% | +0.063 [−0.073, +0.102] | 14.640 | 3.397 |

Unfiltered grouping slowed down in 27 of 31 pairs even though that
script makes no regex calls. The cause is undetermined. The mixed-branch
and packed-sum intervals include zero. The Linux x64 image grew by 132
bytes, from 178,192 to 178,324.

## Scope and reproduction

The [runner](run.py) generates 8,000 log records with an error every
20th row. The long case uses 512 records with 2,048 extra bytes each.
The error filter sums column three for `/^ERROR /`. Grouped filters
total that column by region using `/^(ERROR|WARN) /` on the record or
`/^(ERROR|WARN)$/` on field one. Controls cover every row matching,
`/^ERROR|timeout/`, unfiltered grouping, and the 150,000-row whitespace
sum from the [command study](../../agent/commands/).

Both builds use the manifest-checked Linux x64 seed and sources from
`1462112ec78cf6fb10185046fe16157f439fb0ae`. The updated build substitutes
only the checkout's `regex.oil`. GNU awk 5.4.1 supplied the expected
output. The pinned bawk 0.1.1 binary matched its SHA-256 and passed all
eight untimed probes. Every measured process received identical arguments
and input for its workload and had to return success, empty stderr and
the exact GNU awk stdout.

Measurements used logical CPU 10 on a shared AMD Ryzen AI Max+ 395 Linux
host with tmpfs input files. Timing covers startup, execution, piped
output and exit. Two warmups preceded 31 measured rounds. Seed 73547
shuffled workloads, the order within each adjacent Oil pair and the
position of both peers. Host load and warm caches can affect results.
Intervals assume independent rounds with a common median and have no
adjustment for multiple comparisons.

Run from the repository root with the baseline available locally.
ARM64 uses QEMU for correctness checks only. To reproduce the bawk
comparison, supply the [pinned binary](../../agent/commands/#reproduce).

```sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tools/oawk/verify.sh
TMPDIR=/tmp python3 -B -m bench.updates.oawk-followup.run \
  --core 10 --bawk /path/to/bawk > /tmp/oawk-samples.json
```
