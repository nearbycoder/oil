# Freestanding ogrep occurrence counts and fixed match output

Sparse `-Fo 'fn '` took **1.335 ms** against 3.339 ms from `3f0246f0`
and 2.172 ms from ripgrep 16.0.0. At medium density the same literal
with `-F --count-matches` took **1.334 ms** against 3.773 ms and
3.137 ms respectively. The updated build finished first in all 306
rounds across the six combinations of density and mode. These
observations cover one Linux x64 host and the workloads below.

The [scanner](../../../bootstrap/tools/ogrep/main.oil) counts non-overlapping matches in complete
rows. It uses a byte or pair search for sparse candidates up to eight
bytes long. Longer literals, false pairs and dense hits use bit masks.
For plain `-Fo` the selected bytes and separator are identical for each
match, so copying one terminated match repeatedly into a buffer lets a
single write serve a whole batch. The scanner defers unfinished rows,
keeps the four-million-byte row limit, preserves decoded and directory
read boundaries and can read up to 256 KiB of raw input at a time.
Overlapping patterns, finite limits, context, formatting and position
fields still use the ordinary match renderer. The x64 binary grew
by 2,368 bytes to 271,295 bytes.

## Measurements

The runner repeats the prior study's 19 cases with identical input and
expected output hashes and adds `-Fo` at strides 17 and 2. The generated
inputs have 300,000 lines and occupy 19.1 to 19.7 MB. Stride 17 means
lines 1, 18, 35 and so on each contain two copies of `fn ` including a
trailing space. All other lines declare an `offset_` variable. The UTF-8
control uses 150,000 lines containing occasional `café` and `needle`.
Every invocation must match the Python oracle's stdout, status and
empty stderr. Misses return 1 with empty stdout. Hits return 0.

The tables give wall-clock medians in milliseconds. Each difference
is the median paired change in the same round, followed by a two-sided
95% sign-test interval. Negative differences favor the updated build.
Among the 15 controls four miss cases had negative intervals against
the prior build. The other 11 included zero. This leaves some small
effects unresolved, including the ordinary dense `-Fc` control.

| Occurrence workloads | Stride | Prior | Updated | rg | Updated − prior [95% interval] | Updated − rg [95% interval] |
|---|---:|---:|---:|---:|---:|---:|
| `-Fo 'fn '` | 1009 | 3.339 | 1.335 | 2.172 | -2.063 [-2.432, -1.920] | -0.833 [-0.875, -0.793] |
| `-Fo 'fn '` | 17 | 28.361 | 1.679 | 4.668 | -26.769 [-26.988, -26.491] | -3.025 [-3.113, -2.904] |
| `-Fo 'fn '` | 2 | 166.963 | 3.146 | 20.785 | -163.840 [-164.308, -162.174] | -17.745 [-20.118, -17.296] |
| `-F --count-matches 'fn '` | 1009 | 1.954 | 1.083 | 2.112 | -0.888 [-0.922, -0.849] | -1.000 [-1.032, -0.971] |
| `-F --count-matches 'fn '` | 17 | 3.773 | 1.334 | 3.137 | -2.374 [-2.500, -2.347] | -1.788 [-1.841, -1.755] |
| `-F --count-matches 'fn '` | 2 | 4.687 | 2.821 | 9.774 | -1.875 [-1.923, -1.809] | -6.933 [-6.984, -6.905] |

