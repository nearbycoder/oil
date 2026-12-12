# Direct frame reads on Linux

**Direct reads reversed the hit-heavy fare slowdown on this x64 host.**
With 62 valid zones and two misses per batch, the previous native binary
again took longer than the [oarray](../../../bootstrap/tools/oarray/)
control. The new binary beat both in two runs. Each row below uses its
own adjacent pairs. Values are median changes in elapsed time with
individual 95% sign intervals. Negative means faster.

| Hit-heavy fares | [64 pairs](raw.json) % | [32 fresh pairs](repeat.json) % |
|---|---:|---:|
| Previous native vs lowered | +2.84 [+2.38, +3.37] | +3.47 [+2.58, +4.19] |
| New native vs lowered | −3.45 [−3.93, −2.65] | −3.23 [−3.91, −2.34] |
| New native vs previous native | −5.81 [−6.17, −5.45] | −6.06 [−7.09, −4.94] |

The [original comparison](../array-reads/) found +2.68% and +3.30%.
Here the new binary won 58/64 and 31/32 pairs against lowered fares,
63/64 and 32/32 against previous native fares. Both launch orders agreed
on the direction. The other five traces also improved against both
controls in both runs.

| Elapsed time change | New vs lowered, 64 / 32 pairs | New vs previous, 64 / 32 pairs |
|---|---:|---:|
| Fares, misses | −8.22% / −7.44% | −4.37% / −4.58% |
| Fares, mixed | −8.92% / −8.90% | −7.71% / −7.75% |
| Shifts, mostly valid | −20.28% / −20.74% | −11.74% / −12.59% |
| Shifts, misses | −7.45% / −7.46% | −3.51% / −3.59% |
| Shifts, mixed | −20.26% / −20.00% | −9.78% / −10.17% |

[All results](results.md) give absolute times, intervals, order splits,
wins, losses and whole ELF sizes. Compared with previous native code,
fares and shifts shrank by 29 and 120 bytes on x64, 60 and 248 bytes
on ARM64. On x64 the previous code copied each array to the stack and
loaded from `[rsp+rax*8]` on a hit. The new fare lookup loads directly
from `[rbp+rax*8-0x28]`. Both shift reads negate the in-range index
before loading from `[rbp+rax*8+0x58]` because parameter slots run
in the opposite direction.

## What ran

The [runner](run.py) reuses the [original preflight and timer](../array-reads/run.py).
Each collection builds in fresh directories using local Git objects.

* **P** uses `6997768347a13ae81091b7ab21bdd799e3161880`. The x64 seed
  matches its manifest and reproduces itself. The baseline tools,
  lowered sources and all eight original ELFs match the previous archive.
* **L** uses that revision's independent oarray record and helper translation.
  Each comparison uses the compiler of the native side for L. All three
  compilers emitted byte-identical lowered ELFs for each program and target.
* **N** uses only the new compiler source from
  `9f2ea92ee62390ecdd6ebe7ed6079cac7b68609c`. A separate build from
  `65e192eaa0d21075ff6b13ebf50aa7c8402f210d`, which also includes
  `array_set`, emitted identical native and lowered programs on both targets.
  The baseline built both x64 compilers and each rebuilt itself byte
  for byte. The combined compiler was untimed.

[Fares](../array-reads/fares.oil) reads a four-price local array.
[Shifts](../array-reads/shifts.oil) reads an eight-mask parameter twice
unless the first read fails. Both use the same 64-request argument traces
and 16,384 batches as before. The [integer oracle](../array-reads/cases.py)
predicts totals, rejections and the last bad index including 2⁶⁴−1.
All three distinct versions passed the six traces and 89 single-request
probes on Linux x64 and QEMU AArch64 11.1.4. Every run required exact
stdout, empty stderr and exit zero. Emulation was untimed.

Each round shuffled 30 jobs. Each job balanced both launch orders
separately for two warmup pairs and the measured pairs. The repeat used
a fresh process, rebuild and shuffle. Only warmups were excluded. Each
wall interval covers process launch through exit, including I/O. Source
and executable comparisons happen outside the timer. The [checker](check.py)
computes `100 × (B − A) / A` per pair with A then B named in each job
prefix. Interval ranks are 24 and 41 of 64, or 10 and 23 of 32.
They assume independent pairs with a common median, without adjustment
across jobs.

The x64 compiler used `--must-use --strict-borrows` throughout program
builds, including ARM64 cross-builds. The `build` comparison starts L
from pretranslated source. These short builds were order-sensitive.
For example, the first x64 fares build measured −11.86% with L first
and +8.33% with N first. Two repeat intervals comparing the compilers
included zero. The `full` comparison starts both from original source
and includes launching oarray, checking and writing the intermediate
file on L. N took 94.87–95.32% less time there.

Logical CPU 12 shared a core with CPU 28 on a Ryzen AI Max+ 395 using
the powersave governor and Btrfs scratch space. One-minute system load
went from 7.80 to 7.86, then 7.79 to 7.08 in the repeat. CPU frequency
and competing work were uncontrolled. These fixed whole-program traces
include loop and code layout effects. They cannot isolate one lookup
or establish ARM64 performance.

## Reproduce offline

From the repository root with Python 3.11+, check the samples and regenerate
the tables without running Oil.

```sh
b=bench/agent/array-reads-next
python3 -B -m unittest bench.agent.array-reads-next.test_check
python3 -B -m bench.agent.array-reads-next.check | diff -u "$b/results.md" -
```

Replay needs Linux x64, local Git objects, executable scratch space,
Bash and `qemu-aarch64` on PATH or in `QEMU_AARCH64`. If the isolated
`9f2ea92e` commit is absent, use `--replay-combined` to verify every timed
program's bytes and outputs using the baseline and combined commits.
Full replay and collection need all three revisions. Collection also
requires CPU 12 and GNU stat.

```sh
python3 -B -m bench.agent.array-reads-next.check --replay
d=$(mktemp -d)
python3 -B -m bench.agent.array-reads-next.run "$d/raw.json"
python3 -B -m bench.agent.array-reads-next.run --repeat "$d/repeat.json"
python3 -B -m bench.agent.array-reads-next.check --directory "$d"
```
