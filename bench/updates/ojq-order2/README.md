# Freestanding ojq ordering, second pass

On the [original eight ordering workloads](../ojq-followup/), native jq
1.8.2 finished before the freshly built baseline in **248 of 248 pairs**.
Updated ojq finished before jq in **248 of 248 pairs**. Its median wall
time fell by 52.3% to 71.6% relative to the baseline, depending on the file.

Three additional workloads check stability, a larger array and decimal
precision. Across all eleven ordering files, updated ojq won **341/341**
against the baseline, **310/341** against jq and **62/341** against pinned
Blood bjq 0.1.1. Updated ojq beat bjq on prices and scientific notation.
All thirteen files including controls produced
identical output from all participants. No bjq cases were excluded.

## Results

Times are median milliseconds per file on Linux x64. The paired columns
give the median difference between updated ojq and each comparison tool
within a round, followed by its 95% sign-test interval in ms. Negative
differences favor updated ojq. The first eight rows reuse the original
inputs and filters. The final two rows are controls and are excluded
from the ordering totals.

| File | Baseline | Updated | jq | bjq | Updated − baseline | Updated − jq |
|---|---:|---:|---:|---:|---:|---:|
| Eight-digit IDs | 16.215 | 6.944 | 9.494 | 0.807 | −9.257 [−9.581, −9.193] | −2.526 [−2.664, −2.452] |
| Signed integers up to 21 digits | 23.992 | 9.160 | 13.114 | 6.422 | −14.848 [−15.075, −14.697] | −3.862 [−3.974, −3.829] |
| Prices in hundredths | 16.986 | 8.055 | 9.767 | 11.492 | −8.938 [−9.036, −8.826] | −1.695 [−1.767, −1.644] |
| Scientific notation | 38.985 | 11.064 | 13.557 | 14.479 | −27.990 [−28.472, −27.816] | −2.337 [−2.473, −2.282] |
| Scores 0–49, `unique` | 12.749 | 5.611 | 7.091 | 0.672 | −7.156 [−7.245, −7.122] | −1.443 [−1.493, −1.387] |
| API paths | 16.906 | 8.062 | 13.129 | 2.692 | −8.861 [−9.093, −8.723] | −5.058 [−5.237, −4.914] |
| Hex strings | 15.004 | 7.054 | 13.649 | 2.568 | −7.951 [−8.228, −7.842] | −6.637 [−6.800, −6.546] |
| Events, `sort_by(.time)` | 51.278 | 19.223 | 26.751 | 7.612 | −31.999 [−33.494, −31.750] | −7.550 [−7.834, −7.455] |
| Reversed events with ties | 50.979 | 18.779 | 27.944 | 6.049 | −32.212 [−32.566, −32.006] | −9.283 [−9.710, −9.051] |
| One array of 20,000 IDs | 27.480 | 8.061 | 13.513 | 0.974 | −19.468 [−19.763, −19.278] | −5.499 [−5.560, −5.385] |
| Close decimals, `unique` | 17.553 | 10.735 | 7.642 | 10.124 | −6.830 [−6.969, −6.781] | +3.145 [+3.091, +3.203] |
| Structural equality | 73.955 | 73.251 | 12.511 | 7.737 | +0.412 [−0.413, +1.615] | +60.730 [+59.875, +62.495] |
| Packed projection | 3.360 | 3.214 | 64.402 | 5.668 | −0.172 [−0.206, −0.090] | −61.277 [−62.277, −60.934] |

The precision file deliberately puts many values in the same nine-digit
prefix. Updated ojq still needed full comparisons and lost every round to
both peers on this file. The equality control showed no clear change
between Oil builds and remained much slower than both peers. The projection
control ran slightly faster in this sample. Its packed loop was unchanged.

## Implementation and limits

The stable merge keeps a 41-bit order prefix and one incomplete-key bit
beside the 22-bit workspace address in each vector slot. Finite numbers
use the sign, normalized decimal power and up to nine significant digits.
The power is the written exponent plus the whole digit count minus the
number of leading zeros. Powers outside [−200, 200) share a prefix at
either extreme for each sign.
String keys use five bytes after any common prefix. Equal incomplete
prefixes fall back to the full comparison, including longer coefficients,
embedded NULs and containers. Address bits never decide a tie.

Keyed operations store a key and a payload per row. The merge takes equal
keys from the left, removing the need for a decimal insertion index.
Identity and direct fields supply a single key. Other filters run once
per item and keep the complete output stream for comparison. Printing
copies unchanged spans of text and aligned coefficients in bulk. These
timings include parsing, evaluation and printing, so they measure the
combined change. The x64 executable grew by 3,864 bytes to 347,718 bytes.
The ARM64 image grew by 4,552 bytes to 398,324 bytes.

## Method

The [runner](run.py) rebuilds both sides with the manifest-checked x64
seed and sources from `c4a08aab07568a1df8e7ccb795de5694ee0448f4`.
Only `builtins.oil`, `expression.oil` and `output.oil` come from the
checkout for the updated build. The new baseline's x64 binary happens
to match the previous study's updated binary byte for byte. All times
were collected afresh. Each command received the same named tmpfs file
as its final argument. The earlier study passed a file through stdin.

Before warmup, both Oil builds on native x64 and QEMU ARM64 11.1.4 had
to match an untimed jq run on each file. The runner checks bjq against
the [pinned executable hash](../../results/freestanding.json) and applies
the same output check before including it per file. Every warmup and
measured run required exit 0, empty stderr and byte-identical stdout.
Only native x64 runs were timed, including startup, piped output and exit.

Each ordering file contains 100 arrays of 200 elements except the single
large array. The stability case reverses sequential IDs before sorting
by five possible timestamps. The precision case mixes equivalent decimal
spellings, signed zero, long shared prefixes and neighboring integers
above the binary64 exact-integer boundary. The equality control compares
20,000 pairs using `.[0] == .[1]`. The projection control selects `.ok`
from 150,000 objects.

[Raw samples](samples.json) include two discarded warmup rounds and 31
measured rounds on CPU 14 of a shared AMD Ryzen AI Max+ 395 host. Python
3.14.8 used seed 89071 to shuffle cases, the two adjacent Oil runs and
the order of the Oil pair, jq and bjq within each case. The intervals
assume independent rounds with a common median, without adjustment for
multiple comparisons. Warm caches and host load can affect these figures.
Results apply to the listed files and commands.

## Reproduction

Run from the repository root with the baseline commit, jq, the pinned bjq
and the emulator available locally. Set `LD_LIBRARY_PATH` if the emulator
needs a separate library directory.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
bootstrap/tools/ojq/verify.sh
TMPDIR=/tmp python3 -B -m bench.updates.ojq-order2.run \
  --core 14 --runs 31 --blood-dir /path/to/blood12 > /tmp/ojq-order2.json
```
