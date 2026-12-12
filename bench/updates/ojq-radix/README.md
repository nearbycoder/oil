# Compact scalar ordering in freestanding ojq

Median time fell **62.23% to 82.85%** on six files of scalar arrays.
The updated ojq finished ahead of the previous build and jq in all
306 comparisons with each on those files. It beat bjq in 169 of 306
comparisons, up from 51 for the previous build.

Across all eleven ordering files, the updated build won **436 of 561**
pairs against the previous build, 510 against jq and 220 against bjq.
The previous build won 510 against jq and 102 against bjq. The two
controls are separate from these totals.

* The updated ojq now leads bjq on wide integers and hex strings, and
  retains its lead on prices and scientific notation. It still trails
  bjq on IDs, scores, API paths, the large array, close decimals and
  both event sorts. For reversed events the paired gap is 12.518 ms.
  On close decimals it also trails jq by 2.989 ms.
* For the five other ordering files and the packed projection control,
  the paired intervals against the previous build include zero.
  Close decimals, both event sorts and projection had slightly higher
  medians. Structural equality had a lower median but still took over
  60 ms longer than each peer. Its evaluation path is unchanged, so
  this run gives little evidence for a general equality improvement.
* The x64 executable grew by **7,247 bytes**, from 347,718 to 354,965.
  ARM64 grew by **8,428 bytes**, from 398,324 to 406,752.

## Results

Times are median wall milliseconds per named file. Saved time uses the
two unrounded ojq medians. Each difference is the median of after minus
the comparison tool within the same round, with its two-sided
[95% sign-test interval](../../gaps.py). Negative differences favor
the updated ojq. Wins count rounds it finished first against that tool
out of 51. The last two rows in each table are controls.

| Input | Before | After | Saved | After − before [95% interval] | Wins |
|---|---:|---:|---:|---:|---:|
| Eight-digit IDs | 6.894 | 1.370 | +80.13% | -5.549 [-5.593, -5.512] | 51 |
| Scores 0–49, `unique` | 5.628 | 0.965 | +82.85% | -4.688 [-4.776, -4.647] | 51 |
| Signed integers up to 21 digits | 9.020 | 2.515 | +72.12% | -6.530 [-6.562, -6.515] | 51 |
| Prices in hundredths | 7.956 | 1.725 | +78.32% | -6.244 [-6.319, -6.227] | 51 |
| API paths | 8.054 | 3.042 | +62.23% | -5.052 [-5.066, -4.990] | 51 |
| 32-digit hex strings | 6.973 | 2.203 | +68.41% | -4.795 [-4.809, -4.771] | 51 |
| One array of 20,000 IDs | 8.070 | 7.989 | +1.00% | +0.013 [-0.231, +0.068] | 25 |
| Scientific notation | 11.015 | 11.014 | +0.005% | -0.044 [-0.068, +0.019] | 30 |
| Close decimals, `unique` | 10.643 | 10.651 | -0.08% | +0.023 [-0.015, +0.048] | 23 |
| Events, `sort_by(.time)` | 18.987 | 19.000 | -0.07% | +0.023 [-0.011, +0.072] | 20 |
| Reversed events with ties | 18.507 | 18.513 | -0.03% | -0.033 [-0.059, +0.004] | 32 |
| Packed projection | 3.080 | 3.102 | -0.72% | +0.075 [-0.067, +0.103] | 22 |
| Structural equality | 73.892 | 72.724 | +1.58% | -1.069 [-1.381, -0.775] | 42 |

| Input | jq | After − jq [95% interval] | Wins | bjq | After − bjq [95% interval] | Wins |
|---|---:|---:|---:|---:|---:|---:|
| Eight-digit IDs | 9.562 | -8.199 [-8.245, -8.129] | 51 | 0.820 | +0.549 [+0.501, +0.581] | 0 |
| Scores 0–49, `unique` | 7.084 | -6.207 [-6.389, -6.111] | 51 | 0.671 | +0.304 [+0.166, +0.322] | 16 |
| Signed integers up to 21 digits | 13.075 | -10.561 [-10.645, -10.525] | 51 | 6.407 | -3.894 [-3.918, -3.877] | 51 |
| Prices in hundredths | 9.795 | -8.072 [-8.144, -8.051] | 51 | 11.431 | -9.738 [-9.770, -9.680] | 51 |
| API paths | 13.034 | -10.007 [-10.066, -9.948] | 51 | 2.635 | +0.415 [+0.390, +0.425] | 0 |
| 32-digit hex strings | 13.650 | -11.461 [-11.499, -11.413] | 51 | 2.516 | -0.307 [-0.332, -0.288] | 51 |
| One array of 20,000 IDs | 13.504 | -5.472 [-5.668, -5.385] | 51 | 0.975 | +6.998 [+6.979, +7.249] | 0 |
| Scientific notation | 13.472 | -2.507 [-2.541, -2.420] | 51 | 14.379 | -3.374 [-3.424, -3.337] | 51 |
| Close decimals, `unique` | 7.697 | +2.989 [+2.951, +2.999] | 0 | 10.131 | +0.543 [+0.499, +0.573] | 0 |
| Events, `sort_by(.time)` | 26.562 | -7.521 [-7.611, -7.459] | 51 | 7.521 | +11.491 [+11.439, +11.585] | 0 |
| Reversed events with ties | 27.351 | -8.867 [-8.937, -8.791] | 51 | 6.010 | +12.518 [+12.475, +12.550] | 0 |
| Packed projection | 63.739 | -60.650 [-60.773, -60.510] | 51 | 5.476 | -2.372 [-2.415, -2.338] | 51 |
| Structural equality | 12.559 | +60.277 [+59.831, +60.697] | 0 | 7.824 | +64.930 [+64.681, +65.448] | 0 |