| Controls | Stride | Prior | Updated | rg | Updated − prior [95% interval] | Updated − rg [95% interval] |
|---|---:|---:|---:|---:|---:|---:|
| `-Fc 'fn '` | 1009 | 0.870 | 0.858 | 2.071 | +0.006 [-0.038, +0.044] | -1.182 [-1.236, -1.123] |
| `-Fvc 'fn '` | 1009 | 3.006 | 3.001 | 3.707 | -0.020 [-0.048, +0.010] | -0.638 [-0.727, -0.602] |
| `-Fc xy` | 1009 | 0.783 | 0.791 | 1.985 | -0.008 [-0.049, +0.029] | -1.178 [-1.210, -1.137] |
| `-Fc offset_Z` | 1009 | 1.401 | 1.395 | 2.248 | +0.022 [-0.007, +0.041] | -0.809 [-0.865, -0.746] |
| `-Fn offset_Z` | 1009 | 1.063 | 1.070 | 2.537 | -0.010 [-0.052, +0.046] | -1.441 [-1.541, -1.408] |
| `-F --count-matches offset_Z` | 1009 | 1.135 | 1.022 | 2.290 | -0.095 [-0.141, -0.049] | -1.223 [-1.265, -1.201] |
| `-F --count-matches xy` | 1009 | 1.046 | 0.986 | 1.918 | -0.033 [-0.100, -0.003] | -0.946 [-1.015, -0.886] |
| `-Foc Z` | 1009 | 0.958 | 0.893 | 1.893 | -0.089 [-0.134, -0.017] | -0.969 [-1.024, -0.926] |
| `-Fn 'fn '` | 1009 | 1.284 | 1.303 | 2.350 | -0.015 [-0.055, +0.057] | -1.088 [-1.140, -1.040] |
| `-F --count-matches Xet` | 1009 | 1.125 | 1.049 | 1.995 | -0.066 [-0.101, -0.011] | -0.913 [-0.939, -0.877] |
| `-Fc 'fn '` | 17 | 1.006 | 0.962 | 2.453 | -0.061 [-0.143, +0.035] | -1.523 [-1.544, -1.478] |
| `-Fvc 'fn '` | 17 | 3.338 | 3.296 | 4.252 | -0.028 [-0.126, +0.075] | -0.952 [-0.995, -0.890] |
| `-Fc 'fn '` | 2 | 1.489 | 1.539 | 4.436 | +0.081 [-0.069, +0.116] | -2.905 [-2.961, -2.858] |
| `-Fvc 'fn '` | 2 | 3.467 | 3.469 | 5.391 | -0.007 [-0.081, +0.062] | -1.930 [-2.017, -1.868] |
| `-Eutf-8 -Fc needle` | utf8 | 0.835 | 0.838 | 1.708 | -0.011 [-0.063, +0.087] | -0.861 [-0.908, -0.815] |

## Evidence and build pins

The [original samples](samples.json) are unchanged. Their
`build.revision` records the baseline export. The measurement replaced
only `bootstrap/tools/ogrep/main.oil` in that export. The [manifest](manifest.json)
maps every source hash in the two ordered lists to reachable Git commits.
Both Linux seeds come from the older revision. The updated commit's seeds
differ from the measured compilers.

| Inputs | Commit |
|---|---|
| Prior tool, Linux seeds and compiler checksum list | `3f0246f0223bcce8ee809bfb0126473e4d7097ea` |
| Updated tool and differential tests | `b473d44479463ec13d745a41757ee94675079e04` |

The [runner](run.py) checks the fixture generator and saved results
from the [earlier study](../ogrep-followup/). Its updated x64 tool and
ripgrep both have the same hashes as the baseline and reference here.
The previous timings came from a different CPU and filesystem.
All three participants were measured together for this study.

The native measurements used logical CPU 14 of a shared AMD Ryzen AI
Max+ 395 Linux x64 host with Python 3.14.8. Each command reads a
regular file on Btrfs through stdin with `LC_ALL=C` and `TZ=UTC`.
Ripgrep uses `--no-config -j1`. Elapsed time includes process launch,
output capture and exit. Seed 73547 shuffles workloads, the order of the
adjacent Oil builds and whether ripgrep runs first or last. Each case
has two discarded warmups and 51 measured rounds. Warm caches and other
host activity can affect results. The intervals assume independent
rounds with a common median and have no multiple-comparison adjustment.

## Correctness and limits

Both frozen seeds produced byte-identical updated images per Linux target.
Native x64 and untimed QEMU ARM64 each passed 925 literal and 1,011 CLI
comparisons against ripgrep, 16 limit checks and 17 live-pipe checks.

All 141 additional mixed and binary cases produced identical stdout,
stderr and status in both Oil versions and on both updated targets.
Ripgrep matched 138. The three exceptions use `-Fo 'fn '` on explicit
files containing a late NUL. At byte offset 4,102 both Oil versions
printed a match before the binary notice, while ripgrep printed just the
notice. At 65,544 and 262,152 Oil printed a notice and ripgrep printed
two matches. The manifest records the exact stdout for each program.
The replay checks those bytes, empty stderr and status 0 for all three
exceptions and rejects any additional disagreement.

## Reproduction

From the repository root, check the sample digest, fixture bytes, oracle,
trial order, statistics and both tables offline with Python 3.11 or later.

```sh
python3 -B -m bench.updates.ogrep-occurrences.run --check
```

Untimed replay requires Linux x64, both Git commits available locally,
the measured ripgrep executable on PATH or supplied via `--rg`, and
`qemu-aarch64` on PATH or supplied via `QEMU_AARCH64`. The runner checks
all source, seed and binary hashes, replays each workload once and
checks the 141 extra cases. Add `--suite` for the pinned differential
suite on both targets.

```sh
python3 -B -m bench.updates.ogrep-occurrences.run --replay --suite
```

To collect separate timings after replay, choose an available CPU and
set `TMPDIR` to a directory on the desired filesystem. Only the native
x64 participants enter timed rounds.

```sh
python3 -B -m bench.updates.ogrep-occurrences.run --measure --core 14 > /tmp/ogrep-occurrences.json
```
