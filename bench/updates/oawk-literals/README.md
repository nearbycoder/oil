# Literal alternatives and grouped updates in freestanding oawk

Filtering and grouping 8,000 log records took **2.527 ms**, down
**32.03%** from 3.717 ms. GNU awk took 3.177 ms and bawk took
1.237 ms. The new oawk finished ahead of GNU awk and behind bawk
in all 51 rounds. A [separate run](repeat/samples.json) of 16 cases
put oawk at 2.490 ms, down 32.69% on the same input.

The `branches_totals` script adds field three by region on lines
containing any of three literal strings.

```awk
/ERROR|WARN|timeout/ {s[$2]+=$3} END{print s["west"],s["east"],s["south"]}
```

All four native commands and both ARM64 builds printed
`326085 331063 332129` followed by a newline. In the [full run](samples.json),
the median paired difference for oawk against GNU awk was
−0.621 ms [−0.664, −0.604]. Against bawk the gap was
+1.346 ms [+1.321, +1.355]. Brackets give 95% intervals.

## What changed

The [previous matcher](../oawk-starts/) could skip positions where a
match could never start. The [new matcher](../../../bootstrap/tools/oawk/regex.oil)
also compares complete literal alternatives directly. Each branch
must consist of literal bytes, optionally preceded by a begin assertion.
At the earliest matching position all eligible alternatives compete
for the longest span. A partial branch at an input boundary can still
change the result. The normal matcher handles captures, classes,
case folding and any other instructions that prevent a direct comparison.

The [interpreter](../../../bootstrap/tools/oawk/engine.oil) now runs
an initial sequence of standalone arithmetic updates before entering
the general action stack. It resets temporary storage before each
update and resumes normal evaluation at the first other statement.
Tests of raw fields and array keys read the start and size together
from the [field table](../../../bootstrap/tools/oawk/records.oil).
Edited fields still use the typed evaluator. Several frequently used
scalar and rule operations now read and write cells directly.

These changes were measured together. Unfiltered grouping improved
14.06% and the 1,024-account case improved 12.60%. Both had slowed in
the previous study. The dense regex input, with 32 near misses on each
line, improved 81.83%. The fallback case `group_totals` still took
31.500 ms versus 3.813 ms for GNU awk and 6.009 ms for bawk.

## Controls and selection

An earlier draft slowed the `long` control by **3.89%** over 51
rounds, from 1.297 to 1.347 ms. Its paired change was +0.031 ms
[+0.024, +0.045]. We discarded that draft because the entire paired
interval indicated a slowdown on long records. The final revision
centralizes access to a field's packed span and uses it for raw array
keys too. The long-record median then fell by 5.01% in the full study
and 6.90% in the repeat. These timings do not establish the cause of
the earlier slowdown. Neither table includes that exploratory binary.

The full run has 48 paired intervals below zero. The other two,
`packed` and `case`, include zero. In the repeat, 15 intervals were
below zero. The packed sum rose 1.40% with an interval spanning zero.
The repeat reused the same machine and selected inputs, with a
different schedule resulting from the smaller case list. Both studies
followed exploratory timing on this host. Shared CPU load, caches and
the choice of controls limit how well the results generalize.

## Full study

The two result tables use median wall **milliseconds**. Change compares
unrounded oawk medians. Paired ms is the median of 51 within-round
differences, after minus before. The [sign-test interval](../../gaps.py)
applies to one comparison at a time, without adjustment for the
number of cases. Wins count rounds when the new oawk beat the baseline.
Raw warmup and measured times are integer nanoseconds.

