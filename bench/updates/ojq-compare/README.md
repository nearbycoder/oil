# Static comparisons in freestanding ojq

Median wall time fell **29.76% to 60.30%** on nine filters that compare
single values. The updated ojq finished ahead of the previous build in
**279 of 279** paired runs on those filters. **jq and bjq were faster
in every one of those runs.** For example, the time to compare 20,000
mixed pairs fell from 73.851 to 38.957 ms. jq took 13.030 ms and bjq
took 8.033 ms on that same input.

The `literal` control regressed. Its median rose 3.89% and the paired
difference was +0.803 ms, with a 95% interval of +0.398 to +1.337 ms.
Four other controls and six ordering cases also had higher medians.
The paired intervals include zero for all six remaining controls and
all eleven ordering cases. The x64 executable grew by 1,836
bytes to 356,801 bytes. ARM64 grew by 2,180 bytes to 408,932 bytes.

Across all 27 cases, the updated ojq won 524 of 837 pairs against the
previous build. Each ojq build won 341 against jq and 159 against bjq.
Both beat the peers on packed projection, wide integers, prices, hex
strings and exponents by paired median. Both trailed the peers on close
decimals, the six other controls and the nine direct comparisons. On
the remaining six ordering cases, both beat jq and trailed bjq. These
counts give the same weight to each case, including filters that share
input data.

## Results

Each time is a median in milliseconds per process. Saved time uses
`100 × (1 − after / before)` with unrounded medians. Differences use
the median of the 31 within-round differences, with a two-sided
[95% sign-test interval](../../gaps.py). Negative differences favor
the updated ojq. Wins count rounds it finished ahead of that column's
comparison tool. The tables list nine direct comparisons, seven controls
and eleven ordering cases in that order.

| Case | Before | After | Saved | After − before [95% interval] | Wins |
|---|---:|---:|---:|---:|---:|
| `equality` | 73.851 | 38.957 | +47.25% | -35.084 [-36.392, -34.418] | 31 |
| `fields` | 50.543 | 30.813 | +39.04% | -20.045 [-20.633, -19.655] | 31 |
| `threshold` | 44.448 | 28.920 | +34.94% | -15.559 [-15.967, -15.216] | 31 |
| `diff` | 29.924 | 19.168 | +35.95% | -10.793 [-11.085, -10.582] | 31 |
| `match` | 31.822 | 21.094 | +33.71% | -10.672 [-10.828, -10.550] | 31 |
| `nested` | 57.903 | 31.652 | +45.34% | -26.190 [-27.080, -25.591] | 31 |
| `joined` | 49.774 | 19.761 | +60.30% | -29.939 [-30.976, -29.190] | 31 |
| `iterator` | 36.231 | 25.450 | +29.76% | -10.783 [-11.021, -10.537] | 31 |
| `self` | 42.660 | 26.657 | +37.51% | -16.597 [-17.504, -16.001] | 31 |
| `control` | 51.819 | 51.791 | +0.05% | +0.208 [-0.245, +0.544] | 14 |
| `multikey` | 72.471 | 71.575 | +1.24% | +0.453 [-1.680, +1.490] | 14 |
| `identity` | 34.739 | 35.437 | -2.01% | +0.492 [-0.098, +0.860] | 10 |
| `literal` | 33.889 | 35.206 | -3.89% | +0.803 [+0.398, +1.337] | 7 |
| `length` | 32.912 | 33.173 | -0.79% | +0.132 [-0.358, +0.532] | 15 |
| `first` | 26.575 | 26.817 | -0.91% | +0.331 [-0.125, +0.503] | 10 |
| `projection` | 3.225 | 3.299 | -2.31% | +0.038 [-0.020, +0.155] | 13 |
| `ids` | 1.409 | 1.434 | -1.76% | +0.052 [-0.030, +0.074] | 15 |
| `scores` | 0.994 | 1.002 | -0.78% | +0.033 [-0.057, +0.069] | 15 |
| `wide` | 2.598 | 2.593 | +0.22% | +0.003 [-0.039, +0.059] | 15 |
| `prices` | 1.797 | 1.787 | +0.55% | -0.033 [-0.061, +0.034] | 17 |
| `paths` | 3.060 | 3.099 | -1.28% | +0.052 [-0.014, +0.075] | 12 |
| `hashes` | 2.255 | 2.263 | -0.33% | +0.023 [-0.050, +0.052] | 13 |
| `large` | 8.315 | 8.264 | +0.61% | -0.033 [-0.098, +0.062] | 17 |
| `exponents` | 11.391 | 11.342 | +0.43% | -0.000361 [-0.054, +0.071] | 16 |
| `precision` | 11.057 | 11.079 | -0.20% | +0.015 [-0.056, +0.032] | 15 |
| `entries` | 19.562 | 19.644 | -0.42% | -0.009 [-0.147, +0.082] | 16 |
| `stable` | 19.114 | 19.097 | +0.09% | +0.022 [-0.019, +0.092] | 11 |

