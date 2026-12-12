# Building Oil, ojq and Crude

On one Linux x64 host, median build times fell **30.47% to 34.14%** across
six builds in the [repeat run](results.json). Both compilers used the same
sources and produced byte-identical executables for each target. Each row
compares 31 adjacent pairs of fresh compiler processes. The updated compiler
took less time in all 186 pairs in this run.

| Program | Target | 56cc08d (ms) | 42c141f (ms) | Change | Paired difference (ms), median [95% interval] |
|---|---|---:|---:|---:|---:|
| Oil | x64 | 10.877 | 7.547 | −30.62% | −3.352 [−3.369, −3.326] |
| Oil | ARM64 | 10.797 | 7.312 | −32.27% | −3.521 [−3.557, −3.497] |
| ojq | x64 | 30.803 | 20.909 | −32.12% | −9.872 [−9.889, −9.735] |
| ojq | ARM64 | 30.518 | 20.098 | −34.14% | −10.403 [−10.465, −10.361] |
| Crude gallery | x64 | 187.371 | 130.287 | −30.47% | −57.467 [−57.939, −57.176] |
| Crude gallery | ARM64 | 186.721 | 123.830 | −33.68% | −62.253 [−62.891, −61.996] |

Percentages compare unrounded medians. The last column subtracts the earlier
time from the updated time within each pair, then takes the median and
[sign-test interval](../gaps.py). Negative values favor the update.

We repeated the study because the [first run](busy.json) overlapped heavy
host activity. The one-minute load average started at 118.5 and one gallery
build took 1,128 ms. The repeat started at 40.2 as load subsided. We kept
all observations separate. The first run had seven slower pairs and no ties.

| Program | Target | 56cc08d (ms) | 42c141f (ms) | Change | Slower pairs out of 31 |
|---|---|---:|---:|---:|---:|
| Oil | x64 | 11.129 | 7.723 | −30.60% | 2 |
| Oil | ARM64 | 11.037 | 7.451 | −32.49% | 1 |
| ojq | x64 | 31.244 | 21.261 | −31.95% | 1 |
| ojq | ARM64 | 31.076 | 20.588 | −33.75% | 0 |
| Crude gallery | x64 | 190.726 | 132.633 | −30.46% | 1 |
| Crude gallery | ARM64 | 190.209 | 127.248 | −33.10% | 2 |

## What was timed

The [runner](run.py) extracts [56cc08d](https://github.com/nearbycoder/oil/tree/56cc08da4080c8060c1c74a2e1f88eb534828881)
and [42c141f](https://github.com/nearbycoder/oil/tree/42c141fb802ee49a345eb1772865084b8089b890)
from local Git objects and checks seed hashes against each manifest. All Oil
sources, including the two fixed-point library files for Crude, come from
42c141f. The inputs are the compiler itself (218,934 bytes), the complete
[freestanding ojq](../../bootstrap/tools/ojq/) (15 files, 453,716 bytes) and
the native [Crude gallery](https://github.com/nearbycoder/crude/tree/8675dda365e4e938fcdbba0887f872546142d05a)
(189 files, 2,785,433 bytes). Crude's build script generates dispatch code
for 77 scenes and supplies the exact source order during setup. Only its
final compiler invocation is timed.

Each run pins the driver and children to logical CPU 12 on an AMD Ryzen AI
Max+ 395 with Btrfs storage. Two warmup rounds precede 31 recorded rounds.
Seed 73547 shuffles the six jobs, then the compiler order within each pair.
The first two rows of `pair_order_first_side` describe the discarded warmups.
Each subsequent row gives the job order and the compiler that ran first.
The reports list ordered filenames and SHA-256 of file contents joined by
one LF between files. Byte totals exclude those separators.

The [timer](../language/run.py) spans process launch through exit and pipe
collection for `build FILES... -o image --target TARGET` with an empty
environment. It includes reading sources and writing the executable.
Outside the timer, all 396 builds per run, including warmups, must pass
ELF architecture and byte comparisons. Compiler outputs additionally match
both updated Linux seeds. The x64 gallery must match the native script's
build. The runner removes each image before the next build. ARM64 is a
cross-compilation target. No emulator is used.

These warm-cache measurements cover all changes between the two commits.
They cannot isolate a single optimization or predict application runtime.
CPU frequency, scheduling and filesystem activity can affect the results.

## Reproduce offline

Use Linux x64, Python 3.12 or newer, Git, Bash and GNU coreutils. Run from
the Oil repository root with the pinned Git objects present locally. Pass
the path to the Crude repository and an available logical CPU. The runner
uses an executable temporary directory under the ignored Oil output tree
and leaves both checkouts intact.

```sh
python3 -B -m bench.compile-apps.run ../crude --core 12 > local-builds.json
```
