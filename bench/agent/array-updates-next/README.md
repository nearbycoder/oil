# Copying an array on a checked hit

**Patched native code took less time than current native on all eight
x64 traces in both collections.** Seven improvements held up in both
runs after correcting for multiple comparisons. The smallest, when 56
pulses went to meter zero, had a repeat interval of −1.65% to +0.23%.
The patch still lost to [oarray](../../../bootstrap/tools/oarray/) on
all three pulse traces with hits.

Each cell shows the median paired change in elapsed time for
[64 pairs](raw.json) and [32 fresh pairs](repeat.json). Positive means
the native version named first took longer. Each comparison used its
own adjacent launches.

| Trace | Current vs lowered | Patched vs current | Patched vs lowered |
|---|---:|---:|---:|
| Pulses, spread | +14.02% / +14.41% | −3.54% / −3.30% | +9.53% / +10.10% |
| Pulses, hot | +8.10% / +8.16% | −1.18% / −0.78% | +7.08% / +7.14% |
| Pulses, mixed | +10.57% / +10.48% | −7.65% / −7.77% | +2.57% / +2.97% |
| Pulses, all invalid | −1.50% / −1.02% | −2.01% / −1.98% | −3.68% / −4.20% |
| Roster, mostly valid | −2.43% / −2.28% | −7.64% / −6.81% | −9.96% / −9.83% |
| Roster, mixed | +4.04% / +2.80% | −13.75% / −13.64% | −10.43% / −10.30% |
| Roster, invalid first day | −0.57% / −0.33% | −5.85% / −5.27% | −5.79% / −5.69% |
| Roster, invalid second day | −2.04% / −1.95% | −8.84% / −8.12% | −9.98% / −9.74% |

Mixed roster reversed the [earlier loss](../array-updates/). The patch
beat current in 64/64 and 32/32 pairs, and beat lowered in 63/64 and
32/32. Spread pulses remained the largest loss against lowered, with
62/64 and 32/32 pairs slower. Both launch orders agreed on the direction
for every patched runtime comparison.

[Full results](results.md) include wall times, individual and simultaneous
intervals, order splits, win counts, build stages and sizes.

* All eight patched vs current build intervals included zero. The x64
  pulses build in the first run measured −2.24% with current first and
  +8.89% with patched first. Including translation, patched native builds
  took 94.46–95.11% less time than lowered builds.
* Relative to current, patched pulse and roster ELFs shrank by 16 and 64
  bytes on x64, 24 and 96 bytes on ARM64. The compiler itself grew by
  492 bytes on x64 and 620 bytes on ARM64.

## What changed

The [candidate](candidate.patch) recognizes a bare array binding. It
evaluates the index and replacement, checks the unsigned index, then
copies the array from the frame only on a hit. A miss returns the
original index. The [pulse loop](../array-updates/pulses.oil) uses
a four-word local. The [roster](../array-updates/roster.oil) clears a
day in a seven-word parameter, then assigns a team in the pending copy.
A failed assignment discards the clear. These programs exercise those
three update sites. They do not cover all widths or receiver expressions.

The [runner](run.py) extracts only the required local Git objects at
`3d5118430adcd4fd8af6df9dadaeba7b9431b7b2`. The patch contains the
compiler hunks rebased to that source, with no inventory or seed edits.
It applies in a private directory containing only `bootstrap/oil.oil`.
The resulting source has SHA-256
`4ec9110103c8249566a40b2f14c1ea1ba134551013723219bad8af8d53b6cfe8`.

* **C** uses the current compiler. Both rebuilt Linux images matched the
  manifest-checked seeds. The current x64 compiler built **P**, the patched
  compiler, for both targets. For C and P each x64 and emulated ARM64
  compiler then reproduced both images byte for byte.
* **L** uses the current [oarray](../../../bootstrap/tools/oarray/).
  Both lowerer hosts produced identical translations. C and P each
  compiled L into the same bytes per program and target. The translations
  and all eight C and L program images match the [prior archive](../array-updates/raw.json).
* Both compiler hosts checked each source form with `--must-use --strict-borrows`
  and emitted identical programs per compiler, form and target. Each
  x64 compiler emitted [maps](../../../bootstrap/tools/oaddr/) for both
  targets. Each ARM64 compiler built without maps.
* All three distinct forms passed the eight traces and 619 probes on
  x64 and QEMU AArch64 11.1.4. Each trace repeats 64 requests 16,384
  times. The [oracle](../array-updates/cases.py) checks every final slot,
  the rejection count and the last bad index, including 2⁶⁴−1. The 512
  prefixes and 107 single requests check intermediate state and rollback.
  All runs require exact stdout, empty stderr and exit zero. QEMU was untimed.

## Timing and uncertainty

Each collection used a fresh process, rebuild and shuffle. Each round
shuffled 44 jobs, with separate adjacent pairs for each comparison. For
each job the two warmups used both launch orders and the measured pairs
split evenly between orders. Only warmups were excluded. The initial
eight-pair pilot was separate from both collections.

The [timer](../array-reads/run.py) covers fresh processes through exit,
including I/O. It checks receipts, newly translated sources and emitted
ELFs outside the timer. Both build stages time only x64 tools, including
when targeting ARM64. Each L build uses the compiler on the other side
of its pair. `build` starts L from translated source. `full` charges L
for running oarray, checking and writing that source too. Building the
compilers and oarray is outside both stages.

The [checker](check.py) takes the median of `100 × (B − A) / A` for each
job, where the prefix gives A then B. Individual 95% sign intervals use
ranks 24 and 41 of 64, or 10 and 23 of 32. For the 48 runtime comparisons
(three pairs × eight traces × two collections), simultaneous 95% intervals
use a Bonferroni bound of 0.05 / 96 per tail, giving ranks 19 and 46 or
7 and 26. Both estimates assume independent pairs with a common median
within each job. Shared machine load can violate that assumption.

Logical CPU 14 shared a core with CPU 30 on a Ryzen AI Max+ 395 using
the powersave governor and Btrfs scratch space. One-minute load at round
boundaries ranged from 5.27 to 6.37, then 5.52 to 5.77 in the repeat.
Frequency and competing work were uncontrolled. The timings include
loop, error handling and code layout effects. They cannot isolate one
write or establish ARM64 performance.

## Reproduce offline

From the repository root, Python 3.11+ can verify the archive and
regenerate the tables without Git history, Oil or an emulator.

```sh
b=bench/agent/array-updates-next
python3 -B -m unittest bench.agent.array-updates-next.test_check
python3 -B -m bench.agent.array-updates-next.check | diff -u "$b/results.md" -
```

Replay needs Linux x64, Git with the pinned objects locally, Bash,
executable scratch space and `qemu-aarch64` on PATH or set in
`QEMU_AARCH64`. Set `LD_LIBRARY_PATH` if the emulator needs private
libraries. Collection also needs logical CPU 14 and GNU stat. Set
`TMPDIR` to choose the scratch filesystem.

```sh
python3 -B -m bench.agent.array-updates-next.check --replay
d=$(mktemp -d)
python3 -B -m bench.agent.array-updates-next.run "$d/raw.json"
python3 -B -m bench.agent.array-updates-next.run --repeat "$d/repeat.json"
python3 -B -m bench.agent.array-updates-next.check --directory "$d"
```