| Workload | Before | After | Change | Paired ms [95% interval] | Wins | GNU awk | bawk |
|---|---:|---:|---:|---:|---:|---:|---:|
| records | 1.955 | 1.579 | -19.20% | -0.392 [-0.399, -0.381] | 51 | 1.553 | 0.479 |
| long | 1.374 | 1.305 | -5.01% | -0.083 [-0.099, -0.067] | 49 | 1.176 | 0.549 |
| grouped | 3.481 | 3.172 | -8.87% | -0.274 [-0.291, -0.263] | 51 | 2.073 | 0.849 |
| field | 3.624 | 3.335 | -7.98% | -0.278 [-0.298, -0.263] | 51 | 2.048 | 1.471 |
| all_match | 5.649 | 2.953 | -47.73% | -2.682 [-2.727, -2.648] | 51 | 2.483 | 0.715 |
| mixed_branches | 3.101 | 2.289 | -26.19% | -0.827 [-0.841, -0.793] | 50 | 3.526 | 6.706 |
| unfiltered | 3.035 | 2.608 | -14.06% | -0.446 [-0.469, -0.426] | 51 | 1.776 | 0.652 |
| packed | 2.910 | 2.909 | -0.04% | -0.023 [-0.053, +0.054] | 26 | 14.606 | 3.232 |
| many_keys | 7.524 | 6.576 | -12.60% | -0.978 [-1.019, -0.952] | 51 | 3.234 | 1.339 |
| nested | 33.436 | 32.620 | -2.44% | -0.980 [-1.216, -0.699] | 41 | 7.265 | — |
| delimited | 12.198 | 10.619 | -12.94% | -1.605 [-1.647, -1.556] | 51 | 4.558 | 1.596 |
| wide | 8.379 | 8.059 | -3.81% | -0.288 [-0.319, -0.264] | 49 | 3.988 | 2.212 |
| count_records | 1.199 | 1.054 | -12.11% | -0.150 [-0.169, -0.137] | 50 | 1.013 | 0.512 |
| counter | 1.961 | 1.566 | -20.14% | -0.401 [-0.417, -0.387] | 51 | 1.124 | 0.499 |
| counter_map | 2.493 | 2.082 | -16.50% | -0.411 [-0.427, -0.393] | 51 | 1.403 | 0.566 |
| sum_map | 3.022 | 2.616 | -13.41% | -0.426 [-0.439, -0.417] | 51 | 1.727 | 0.644 |
| key_4_16 | 4.595 | 3.719 | -19.05% | -0.879 [-0.904, -0.867] | 51 | 2.452 | 0.820 |
| key_4_1024 | 4.691 | 3.847 | -17.99% | -0.861 [-0.884, -0.854] | 51 | 2.710 | 0.894 |
| key_16_16 | 5.520 | 4.472 | -19.00% | -1.047 [-1.085, -1.034] | 51 | 2.703 | 0.896 |
| key_16_1024 | 5.701 | 4.649 | -18.46% | -1.065 [-1.073, -1.031] | 51 | 3.006 | 1.002 |
| key_64_16 | 9.033 | 7.932 | -12.19% | -1.156 [-1.218, -1.098] | 51 | 3.793 | 1.041 |
| key_64_1024 | 9.501 | 8.425 | -11.32% | -1.152 [-1.294, -1.068] | 51 | 4.225 | 1.195 |
| value_unsigned | 5.012 | 4.140 | -17.41% | -0.896 [-0.911, -0.869] | 50 | 2.601 | 0.884 |
| value_signed | 6.121 | 5.231 | -14.54% | -0.917 [-0.930, -0.887] | 51 | 2.669 | 0.914 |
| value_decimal | 7.466 | 6.538 | -12.44% | -0.918 [-0.962, -0.895] | 51 | 2.923 | 0.970 |
| length_4_use_1 | 6.114 | 5.158 | -15.63% | -0.972 [-1.007, -0.943] | 51 | 2.897 | 1.266 |
| length_4_use_2 | 6.089 | 5.145 | -15.49% | -0.968 [-1.007, -0.955] | 51 | 2.901 | 1.279 |
| length_16_use_1 | 7.342 | 6.174 | -15.91% | -1.178 [-1.202, -1.152] | 51 | 3.207 | 1.451 |
| length_16_use_2 | 6.523 | 5.533 | -15.18% | -0.972 [-1.006, -0.963] | 51 | 2.936 | 1.349 |
| length_64_use_1 | 12.112 | 10.796 | -10.86% | -1.317 [-1.418, -1.208] | 51 | 4.559 | 1.677 |
| length_64_use_2 | 8.548 | 7.482 | -12.47% | -1.116 [-1.181, -1.018] | 50 | 3.545 | 1.415 |
| mixed_totals | 3.125 | 2.321 | -25.71% | -0.813 [-0.828, -0.786] | 50 | 3.589 | 6.621 |
| branches_totals | 3.717 | 2.527 | -32.03% | -1.192 [-1.227, -1.172] | 51 | 3.177 | 1.237 |
| shared_totals | 3.907 | 2.577 | -34.03% | -1.328 [-1.349, -1.310] | 51 | 4.784 | 8.693 |
| nullable_totals | 69.859 | 69.499 | -0.52% | -0.941 [-1.170, -0.430] | 37 | 5.220 | 1.369 |
| group_totals | 32.679 | 31.500 | -3.61% | -1.246 [-1.343, -1.174] | 50 | 3.813 | 6.009 |
| branches | 3.612 | 2.428 | -32.79% | -1.211 [-1.236, -1.180] | 51 | 3.115 | 1.161 |
| shared | 3.774 | 2.490 | -34.02% | -1.312 [-1.341, -1.268] | 51 | 4.694 | 8.669 |
| tail | 9.183 | 8.721 | -5.03% | -0.470 [-0.499, -0.435] | 50 | 3.615 | 7.982 |
| prefix | 11.782 | 10.845 | -7.96% | -0.935 [-0.957, -0.897] | 51 | 3.847 | 1.634 |
| empty | 31.763 | 30.798 | -3.04% | -0.878 [-0.928, -0.830] | 48 | 10.677 | 3.797 |
| class | 30.955 | 30.855 | -0.32% | -0.165 [-0.203, -0.122] | 42 | 4.205 | 6.504 |
| allanchors | 3.095 | 2.282 | -26.27% | -0.824 [-0.873, -0.808] | 51 | 1.920 | 3.537 |
| case | 36.601 | 36.479 | -0.33% | -0.208 [-0.296, +0.002] | 32 | 5.086 | — |
| disagree | 11.057 | 3.004 | -72.83% | -8.049 [-8.226, -8.002] | 51 | 4.183 | 8.494 |
| any_suffix | 5.621 | 3.109 | -44.68% | -2.555 [-2.610, -2.517] | 51 | 3.001 | 2.173 |
| rare | 5.920 | 2.571 | -56.56% | -3.353 [-3.443, -3.321] | 51 | 4.007 | 7.801 |
| word | 3.365 | 2.999 | -10.89% | -0.386 [-0.405, -0.366] | 50 | 3.470 | — |
| dense | 5.823 | 1.058 | -81.83% | -4.789 [-4.829, -4.733] | 51 | 2.850 | 2.560 |
| dynamic | 23.905 | 20.248 | -15.30% | -3.635 [-3.830, -3.596] | 50 | 9.656 | 8.641 |

