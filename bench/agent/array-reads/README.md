# Checked array reads on Linux

**Native `array_get` slowed hit-heavy fares by 2.68% and 3.30%** in two
Linux x64 runs. It saved time on the other five traces in both runs.
The largest saving came from mixed shift requests. Each cell below is
the median paired change in whole-program wall time with a 95% sign
interval. Positive means native took longer.

| Program and trace | Hits / misses per batch | [64 pairs](raw.json) % | [32 fresh pairs](repeat.json) % |
|---|---:|---:|---:|
| Fares, mostly valid | 62 / 2 | +2.68 [+1.93, +3.16] | +3.30 [+2.54, +3.85] |
| Fares, misses | 0 / 64 | −3.96 [−4.59, −3.53] | −3.69 [−4.78, −3.11] |
| Fares, mixed | 32 / 32 | −1.44 [−2.12, −0.92] | −1.12 [−2.40, −0.85] |
| Shifts, mostly valid | 125 / 2 | −9.22 [−9.48, −8.90] | −9.58 [−10.00, −8.92] |
| Shifts, misses | 0 / 64 | −4.15 [−4.69, −3.58] | −3.79 [−4.60, −3.36] |
| Shifts, mixed | 80 / 32 | −11.86 [−12.14, −11.55] | −11.72 [−12.42, −11.36] |

[All results](results.md) include elapsed times, both launch orders,
losses and whole ELF sizes. Across both programs and targets, native
builds took **5.33–8.11% less time** given already lowered source on
the other side (`build`). Starting both from the original source (`full`)
increased the savings to **94.25–94.71%**. That comparison includes
launching [oarray](../../../bootstrap/tools/oarray/), its checks and
writing the intermediate file on the lowered side. Native files were
193 and 584 bytes smaller on x64, 288 and 932 bytes smaller on ARM64
(fares and shifts respectively). ARM64 build rows time the x64 compiler.

## What ran

[The runner](run.py) pins the compiler and lowerer to local Git revision
`6997768347a13ae81091b7ab21bdd799e3161880`. The manifest-checked x64
seed rebuilds itself byte for byte. That stage checks and builds the
original and generated record/helper forms with `--must-use --strict-borrows`.
Each invocation repeats a fixed 64-request argument trace 16,384 times.

* [Fares](fares.oil) matches one read from four zone prices per trip.
* [Shifts](shifts.oil) uses `try` to read two of eight worker availability
  masks and counts shared slots. A bad first ID skips the second read.
  Of 32 mixed rejections, 16 occur at each read.
* The [Python oracle](cases.py) sums prices or intersects sets of hours.
  It predicts exact stdout including the rejected count and last bad ID.
  Invalid digits include the array length and `/` decodes to 2⁶⁴−1.
  Both forms passed all traces and 89 single-request probes across the
  two programs on x64 and QEMU AArch64 11.1.4. Emulation was untimed.

Every round shuffles all 14 jobs. Each side runs first equally often within
each job, separately for two warmups and measured pairs. All samples remain
in the JSON. Only warmups are excluded. The clock covers fresh processes,
startup, I/O and exit. Every run must exit zero with empty stderr and exact
stdout. Every translation and build must reproduce the checked bytes.
Comparisons happen outside the timer. The [checker](check.py) uses
`100 × (native − lowered) / lowered` per pair. Interval ranks are 24 and
41 of 64 or 10 and 23 of 32, assuming independent pairs with a common
median, without adjustment across jobs.

The shared Ryzen AI Max+ 395 used logical CPU 12 (sibling 28). Load rose
from 3.53 to 33.45 during the first run, prompting the separate repeat.
Frequency and competition were uncontrolled. Order mattered for short builds.
The first x64 fares build changed by −9.25% with lowered first and −0.25%
with native first. These repeated traces include loop and code layout
effects and cannot isolate the cost of one read.

## Reproduce offline

From the root with Python 3.11+, verify the archive and regenerate the tables.

```sh
b=bench/agent/array-reads
python3 -B -m unittest bench.agent.array-reads.test_check
python3 -B -m bench.agent.array-reads.check | diff -u "$b/results.md" -
```

Replay and collection also need the pinned local Git objects, Linux x64,
Bash, executable scratch space and `qemu-aarch64` on PATH or in
`QEMU_AARCH64`. Collection requires CPU 12 and GNU stat.

```sh
python3 -B -m bench.agent.array-reads.check --replay
d=$(mktemp -d)
python3 -B -m bench.agent.array-reads.run "$d/raw.json"
python3 -B -m bench.agent.array-reads.run --repeat "$d/repeat.json"
python3 -B -m bench.agent.array-reads.check --directory "$d"
```
