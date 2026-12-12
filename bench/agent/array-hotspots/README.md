# Returning an array directly from a match arm

**The patch narrowed both pulse losses on Linux x64.** In both runs it
cut spread time by over 5% and hot time by over 3% against current Oil.
Spread still took about 4% longer than lowered Oil. Hot remained slower
at the median, but its repeat simultaneous 95% interval against lowered
ran from −0.11% to +4.41%. Mixed pulses changed from a median loss to a
clear win.

Each cell gives the median paired change in elapsed time for
[64 pairs](raw.json) / [32 fresh pairs](repeat.json). Positive means
the version named first took longer. C is native at `3225f800`, P adds
the scratch patch and L uses [oarray](../../../bootstrap/tools/oarray/).

| Trace | C vs L | P vs C | P vs L |
|---|---:|---:|---:|
| Pulses, spread | +9.08% / +9.40% | −5.20% / −5.77% | +3.81% / +4.13% |
| Pulses, hot | +6.58% / +6.74% | −4.14% / −3.82% | +1.40% / +2.16% |
| Pulses, mixed | +2.11% / +3.26% | −10.55% / −11.72% | −8.63% / −9.04% |
| Pulses, all invalid | −3.55% / −3.15% | −1.80% / −2.71% | −5.57% / −5.73% |
| Roster, mostly valid | −9.36% / −9.70% | −3.55% / −4.81% | −13.84% / −14.08% |
| Roster, mixed | −10.62% / −11.57% | −2.98% / −2.22% | −12.77% / −12.41% |
| Roster, invalid first day | −5.78% / −5.39% | +0.63% / +0.42% | −5.28% / −4.62% |
| Roster, invalid second day | −10.40% / −9.77% | −0.95% / −0.71% | −10.30% / −11.76% |

[Full results](results.md) include both launch orders, wins, wall times,
intervals, build stages and file sizes.

* Spread and hot each have 62 hits and the same two misses per 64 pulses.
  P beat C on spread in 59/64 and 31/32 pairs, and on hot in 56/64 and
  30/32. Both launch orders agreed. All four pulse traces and mostly
  valid roster improved against C in both runs with simultaneous intervals
  excluding zero.
* The only repeated median regression against C was invalid first day.
  Its simultaneous intervals were −1.25% to +2.60% and −1.29% to +3.63%.
  Both invalid-day controls always bypass the changed success body.
  The all-invalid pulse control also bypasses it, yet sped up measurably.
  Code layout matters when interpreting these results.
* All eight individual P vs C build intervals included zero. For example,
  the repeat x64 pulse build measured −6.64% with C first and +11.34% with
  P first. There is no clear build-time improvement against C.

## What the patch removes

Both [pulses](../array-updates/pulses.oil) and [roster](../array-updates/roster.oil)
return a whole array from `ok(updated) { updated }`. At
`3225f800b900f8427dd841cc2e76d352293bb70a`, the compiler unpacks the
result into array registers, stores the words to the match binding's
frame slots and immediately reloads them. On x64, the four-word pulses
case spends 71 bytes on that store and reload, including three pushes
and three pops. The earlier copy inside `array_set` is still present.

The [scratch patch](candidate.patch) keeps the unpacked payload in
registers for a fixed-array arm whose only token inside the braces is
the binding's name. It still binds, reserves slots and checks the body.
The adjacent-read marker uses the token position and the slot plus 64,
in the unused range between local and argument slots. This relies on
the current frame layout. Other expressions and lowered records take
the existing path. There are no compiler or seed changes in this study.

* Parenthesizing just the returned binding disables the change. For both
  programs on both targets, C on either spelling and P on the grouped
  spelling emitted identical ELFs. The two lowered compilations also
  agreed byte for byte. The [prior archive](../array-updates-next/raw.json)
  supplied an additional check. Its P and L images match this study's C
  and L respectively for both programs and targets.
* P saved 71 / 100 bytes for pulses and 130 / 184 bytes for roster
  (x64 / ARM64). The compiler grew by 264 / 288 bytes.
* The [extra verifier](verify.py) checks both arm orders, all seven widths,
  distinct high-bit words, a different return binding, a body with a
  local copy, and misses at the length and 2⁶⁴−1. Each of four builds
  per target produced all 784 expected words. Valid cases fill 64 slots.
  Both compiler hosts rejected a binding through slot 65 at the same byte
  before and after patching. The [array-set suite](../../../bootstrap/tests/array-set/)
  also passed on the scratch source, including ten programs in three
  modes, five lowering comparisons and 74 rejections per compiler host.

## Measurement and limits

[Collection](run.py) and [analysis](check.py) reuse the
[previous study](../array-updates-next/) with scoped overrides for the
pins, archive, CPU and shuffles. The 44 jobs, oracle, blocking timer and
statistics are unchanged. Separate exploratory runs screened conditional
moves, direct loads and returning the array binding. Only the last
candidate went into either reported collection.

Each process rebuilt the tools from local Git objects and applied the
patch in a fresh directory. Both C images matched the manifest-checked
seeds. For C and P the x64 and emulated ARM64 compilers each reproduced
both compiler images and agreed on every program image. Both lowerer
hosts agreed on source. All three forms ran all eight 64-request traces
(16,384 batches each) and 619 prefix and single-request probes on both
targets. The oracle checks every slot, the rejection count, the full last
bad index, empty stderr and exit zero. QEMU AArch64 11.1.4 was untimed.

Each round shuffled the jobs. Within each job adjacent launches split
evenly between orders, excluding only two warmup pairs. Each comparison
uses its own pairs. The estimate is the median of `100 × (B − A) / A`
for whole-process elapsed times, including startup and I/O. The results
give individual 95% sign intervals and simultaneous 95% intervals over
48 runtime comparisons across the two runs (Bonferroni, ranks 19–46 of
64 and 7–26 of 32). These assume independent pairs with a common median
within each job. Build times use x64 tools for both targets. Only the
full build charges L for translation. Every timed output was checked.

Linux x64 CPU 11 shared a Ryzen AI Max+ 395 core with CPU 27. The governor
was powersave and the scratch filesystem Btrfs. Load and frequency were
uncontrolled. Repetition on this machine cannot establish performance
on other hardware. Changes on paths that never return the array can
reflect layout, branch distances and noise. The timings cannot allocate
the residual loss to individual instructions.

## Reproduce from the repository root

Python 3.11+ can validate the saved evidence offline.

```sh
b=bench/agent/array-hotspots
python3 -B -m unittest bench.agent.array-hotspots.test_check bench.agent.array-updates-next.test_check
python3 -B -m bench.agent.array-hotspots.check | diff -u "$b/results.md" -
```

Replay needs Linux x64, local Git objects for the pinned revision, Bash,
executable scratch space and `qemu-aarch64` on PATH or in `QEMU_AARCH64`.
Set `LD_LIBRARY_PATH` if required by the emulator. For new measurements,
CPU 11 must be available and GNU stat installed.

```sh
python3 -B -m bench.agent.array-hotspots.check --replay
python3 -B -m bench.agent.array-hotspots.verify
d=$(mktemp -d)
python3 -B -m bench.agent.array-hotspots.run "$d/raw.json"
python3 -B -m bench.agent.array-hotspots.run --repeat "$d/repeat.json"
python3 -B -m bench.agent.array-hotspots.check --directory "$d"
```