| Case | jq | After − jq [95% interval] | Wins | bjq | After − bjq [95% interval] | Wins |
|---|---:|---:|---:|---:|---:|---:|
| `equality` | 13.030 | +26.135 [+25.677, +27.130] | 0 | 8.033 | +31.135 [+30.513, +32.018] | 0 |
| `fields` | 11.658 | +19.257 [+18.821, +19.408] | 0 | 4.105 | +26.712 [+26.324, +27.104] | 0 |
| `threshold` | 10.932 | +18.053 [+17.854, +18.437] | 0 | 4.107 | +24.874 [+24.615, +25.205] | 0 |
| `diff` | 11.529 | +7.492 [+7.323, +7.778] | 0 | 2.980 | +16.129 [+15.924, +16.389] | 0 |
| `match` | 12.246 | +8.674 [+8.608, +8.853] | 0 | 2.565 | +18.484 [+18.097, +18.703] | 0 |
| `nested` | 12.197 | +19.481 [+19.306, +20.426] | 0 | 5.313 | +26.378 [+26.065, +27.509] | 0 |
| `joined` | 8.435 | +11.376 [+11.223, +11.663] | 0 | 4.576 | +15.250 [+15.046, +15.481] | 0 |
| `iterator` | 12.139 | +13.421 [+13.223, +13.794] | 0 | 2.835 | +22.651 [+22.243, +22.854] | 0 |
| `self` | 9.976 | +16.423 [+16.159, +16.814] | 0 | 5.046 | +21.598 [+21.260, +21.791] | 0 |
| `control` | 13.946 | +38.081 [+37.599, +38.584] | 0 | 4.313 | +47.519 [+47.230, +48.075] | 0 |
| `multikey` | 14.645 | +57.057 [+56.494, +60.305] | 0 | 5.917 | +65.700 [+65.279, +68.779] | 0 |
| `identity` | 13.548 | +21.929 [+21.359, +22.333] | 0 | 1.647 | +33.808 [+32.928, +34.283] | 0 |
| `literal` | 9.421 | +25.914 [+25.031, +26.266] | 0 | 4.248 | +31.050 [+30.113, +31.428] | 0 |
| `length` | 9.946 | +23.233 [+22.792, +23.905] | 0 | 1.117 | +32.068 [+31.816, +32.588] | 0 |
| `first` | 11.907 | +14.987 [+14.688, +15.269] | 0 | 5.203 | +21.761 [+21.350, +21.916] | 0 |
| `projection` | 65.755 | -62.527 [-63.288, -61.210] | 31 | 5.746 | -2.410 [-2.505, -2.360] | 31 |
| `ids` | 9.806 | -8.364 [-8.656, -8.252] | 31 | 0.893 | +0.553 [+0.521, +0.582] | 0 |
| `scores` | 7.227 | -6.237 [-6.532, -6.079] | 31 | 0.723 | +0.299 [+0.230, +0.327] | 4 |
| `wide` | 13.368 | -10.838 [-10.981, -10.611] | 31 | 6.655 | -4.000 [-4.157, -3.908] | 31 |
| `prices` | 10.077 | -8.346 [-8.492, -8.197] | 31 | 11.738 | -9.932 [-10.109, -9.862] | 31 |
| `paths` | 13.387 | -10.260 [-10.736, -10.065] | 31 | 2.799 | +0.374 [+0.311, +0.429] | 0 |
| `hashes` | 14.062 | -11.728 [-11.947, -11.616] | 31 | 2.662 | -0.370 [-0.410, -0.320] | 31 |
| `large` | 13.882 | -5.636 [-5.925, -5.532] | 31 | 1.034 | +7.227 [+7.085, +7.389] | 0 |
| `exponents` | 13.737 | -2.479 [-2.677, -2.362] | 31 | 14.760 | -3.421 [-3.585, -3.329] | 31 |
| `precision` | 7.942 | +3.050 [+2.948, +3.202] | 0 | 10.411 | +0.606 [+0.565, +0.672] | 0 |
| `entries` | 27.451 | -7.832 [-8.074, -7.543] | 31 | 7.760 | +11.792 [+11.614, +11.951] | 0 |
| `stable` | 28.649 | -9.366 [-9.535, -8.888] | 31 | 6.225 | +12.889 [+12.721, +13.059] | 0 |

