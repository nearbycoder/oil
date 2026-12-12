# Freestanding ojq ordering

Updated ojq took less time than `b7478b0` in **248 of 248 paired runs** on
the eight ordering workloads below. Native jq 1.8.2 finished first in all
248. The packed projection control showed no clear change between Oil
builds. The x64 image grew by 1,604 bytes, from 342,250 to 343,854.

The comparator scans each decimal once for its point and exponent. For
plain decimals with matching signs it compares the whole digit counts,
then compares aligned bytes and ignores trailing fractional zeros. It
keeps the existing significant-digit alignment for exponents and possible
signed-zero ties. String and decimal comparisons share a byte comparison
that checks the first byte before walking the common length.

## Measurements

Each ordering case has 100 arrays of 200 values. The commands use
`-c sort` except where noted. The control uses the [command study](../../agent/commands/)
input of 150,000 JSON objects with alternating true, false and null.
The table gives median wall times in ms. Saved time uses the two Oil
medians. Differences are the median of paired after-minus-before times
in ms, with per-case 95% sign-test intervals.

| Workload | Before | After | Saved | Paired difference [95% interval] | jq |
|---|---:|---:|---:|---:|---:|
| Eight-digit IDs | 38.855 | 16.305 | 58.0% | −22.618 [−22.796, −22.404] | 9.758 |
| Signed integers up to 21 digits | 72.673 | 24.031 | 66.9% | −48.504 [−49.132, −47.334] | 13.237 |
| Signed prices in hundredths | 38.352 | 16.943 | 55.8% | −21.417 [−21.780, −21.288] | 9.947 |
| Scientific notation | 51.835 | 38.881 | 25.0% | −12.676 [−13.499, −12.503] | 13.692 |
| Scores 0–49, `-c unique` | 28.686 | 12.790 | 55.4% | −15.924 [−16.164, −15.862] | 7.265 |
| API paths with shared prefixes | 21.830 | 17.273 | 20.9% | −4.544 [−4.617, −4.461] | 13.349 |
| 32-digit hex strings | 16.766 | 15.370 | 8.3% | −1.442 [−1.540, −1.344] | 13.922 |
| Event objects, `-c 'sort_by(.time)'` | 72.295 | 50.627 | 30.0% | −21.671 [−21.973, −21.518] | 26.686 |
| Projection control, `.ok` | 3.449 | 3.463 | −0.4% | +0.103 [−0.083, +0.121] | 63.847 |

The [runner](run.py) used the manifest-checked Linux x64 compiler and
ojq sources from `b7478b0` for both builds, substituting only
`query.oil` and `output.oil` from the checkout in the updated image.
Each invocation read a file on tmpfs. Timing included process startup,
piped output and exit. Every run had to return success, produce empty
stderr and match the entire stdout of an untimed jq invocation.

[Raw samples](samples.json) include two discarded warmup rounds and
31 measured rounds on logical CPU 15 of a shared AMD Ryzen AI Max+ 395
Linux x64 host with Python 3.14.8. Seed 73547 shuffled cases, the order
of adjacent Oil builds and whether jq ran before or after the pair.
Host activity and warm caches can affect results. Intervals assume
independent rounds with a common median and have no adjustment for
multiple comparisons. These results cover the listed inputs only.

## Reproduction

Run from the repository root with the historical commit available locally.
Choose a logical CPU available to the process. The QEMU variable enables
the ARM64 correctness tests. Timings use only native x64 binaries.

```sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tools/ojq/verify.sh
TMPDIR=/tmp python3 -B -m bench.updates.ojq-followup.run --core 15 > /tmp/ojq-followup.json
```