## Separate 16-case repeat

The [repeat samples](repeat/samples.json) use the same binaries,
inputs and program arguments for these 16 cases. Each run has its
own two warmups and 51 measured rounds. The tables keep the runs
separate.

| Workload | Before | After | Change | Paired ms [95% interval] | Wins | GNU awk | bawk |
|---|---:|---:|---:|---:|---:|---:|---:|
| records | 1.946 | 1.569 | -19.37% | -0.379 [-0.395, -0.363] | 51 | 1.469 | 0.435 |
| long | 1.353 | 1.260 | -6.90% | -0.089 [-0.105, -0.075] | 50 | 1.064 | 0.464 |
| grouped | 3.406 | 3.154 | -7.42% | -0.267 [-0.282, -0.249] | 50 | 1.902 | 0.780 |
| field | 3.575 | 3.325 | -6.99% | -0.266 [-0.279, -0.249] | 50 | 1.951 | 1.409 |
| unfiltered | 3.026 | 2.617 | -13.53% | -0.434 [-0.441, -0.420] | 51 | 1.673 | 0.587 |
| packed | 2.847 | 2.887 | +1.40% | +0.023 [-0.044, +0.086] | 24 | 14.384 | 3.121 |
| many_keys | 7.516 | 6.528 | -13.14% | -0.961 [-0.984, -0.944] | 50 | 3.072 | 1.257 |
| nested | 31.937 | 31.146 | -2.48% | -0.820 [-0.951, -0.537] | 46 | 6.651 | — |
| delimited | 12.227 | 10.680 | -12.65% | -1.588 [-1.621, -1.510] | 51 | 4.483 | 1.492 |
| wide | 8.336 | 8.050 | -3.43% | -0.285 [-0.296, -0.264] | 50 | 3.902 | 2.131 |
| value_decimal | 7.488 | 6.602 | -11.83% | -0.923 [-0.942, -0.900] | 51 | 2.835 | 0.885 |
| length_64_use_1 | 11.876 | 10.676 | -10.10% | -1.231 [-1.297, -1.191] | 49 | 4.395 | 1.546 |
| mixed_totals | 3.103 | 2.317 | -25.35% | -0.806 [-0.825, -0.790] | 51 | 3.459 | 6.541 |
| branches_totals | 3.699 | 2.490 | -32.69% | -1.219 [-1.233, -1.185] | 51 | 3.072 | 1.137 |
| shared_totals | 3.872 | 2.547 | -34.23% | -1.325 [-1.347, -1.306] | 51 | 4.675 | 8.598 |
| branches | 3.570 | 2.403 | -32.67% | -1.186 [-1.196, -1.169] | 51 | 3.009 | 1.128 |

