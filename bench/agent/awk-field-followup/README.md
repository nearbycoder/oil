# Filter and reorder fields in freestanding oawk

The [Apple tools filter](../apple-tools/run.py) took about 91% less time
with the new [oawk scanner](../../../bootstrap/tools/oawk/main.oil) on a
shared Linux x64 host. The program `$3 >= 95 { print $2, $1 }` selects
about 5% of 65,536 comma-separated rows. The scanner locates the test
column alongside the output fields and compares short unsigned integers
directly. Other values still use AWK's numeric or text comparison.
The x64 executable grew from 186,536 to 189,148 bytes.

These measurements cover Linux only. The system peer was GNU awk 5.4.1.
The [original Apple M6 measurements](../apple-tools/README.md) used a
different OS, processor and system awk. Native Mac performance of this
change is unknown.

## Checked command times

Each row has 31 measured rounds. Times are separate wall-clock medians in
milliseconds. Change is the median percentage change from old to new Oil
within pairs with an individual 95% sign interval. Wins count pairs in
which the new executable finished sooner.

| Run | Workload | Before | After | GNU awk | Change % [95% interval] | Wins |
|---|---|---:|---:|---:|---:|---:|
| first | filter | 23.972 | 2.117 | 6.171 | -91.18 [-91.24, -91.11] | 30 |
| first | dense | 37.850 | 2.845 | 9.861 | -92.48 [-92.55, -92.38] | 31 |
| first | mixed | 29.246 | 9.514 | 5.843 | -67.41 [-67.47, -67.34] | 31 |
| first | project | 2.291 | 2.300 | 7.253 | -0.53 [-2.03, +2.40] | 16 |
| first | sum | 0.641 | 0.637 | 5.679 | -2.29 [-4.03, +4.68] | 17 |
| first | arithmetic | 34.058 | 34.252 | 6.440 | +0.57 [-0.03, +0.99] | 10 |
| repeat | filter | 24.330 | 2.243 | 6.508 | -90.81 [-90.87, -90.72] | 31 |
| repeat | dense | 40.989 | 3.098 | 10.769 | -92.46 [-92.62, -92.40] | 31 |
| repeat | mixed | 28.392 | 9.811 | 6.220 | -65.01 [-65.30, -64.92] | 30 |
| repeat | project | 2.449 | 2.455 | 7.874 | +1.65 [-0.91, +3.19] | 15 |
| repeat | sum | 0.729 | 0.717 | 6.122 | +1.41 [-7.28, +8.59] | 15 |
| repeat | arithmetic | 35.055 | 35.446 | 6.950 | +2.20 [+0.70, +2.64] | 8 |

* **Dense** reverses the comparison to `10 <= $3`, accepting about 90%.
  **Mixed** uses 32,768 whitespace records with signed fractions, exponents,
  padded values, text and missing fields. It remained slower than GNU awk.
* The **project** and **sum** controls had intervals spanning zero in both
  runs. **Arithmetic** adds zero to the field, forcing the general evaluator
  with the same output on this input. It was inconclusive in the first run
  and 2.20% slower in the repeat. An earlier prototype that changed the
  evaluator's comparison dispatch had a 7.13% slowdown on this control.
  The final patch keeps that dispatch intact.
* Both runs used logical CPU 10 on an AMD Ryzen AI Max+ 395. Shared load,
  clock variation, code placement and correlated samples can affect the
  results. Intervals have no correction for multiple comparisons.

## Reproduce

From the repository root at this change, use Python 3.11+ on Linux x64.
The [runner](run.py) reads the baseline and its verified compiler from local
Git commit `f282dda10c26e41bd82b07840eccbdd7ca5fb93e` and builds the
current sources with the same compiler. It uses the Apple suite's regular
file [timer and output checks](../apple-tools/measure.py). Each invocation
must exit zero with empty stderr and the independently generated stdout
length and SHA-256. The timer includes startup, I/O and exit. Opening files
and checking results happen outside it.

The [first](first.json) and [repeat](repeat.json) reports include input,
output, source and executable identities, two warmup rounds and all timed
samples in order. Each round shuffles the workloads. Oil builds run back
to back with balanced first positions. GNU awk runs just before or after
the pair. Checking rebuilds both programs, runs all three commands, verifies
the order and recomputes the statistics. Set `QEMU_AARCH64` to a Linux
ARM64 emulator to check the six outputs on that target too. Emulation is
excluded from timings.

```sh
study=bench.agent.awk-field-followup.run
for run in first repeat; do
    python3 -B -m "$study" --check "bench/agent/awk-field-followup/$run.json"
done
work=$(mktemp -d)
python3 -B -m "$study" --seed 868660 > "$work/first.json"
python3 -B -m "$study" --seed 44577 > "$work/repeat.json"
```