## Filters and inputs

The [evaluator](../../../bootstrap/tools/ojq/expression.oil) can
compare two single-valued operands directly. These can be the input,
literals or paths from the input with static fields and literal
subscripts. The evaluator can use the same shortcut inside another
filter. Path tracking, multiple results, unsuccessful lookups that
return no value and resource limits can require the ordinary evaluator.
The revision also changes binary operator dispatch. This experiment
measures the whole revision.

The [fixture generator](run.py) reuses all 13 cases from the
[ordering study](../ojq-radix/), including their filters, input hashes
and jq output hashes. The `equality` case compares `.[0] == .[1]` on
20,000 pairs with decimal spellings, large integers, object key order,
strings and nested arrays. Five other filters use that same file.
`self` compares `. == .`. The controls `identity`, `literal`, `length`
and `first` use `.`, `true`, `length` and `.[0]` respectively. The
remaining original cases cover eleven sorts or deduplications and
`projection`, which extracts `.ok` from 150,000 objects.

Seed 721105 generates another 16,000 records. Each `actual` is a
random integer from 0 through 399. The `goal` is equally likely to be
that value or a fresh draw from the same range. The region cycles
through 20 names. The nine cases below use those same values. Batches
contain 160 records each. All filters except `projection` use `-c`.

| Case | Input | Filter |
|---|---|---|
| `fields` | Objects | `.actual >= .goal` |
| `threshold` | Objects | `.actual < 100` |
| `diff` | Batches | `map(.goal != .actual)` |
| `match` | Batches | `map(select(.goal == .actual)) \| length` |
| `nested` | Nested objects | `.metrics.actual <= .target` |
| `joined` | Integer pairs | `.[1] == .[0]` |
| `iterator` | Batches | `.[] \| select(.actual > .goal) \| .region` |
| `control` | Objects | `.actual + .goal` |
| `multikey` | Objects | `.actual == (.goal, 0)` |

The last two are controls for arithmetic and a comparison with two
right-hand results.

## Protocol and limits

Both revisions passed all 27 filters against jq 1.8.2 on Linux x64 and
under QEMU AArch64 11.1.4. The pinned bjq 0.1.1 passed all 27 on x64.
No cases were excluded. The runner requires exit zero, empty stderr
and byte-identical stdout in preflight, warmups and measured rounds.
The emulated runs check correctness only.

The [raw samples](samples.json) record two warmup rounds and 31 timed
rounds on logical CPU 15 of a shared AMD Ryzen AI Max+ 395 Linux x64
host. Each native process received the same filter and named Btrfs file
for its case. Wall time covers startup, reading the file, capturing
stdout and stderr and process exit. Output validation follows the timer.
Python 3.14.8 used seed 97031 to shuffle cases, the order within each
adjacent ojq pair and the position of the pair relative to jq and bjq.

Warm caches, other work on the host and the cost of launching a process
can affect these results. The intervals assume independent rounds with
a common median and have no adjustment for multiple comparisons. The
inputs are synthetic. In particular, the nine direct comparisons exercise
the updated evaluator deliberately. Their speedups do not estimate
performance on arbitrary queries.

## Reproduction

The [manifest](manifest.json) pins the study, the earlier generators,
the compiler and both source commits. The runner uses the x64 seed
from `35540f852855338f3c9ef5145962f71adbb5b511` to build both Linux
targets. The updated build replaces only `tools/ojq/expression.oil`
with the copy from `88d315f9e71bf6fdd3f48b589205db0037a16aca`.
Both baseline images match the previous ordering study's updated
images byte for byte.

From the repository root, use Python alone to check the saved evidence
offline. This regenerates the inputs and execution order, checks the
pinned digests, recomputes the medians and paired statistics and checks
the two results tables.

```sh
python3 -B -m bench.updates.ojq-compare.run --check
```

For an untimed replay on Linux x64, have both commits available locally
and the recorded jq, bjq and QEMU executables. Put jq on PATH and set
`LD_LIBRARY_PATH` if needed by QEMU. The runner rebuilds in a temporary
directory, checks executable hashes and verifies each output against
jq and the saved digest.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
python3 -B -m bench.updates.ojq-compare.run --replay --blood-dir /path/to/blood12
```

To collect fresh JSON on stdout, set `TMPDIR` to a Btrfs directory
and replace `--replay` with `--measure --core 15`. Choose an available
CPU if necessary. Measurement includes the same preflight.