## Protocol and exclusions

The [runner](run.py) reuses the [regex start study](../oawk-starts/run.py)
for input generation, builds and output checks. It uses the
[lookup study](../oawk-lookup/run.py) for scheduling, collection,
summary statistics and table generation. Both studies used seed 73547,
logical CPU 13 on an AMD Ryzen AI Max+ 395, Linux 7.2.10-1-cachyos,
and regular-file stdin on Btrfs. Native commands ran with `LC_ALL=C`
and `TZ=UTC`. Each round shuffled case order, the order of the two
adjacent oawk runs, and the positions of the references. Timing began
after opening stdin and covered process startup, execution, output
capture and exit.

Each timed invocation had to exit successfully, produce the exact
expected stdout and leave stderr empty. GNU awk 5.4.1 provided the
reference outputs in the earlier study. Both oawk versions also
ran every input under QEMU AArch64 11.1.4 outside the timer.
Before measurement the runner reproduced the following exclusions
for bawk 0.1.1, shown as dashes in the tables.

- In both runs, `nested` produced a syntax error and exited with status 2.
- In the full run, `case` printed `0` in place of `492490` and `word`
  printed `538809` in place of `804832`. Both exited with status zero.

The [tool suite](../../../bootstrap/tools/oawk/verify.sh) passed on
Linux x64 and emulated ARM64. It included 707 CLI comparisons with
GNU awk, 401 generated interpreter comparisons, 15,237 regex matches
and 26 malformed patterns on each target. The [interpreter tests](../../../bootstrap/tools/oawk/engine/test.py)
cover competing alternatives, changed patterns and updates followed
by control flow. [Streaming tests](../../../bootstrap/tools/oawk/regex/verify.py)
check partial separators. The [matcher notes](../../../bootstrap/tools/oawk/regex/README.md)
describe existing differences on ambiguous regexes.

## Source pins and executables

The [full manifest](manifest.json) and [repeat manifest](repeat/manifest.json)
pin the individual source and seed hashes. Both raw files identify
`39e64114e66b38bf1f9da4a2855fcb69fab2348f` as the baseline checkout,
which supplied the compiler and earlier fixtures. The revised tool
is at `1395758afe804fa2e4a4b380f705628103535f36`. Both versions used
the same x64 seed. The x64 executable grew by 1,892 bytes.

| Executable | Bytes | SHA-256 |
|---|---:|---|
| `before` | 183,364 | `0fed866ac68ea2a4dcb83582ec2b35b16813e65eb6d2880184ac4612b5e62d69` |
| `after` | 185,256 | `511b689556ccd5ee155ab3b1393854c771669b507bd038f34c8d625b6cf1a02b` |
| `before-arm64` | 210,652 | `34a8510b4611d83f3cea512133f5ea7f8d260f4f004f8485aaf1e13b14a87517` |
| `after-arm64` | 212,820 | `78220fa5b01c5d8723685d27b7754b8fa791dd1b6e685db569789b2ea9c1db7f` |
| `gawk` | 1,459,216 | `19deee5f93180e2ffd1ee02c13d29391a2513499661234545c279fd14b360dfe` |
| `bawk` | 1,596,336 | `35e31cca4edb795b48c98275f274681673013db97c426f2593e52c6bea98beeb` |

## Reproduction

From the repository root, this offline check needs only Python 3.10
or later and the source tree. It verifies both raw file hashes, fixtures,
outputs, exclusions, execution orders, paired summaries and tables,
including the link to the preceding study's binaries and inputs.

```sh
python3 -B -m bench.updates.oawk-literals.run --check
```

For an untimed replay, use Linux x64 with both commits available
locally and the matching GNU awk on `PATH`. Supply bawk and QEMU.
The runner verifies the archived files, rebuilds all four oawk
executables, checks their ELF layouts and verifies all six hashes.
It then checks stdout, stderr and exit status on both fixture lists.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
python3 -B -m bench.updates.oawk-literals.run --replay --bawk /path/to/bawk
```

To collect a fresh report, set `TMPDIR` to a directory on Btrfs and
choose an available logical CPU. Each command replays the selected
workloads first, then writes a separate JSON report to stdout.

```sh
python3 -B -m bench.updates.oawk-literals.run --measure full --core 13 --bawk /path/to/bawk > literals-full.json
python3 -B -m bench.updates.oawk-literals.run --measure repeat --core 13 --bawk /path/to/bawk > literals-repeat.json
```
