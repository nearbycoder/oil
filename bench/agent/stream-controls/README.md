# Did the freestanding stream commands slow down?

**CSV summation slowed by 0.71%** in a fresh 256-pair comparison on Linux
x64. The new oawk lost 176 pairs. Its median added time was 71.5 µs,
and its paired CPU time rose 0.80%. This is below the [5% regression
allowance](../regression/README.md). No other slowdown was statistically
clear. Both JSON queries and TSV summation were faster. The three search
results remain inconclusive.

All seven [published wall medians](../../README.md#self-hosted-tools-on-linux-x64)
had risen between separate runs on CPU 6. For example, CSV took 11.064
then 12.763 ms and TSV took 1.850 then 3.806 ms. Those comparisons mix
changes in the executables with changes in host conditions. The table
below compares adjacent launches of the **same six published binaries**
rebuilt from their respective sources on CPU 11.

## Repeat on the original output sink

A is `e3054759`. B is `caa5c363`. Positive changes mean B took longer.
Times are separate wall medians. Percentages are medians of the paired
changes with individual 95% sign intervals. Each row has 256 pairs.

| Task | A ms | B ms | Change % [95% interval] | B losses | Adjusted p |
|---|---:|---:|---:|---:|---:|
| ogrep count, 1 in 17 | 2.484 | 2.502 | −0.63 [−2.08, +1.21] | 124 | 1 |
| ogrep count, 1 in 2 | 3.414 | 3.437 | +0.98 [−0.78, +2.23] | 137 | 1 |
| ogrep numbered lines | 3.336 | 3.339 | +0.27 [−0.89, +1.27] | 132 | 1 |
| ojq paths | 9.457 | 9.301 | −1.46 [−1.67, −1.20] | 50 | 4.99e−23 |
| ojq names | 9.583 | 9.371 | −2.11 [−2.37, −1.79] | 29 | 8.08e−39 |
| oawk sum TSV column 1 | 2.121 | 2.071 | −3.26 [−3.62, −2.71] | 56 | 4.57e−21 |
| oawk sum CSV column 3 | 9.965 | 10.058 | +0.71 [+0.48, +0.97] | 176 | 4.93e−9 |

The [four initial batches](raw.json) each used 64 measured pairs per task.
Two sent output to `/dev/null` as in the original suite. Two checked every
timed stdout in a regular file. CSV changes were +0.36%, +0.48%, +0.37%
and +0.50%. Two CSV intervals and one sparse count interval lay above
zero. None of these losses survived adjustment across 28 comparisons.
The consistent CSV direction prompted the [separate repeat](repeat.json)
of all seven tasks with fresh builds and `/dev/null`. CSV was slower in
both launch orders in the repeat (+0.24% A first, +1.18% B first).
The [full tables](results.md) keep all batches, orders, wins, ties,
losses, load readings and p-values separate.

## What ran

- The [runner](run.py) reads trusted local Git objects with `git show`.
  Each [older](../../results/history/freestanding-recovery-3.json) and
  [newer](../../results/freestanding.json) run record is read from
  `558679fc5c85dd555aae68dca145efaba0189108`, which contains both reports.
  The corresponding source commits are
  `e3054759d8b0ba52b401adb38fde8b24b86e8359` and
  `caa5c3639a8efce0195747da5e53b15411227d4c`.
  Both Linux x64 seeds matched their manifests and report hashes. Each
  rebuilt its own compiler byte for byte. Each compiler built its own
  ordered, hash-checked sources. All six ELF sizes and SHA-256 hashes
  matched the run records before execution. All three images grew, from
  262,363 to 271,295 bytes for ogrep, 334,186 to 365,356 for ojq and
  170,808 to 189,176 for oawk.
- The [original fixture generator](../../run.py) reproduced the byte counts
  and SHA-256 hashes of all five redirected stdin files and seven expected
  outputs in both reports. The original flags were identical across builds.
  Each ran as `./tool` in its own directory with `LC_ALL=C` and `PATH=/usr/bin`.
  The study ran locally without the original mount namespace or other peers.
- Before and after each batch every command had to exit zero, write no
  stderr and match its generated stdout byte for byte. The [original C
  meter](../../meter.c) checks exit status and times fork through wait,
  including startup and I/O. Only the meter's timing line was allowed on
  stderr. The null sink discards timed stdout. In the two file batches
  output was checked after the clock stopped, including in warmups.
- Each round shuffled the seven jobs. Each job launched A and B back to
  back in randomly balanced order, once each first during two warmups,
  then equally often first in measured rounds. All samples are retained.
  Each raw entry is `[task, order, first, second]`. Each measurement is
  `[wall_ns, cpu_ns, peak_rss_KiB]` with 100 ns wall and 1 µs CPU precision.
  Only wall time is used for significance testing.

## Interpreting uncertainty

The [checker](check.py) takes the median of `100 × (B − A) / A`.
The [sign intervals](../regression/compare.py) use sorted ranks 24 and
41 of 64 or 112 and 145 of 256. They assume independent pairs with a
common median and have no multiple-comparison adjustment. For a separate
two-sided randomization test, hold each pair's faster position or tie
fixed under the hypothesis that assignment has no effect. Count the
balanced A-first assignments giving an absolute difference between wins
and losses at least as large as observed. Adjust these exact p-values
by Bonferroni across 28 initial tests and separately across seven repeat
tests, using 0.05 as the cutoff.

The AMD Ryzen AI Max+ 395 had 32 logical CPUs. CPU 11 shared a core with
CPU 27. The governor was powersave and the scratch filesystem was Btrfs.
One-minute system load ranged from 13.82 to 15.30 at the initial batch
boundaries and went from 11.85 to 11.69 during the repeat. Both collections
were on the same shared machine within minutes. Search strongly favored
the second launch. For sparse counts in the repeat B went from 4.89%
faster when second to 4.44% slower when first. Balanced assignment handles
a fixed position advantage. Cache effects that depend on which build ran
previously, scheduling, clock changes and correlated measurements can
limit inference. These are warm-input results for the complete builds.
Compiler and tool sources both changed. No single edit, other platform,
cold start or historical load effect can be isolated here.

## Reproduce offline

Run from the repository root with Python 3.11+ and the local Git objects.
The default check reads both records, validates the plans, schedules and
samples and regenerates the tables. Add `--replay` on Linux x64 to rebuild
and check all 14 commands without timing. The recorded times themselves
cannot be authenticated by replay.

```sh
d=bench/agent/stream-controls
(cd "$d" && sha256sum -c SHA256SUMS)
python3 -B -m unittest bench.agent.stream-controls.test_check
python3 -B -m bench.agent.stream-controls.check | diff -u "$d/results.md" -
python3 -B -m bench.agent.stream-controls.check --replay | diff -u "$d/results.md" -
```

A new measurement requires Linux x64, CPU 11, Clang, GNU stat, CPU
topology and governor information in sysfs, and executable temporary
storage. Run the two collections sequentially, saving to new paths.

```sh
work=$(mktemp -d)
python3 -B -m bench.agent.stream-controls.run "$work/raw.json"
python3 -B -m bench.agent.stream-controls.run --repeat "$work/repeat.json"
python3 -B -m bench.agent.stream-controls.check --directory "$work"
```
