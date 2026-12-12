# Page-local string and number scanning in freestanding ojq

The updated ojq won **917 of 1,085** pairs against the previous build.
Across the nine direct comparisons, median time fell **7.00% to 16.14%**.
The updated build won 274 of those 279 pairs against its predecessor
and lost all 279 against each of jq and bjq.

The clearest change against a peer came on `precision`, which removes
duplicate decimal values. The updated ojq beat bjq in all 31 rounds,
up from zero, while still trailing jq in all 31. Overall, wins against
bjq rose from 160 to 194. Both builds won 372 pairs against jq.
Among the eight additional scanner cases, only `longpairs` beat jq.
All eight trailed bjq.

Paired intervals favored the updated build in 26 cases and included
zero in the other nine. The only higher medians were on escaped and
Unicode strings (+2.00%) and booleans or nulls (+1.46%). Two earlier
[CSV trials](#earlier-csv-trials) showed a slowdown that this run
did not resolve. The x64 image grew by 740 bytes to 357,541 bytes.
The ARM64 image grew by 908 bytes to 409,840 bytes.

## Results

The first table counts wins by the first tool in each column heading.
A pair compares two runs on the same input in the same round. A win
means a strictly shorter wall time. Each filter gets equal weight in
the totals, including filters that share data.

Times are median wall milliseconds per process. Saved time uses
`100 × (1 − after / before)` on the two unrounded medians. The gaps
are medians of the 31 within-round differences, with two-sided
[95% sign-test intervals](../../gaps.py). Negative gaps favor the
updated ojq. Each row in the two detailed tables has 31 pairs per
comparison.

| Cases | Pairs | After vs before | Before vs jq | After vs jq | Before vs bjq | After vs bjq |
|---|---:|---:|---:|---:|---:|---:|
| Scanner inputs | 248 | 184 | 31 | 31 | 0 | 0 |
| Direct comparisons | 279 | 274 | 0 | 0 | 0 | 0 |
| Earlier controls | 217 | 194 | 31 | 31 | 31 | 31 |
| Ordering | 341 | 265 | 310 | 310 | 129 | 163 |
| All | 1085 | 917 | 372 | 372 | 160 | 194 |

| Case | Before | After | Saved | After − before [95% interval] | Wins |
|---|---:|---:|---:|---:|---:|
| `decimalpairs` | 19.593 | 16.909 | +13.70% | -2.618 [-3.134, -2.356] | 31 |
| `textpairs` | 12.992 | 12.462 | +4.07% | -0.374 [-0.644, -0.247] | 27 |
| `escpairs` | 16.928 | 17.266 | -2.00% | +0.378 [-0.083, +0.621] | 10 |
| `boolpairs` | 12.589 | 12.773 | -1.46% | +0.102 [-0.079, +0.235] | 13 |
| `longpairs` | 3.441 | 3.189 | +7.33% | -0.084 [-0.335, +0.001] | 21 |
| `numbers` | 5.564 | 5.206 | +6.43% | -0.364 [-0.403, -0.334] | 31 |
| `csv` | 39.942 | 39.567 | +0.94% | -0.283 [-0.539, +0.052] | 21 |
| `whitespace` | 17.095 | 15.220 | +10.97% | -1.840 [-2.220, -1.433] | 30 |
| `equality` | 37.288 | 34.372 | +7.82% | -2.776 [-3.642, -2.348] | 31 |
| `fields` | 31.272 | 26.823 | +14.23% | -4.523 [-5.030, -4.137] | 31 |
| `threshold` | 29.351 | 24.614 | +16.14% | -4.502 [-4.802, -4.338] | 31 |
| `diff` | 18.425 | 16.855 | +8.52% | -1.533 [-1.603, -1.509] | 31 |
| `match` | 20.560 | 18.783 | +8.64% | -1.722 [-1.851, -1.614] | 31 |
| `nested` | 32.147 | 29.575 | +8.00% | -2.465 [-2.935, -2.066] | 29 |
| `joined` | 19.568 | 17.710 | +9.49% | -1.730 [-2.039, -1.150] | 29 |
| `iterator` | 24.843 | 23.103 | +7.00% | -1.731 [-1.809, -1.665] | 30 |
| `self` | 26.192 | 22.768 | +13.07% | -3.079 [-4.350, -2.285] | 31 |
| `control` | 54.604 | 51.238 | +6.16% | -2.900 [-4.197, -1.862] | 29 |
| `multikey` | 75.134 | 69.967 | +6.88% | -5.234 [-6.903, -3.194] | 29 |
| `identity` | 34.375 | 32.528 | +5.37% | -2.076 [-2.410, -1.827] | 30 |
| `literal` | 34.270 | 31.700 | +7.50% | -2.455 [-2.760, -2.053] | 30 |
| `length` | 33.570 | 31.079 | +7.42% | -2.808 [-3.598, -2.297] | 30 |
| `first` | 26.880 | 24.670 | +8.22% | -2.327 [-2.443, -1.894] | 31 |
| `projection` | 3.214 | 3.184 | +0.93% | +0.007 [-0.141, +0.046] | 15 |
| `ids` | 1.422 | 1.394 | +1.92% | -0.007 [-0.065, +0.027] | 16 |
| `scores` | 0.997 | 0.982 | +1.54% | -0.059 [-0.077, +0.032] | 20 |
| `wide` | 2.599 | 2.595 | +0.15% | -0.002 [-0.031, +0.050] | 16 |
| `prices` | 1.730 | 1.723 | +0.39% | +0.018 [-0.042, +0.037] | 13 |
| `paths` | 3.039 | 2.989 | +1.62% | -0.064 [-0.107, -0.014] | 26 |
| `hashes` | 2.225 | 2.163 | +2.80% | -0.014 [-0.057, -0.001] | 22 |
| `large` | 8.125 | 7.690 | +5.35% | -0.416 [-0.575, -0.285] | 28 |
| `exponents` | 11.033 | 9.460 | +14.26% | -1.520 [-1.575, -1.502] | 31 |
| `precision` | 10.634 | 9.835 | +7.51% | -0.798 [-0.828, -0.784] | 31 |
| `entries` | 19.068 | 17.562 | +7.90% | -1.518 [-1.566, -1.419] | 31 |
| `stable` | 18.437 | 17.295 | +6.20% | -1.130 [-1.169, -1.081] | 31 |

| Case | jq | After − jq [95% interval] | Wins | bjq | After − bjq [95% interval] | Wins |
|---|---:|---:|---:|---:|---:|---:|
| `decimalpairs` | 7.250 | +9.592 [+9.347, +9.695] | 0 | 4.999 | +11.879 [+11.570, +12.038] | 0 |
| `textpairs` | 6.797 | +5.745 [+5.471, +5.924] | 0 | 3.337 | +9.166 [+8.850, +9.387] | 0 |
| `escpairs` | 6.591 | +10.661 [+10.233, +10.791] | 0 | 4.976 | +12.223 [+11.829, +12.366] | 0 |
| `boolpairs` | 5.991 | +6.709 [+6.495, +6.964] | 0 | 3.261 | +9.438 [+9.289, +9.662] | 0 |
| `longpairs` | 3.726 | -0.538 [-0.957, -0.361] | 31 | 0.902 | +2.321 [+1.867, +2.458] | 0 |
| `numbers` | 3.593 | +1.624 [+1.567, +1.666] | 0 | 1.375 | +3.840 [+3.822, +3.872] | 0 |
| `csv` | 10.813 | +28.765 [+28.571, +29.297] | 0 | 4.212 | +35.347 [+35.099, +35.880] | 0 |
| `whitespace` | 7.345 | +7.738 [+7.474, +7.975] | 0 | 4.475 | +10.636 [+10.378, +10.833] | 0 |
| `equality` | 12.590 | +21.817 [+21.539, +22.005] | 0 | 7.903 | +26.540 [+26.216, +26.785] | 0 |
| `fields` | 11.464 | +15.392 [+14.935, +15.520] | 0 | 4.182 | +22.656 [+22.212, +22.917] | 0 |
| `threshold` | 10.562 | +13.977 [+13.731, +14.443] | 0 | 4.233 | +20.371 [+20.152, +20.805] | 0 |
| `diff` | 11.281 | +5.629 [+5.534, +5.709] | 0 | 2.902 | +13.967 [+13.895, +14.071] | 0 |
| `match` | 11.976 | +6.864 [+6.760, +7.046] | 0 | 2.510 | +16.294 [+16.257, +16.393] | 0 |
| `nested` | 11.966 | +17.631 [+17.317, +17.916] | 0 | 5.402 | +24.114 [+23.826, +24.523] | 0 |
| `joined` | 8.207 | +9.530 [+9.256, +9.908] | 0 | 4.431 | +13.218 [+13.081, +13.725] | 0 |
| `iterator` | 11.737 | +11.515 [+11.345, +11.727] | 0 | 2.765 | +20.375 [+20.261, +20.727] | 0 |
| `self` | 9.675 | +13.084 [+12.863, +13.273] | 0 | 4.910 | +17.887 [+17.625, +18.064] | 0 |
| `control` | 13.682 | +37.486 [+37.236, +37.865] | 0 | 4.213 | +47.005 [+46.650, +47.257] | 0 |
| `multikey` | 14.269 | +55.573 [+54.509, +57.061] | 0 | 5.752 | +64.220 [+62.948, +65.594] | 0 |
| `identity` | 13.127 | +19.197 [+18.786, +19.674] | 0 | 1.627 | +30.748 [+30.272, +31.554] | 0 |
| `literal` | 9.268 | +22.386 [+22.190, +23.000] | 0 | 4.258 | +27.414 [+27.254, +27.914] | 0 |
| `length` | 9.788 | +21.032 [+20.268, +21.675] | 0 | 1.153 | +29.895 [+28.981, +30.567] | 0 |
| `first` | 11.589 | +12.963 [+12.634, +13.348] | 0 | 5.018 | +19.599 [+19.328, +19.980] | 0 |
| `projection` | 63.581 | -60.421 [-61.002, -60.204] | 31 | 5.596 | -2.445 [-2.508, -2.361] | 31 |
| `ids` | 9.659 | -8.247 [-8.377, -8.148] | 31 | 0.860 | +0.522 [+0.471, +0.564] | 0 |
| `scores` | 7.137 | -6.316 [-6.414, -6.145] | 31 | 0.729 | +0.240 [+0.164, +0.269] | 8 |
| `wide` | 13.190 | -10.574 [-10.680, -10.474] | 31 | 6.482 | -3.919 [-3.990, -3.851] | 31 |
| `prices` | 9.840 | -8.111 [-8.155, -8.062] | 31 | 11.500 | -9.759 [-9.831, -9.654] | 31 |
| `paths` | 13.076 | -10.110 [-10.249, -10.038] | 31 | 2.704 | +0.285 [+0.260, +0.321] | 0 |
| `hashes` | 13.732 | -11.545 [-11.611, -11.468] | 31 | 2.583 | -0.410 [-0.439, -0.380] | 31 |
| `large` | 13.540 | -5.883 [-5.993, -5.756] | 31 | 1.037 | +6.639 [+6.574, +6.789] | 0 |
| `exponents` | 13.549 | -4.079 [-4.140, -3.978] | 31 | 14.485 | -4.989 [-5.060, -4.954] | 31 |
| `precision` | 7.709 | +2.158 [+2.123, +2.216] | 0 | 10.136 | -0.262 [-0.315, -0.214] | 31 |
| `entries` | 26.626 | -9.018 [-9.165, -8.970] | 31 | 7.642 | +9.890 [+9.873, +9.982] | 0 |
| `stable` | 27.340 | -10.059 [-10.153, -9.973] | 31 | 6.068 | +11.288 [+11.205, +11.434] | 0 |

## Earlier CSV trials

Two earlier runs on CPU 11 found a CSV regression. Both used the same
four ojq images, arguments, input and expected output as the main run.
The [archived CSV samples](csv-pilots.json) include the original
workload order for each trial. After checking both Linux targets
against jq, the pilots timed only the two native ojq builds. They used
three warmups, 21 measured rounds, seed 1275, `LC_ALL=C` and
`NO_COLOR=1`. Each round shuffled the cases, then shuffled the two
builds for each case.

| CPU 11 pilot | Before | After | Increase | After − before [95% interval] | Wins |
|---|---:|---:|---:|---:|---:|
| Among 35 cases | 40.585 | 41.538 | +2.35% | +0.953 [+0.560, +1.675] | 3 |
| CSV alone | 40.705 | 41.465 | +1.87% | +0.565 [+0.211, +1.343] | 4 |

On CPU 15, the paired CSV difference was −0.283 ms with a 95% interval
of −0.539 to +0.052 ms. The different CPU, run order and participants
make a single pooled estimate hard to interpret. The pilots are
separate from the 1,085 pairs above.

## Inputs and scope

The [scanner](../../../bootstrap/tools/ojq/scan.oil) can copy a
complete unescaped ASCII string or a validated decimal number from a
single input page into the existing text representation. Incomplete
tokens, escapes, non-ASCII bytes and insufficient workspace can send
it back to the incremental decoder. Projection and ordinary parsing
now share a decimal scanner. These measurements cover the resulting
command, including parsing, evaluation and output.

The [runner](run.py) keeps all 27 cases, arguments, input bytes and
expected output hashes from the [comparison study](../ojq-compare/).
That includes nine direct comparisons, seven controls and eleven
ordering cases. Eight additional cases use seed 30242 and compact
output (`-c`).

| Case | Input | Filter |
|---|---|---|
| `decimalpairs` | 12,000 pairs with signed exponents | `.[0] >= .[1]` |
| `textpairs` | 12,000 pairs of ASCII service names | `.[0] < .[1]` |
| `escpairs` | 12,000 pairs drawn from Unicode and escaped strings | `.[0] != .[1]` |
| `boolpairs` | 12,000 pairs of booleans or nulls | `.[0] == .[1]` |
| `longpairs` | 500 pairs with 1,024 identical leading bytes | `.[0] >= .[1]` |
| `numbers` | 100 arrays of 128 integers | `map(. > 40) \| length` |
| `csv` | 5,000 nested job records | `[.job.id,.job.user,.latency,.state] \| @csv` |
| `whitespace` | 12,000 pairs of 123.00 and 123 with tabs and CRLF | `.[0] == .[1]` |

## Protocol

The [samples](samples.json) cover two warmup rounds and 31 measured
rounds on logical CPU 15 of a shared AMD Ryzen AI Max+ 395 Linux x64
host. Python 3.14.8 shuffled cases, order within the adjacent ojq pair
and the position of this pair relative to jq and bjq using seed 97031.
Wall time includes process startup, reading the same named Btrfs file,
capturing stdout and stderr and process exit. Output checks follow the
timer. This study uses fresh measurements of every tool.

Before timing, both builds on Linux x64 and QEMU AArch64 11.1.4 and
the pinned x64 bjq 0.1.1 matched jq 1.8.2 on all 35 cases. There were
no exclusions. Each invocation required exit zero, empty stderr and
byte-identical stdout. Only native x64 runs entered the timings.

The synthetic inputs were read before timing. Concurrent
activity and launch costs can affect these results, particularly for
short runs. Intervals assume independent rounds with a shared median.
They have no adjustment for multiple comparisons.

## Reproduction

The [manifest](manifest.json) identifies the two source commits and
pins the compiler, source changes, earlier studies and raw samples.
The x64 seed from `39e64114e66b38bf1f9da4a2855fcb69fab2348f` built
both revisions for both Linux targets. The baseline images match the
updated images of the preceding comparison study byte for byte.
Only `scan.oil`, `main.oil` and `output.oil` under `bootstrap/tools/ojq`
change in the build. They come from
`2d4cf14375d20bbe1c74168f719b5e3f995eaa16`, which also carries
different compiler seeds.

From the repository root, check the saved evidence offline with Python.
This reproduces the inputs and execution schedule, checks digests and
recomputes medians, paired statistics, the three main tables and the
CSV pilot table.

```sh
python3 -B -m bench.updates.ojq-scan.run --check
```

An untimed Linux x64 replay requires both source commits locally,
the recorded jq on PATH, the pinned bjq and the recorded QEMU. Set
`LD_LIBRARY_PATH` if QEMU needs it. The runner verifies source and
executable hashes, builds four images in a temporary directory and
checks every output against jq and the recorded digest.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
python3 -B -m bench.updates.ojq-scan.run --replay --blood-dir /path/to/blood12
```

To repeat the timed run, select a Btrfs directory with `TMPDIR` and
replace `--replay` with `--measure --core 15`, changing the logical CPU
if necessary. The runner repeats preflight and emits fresh JSON on
stdout.