## Scope

The [compact ordering path](../../../bootstrap/tools/ojq/main.oil)
handles top-level `-c sort` and `-c unique` on eligible scalar arrays
within one 64 KiB input page. It keeps the input spelling in place.
A 64-bit slot holds a 40-bit key, 16-bit offset and 8-bit length.
Stable radix passes process changing key bytes, least significant
first. Fewer than 16 elements use stable insertion sort.

Plain numbers with up to nine whole digits and two fractional digits
use exact fixed-point keys. Longer integers use digit count and eight
leading digits. Tied long prefixes require a full parse. Printable,
unescaped ASCII strings use five bytes beyond a shared prefix, with
bounded full comparisons for ties.

A token including its quotes or sign must fit in 255 bytes. Split
pages, mixed arrays, unsupported spellings, excessive collisions and
malformed input return to the ordinary parser before consuming the
document or emitting its output. After two consecutive misses ojq
skips further attempts on that page. Joined, NUL-delimited and
unbuffered output use the ordinary path.

## Inputs and protocol

All thirteen files, commands and output digests match the
[previous ordering study](../ojq-order2/). Each ordering file contains
100 arrays of 200 elements except the single array of 20,000 IDs.
The stability case reverses sequential IDs before sorting by five
possible timestamps. Close decimals include equivalent spellings,
signed zero, long common prefixes and neighboring integers beyond
the exact binary64 range. The controls project `.ok` from 150,000
objects and compare 20,000 pairs for equality.

The [original samples](samples.json) include two warmup rounds and
51 measured rounds on logical CPU 15 of a shared AMD Ryzen AI Max+ 395
Linux x64 host. All four native executables received the same named
Btrfs file as the final argument. Wall time includes process startup,
reading the file, capturing output and exit. Python 3.14.8 used seed
97031 to shuffle workloads, order within each adjacent ojq pair and
the position of that pair relative to jq and bjq. The earlier study
used tmpfs and a different CPU. All comparisons here use this run.
Warm caches and concurrent work can affect the timings. Intervals
assume independent rounds with a shared median and have no adjustment
for multiple comparisons.

Before timing, both builds on native Linux x64 and QEMU ARM64 11.1.4
and the pinned bjq 0.1.1 matched jq 1.8.2 on every file. Every invocation
required exit zero, empty stderr and byte-identical stdout. No emulated
run entered the timings. The [full verification log](verify.log)
covers both targets, including stable ties, split pages, diagnostics,
7,506 builtin cases, 2,822 regex cases and 158 repository fixtures
per target.

## Reproduction

The [manifest](manifest.json) identifies the original samples, test
log and source commits. The [runner](run.py) uses the Linux seeds,
bootstrap checksum list, baseline, dependencies and earlier fixtures
from `fd10fa41b20c790112c8f0766184332342f66598`. The updated
`bootstrap/tools/ojq/main.oil` and its [differential tests](../../../bootstrap/tools/ojq/tests/check.py)
come from `9ae15cc99043e751a3c444464ee898df1fb8514c`. Only
`main.oil` changes in the build. The second commit also carries
newer seeds. Both measured builds used the first commit's x64
compiler. The baseline executable hashes on both architectures
match the previous study's updated images.

From the repository root, check the evidence offline with Python alone.
This regenerates the fixtures and execution order, recomputes the
medians and paired statistics, and checks both tables.

```sh
python3 -B -m bench.updates.ojq-radix.run --check
```

An untimed replay on Linux x64 requires both commits available locally
and the recorded jq, bjq and QEMU executables. Put jq on PATH and
set `LD_LIBRARY_PATH` if QEMU needs a separate library directory.
The runner checks source and executable hashes, rebuilds the four
freestanding binaries in a temporary directory and compares every
output against jq and the recorded digest.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
python3 -B -m bench.updates.ojq-radix.run --replay --blood-dir /path/to/blood12
```

For a separate timed run, choose a Btrfs directory with `TMPDIR` and
replace `--replay` with `--measure --core 15` or specify an available
CPU. This performs the replay first and writes fresh JSON to stdout.
