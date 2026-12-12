# Checked array updates on Linux

**Native `array_set` took longer on four of eight x64 traces in both runs.**
The largest loss came from recording pulses across four meters. With 62
valid IDs per 64 pulses, native lost 62 of 64 pairs and all 32 repeat
pairs. On the seven-day roster the result depended on the requests.
Native took less time with two rejected changes per batch and more time
with 32 rejections.

Each percentage is the median paired change in whole-program wall time
against [oarray](../../../bootstrap/tools/oarray/). Positive means native
took longer. Counts are per batch. A successful first write still counts
as a hit if the second fails and the program discards the change.

| Program and trace | Hits | Misses at first / second write | [64 pairs](raw.json) | [32 fresh pairs](repeat.json) |
|---|---:|---:|---:|---:|
| Pulses, spread across meters | 62 | 2 / 0 | +13.48% | +13.23% |
| Pulses, 56 for meter zero | 62 | 2 / 0 | +8.12% | +7.99% |
| Pulses, mixed | 32 | 32 / 0 | +11.14% | +11.25% |
| Pulses, all invalid | 0 | 64 / 0 | −1.28% | −0.85% |
| Roster, mostly valid | 125 | 1 / 1 | −3.33% | −2.54% |
| Roster, mixed | 80 | 16 / 16 | +3.28% | +4.41% |
| Roster, invalid first day | 0 | 64 / 0 | −0.11% | −0.47% |
| Roster, invalid second day | 64 | 0 / 64 | −1.60% | −2.07% |

[All results](results.md) give absolute times, 95% sign intervals, order
splits, losses and sizes. Both intervals for invalid first days included
zero. The other seven runtime intervals excluded zero in both runs.

* **Build** starts with the original source for native and pretranslated
  source for lowered. Across both programs, targets and runs, wall medians
  were 0.311–0.365 ms native and 0.326–0.391 ms lowered. Launch order
  mattered. The repeat x64 roster change was −16.12% with lowered first
  and +4.40% with native first. Its combined interval included zero.
* **Full** starts both from the original. Lowered includes launching
  oarray, its checks and writing a temporary source file, followed by
  compilation. Medians were 0.317–0.357 ms native and 6.732–7.198 ms
  lowered. Both build comparisons time the x64 compiler, including
  ARM64 cross-builds. Building the compiler and oarray is outside both.
* **Size** uses [map](../../../bootstrap/tools/oaddr/) ranges from the
  first user function through EOF, including generated helpers. Native
  reduced those ranges and whole ELF files by 238 and 590 bytes on x64,
  352 and 896 bytes on ARM64 (pulses and roster respectively).

## What ran

[Pulses](pulses.oil) matches one checked write per tick. [Roster](roster.oil)
uses `try` to stage a clear, then assigns a team. The caller commits both
or keeps its old week. Each program repeats a 64-request argument trace
16,384 times, then prints all slots, the rejection count and last bad ID.
The [Python oracle](cases.py) finds the last occurrence of each meter and
checks both days before changing a dictionary. Misses include the length,
9 and `/`, which decodes to 2⁶⁴−1. A trailing argument selects one pass for
512 prefix checks and 107 single-request probes. These cover every tested
index pair on a fresh roster, including equal days and two invalid days.

The [runner](run.py) pins the Linux seeds and tools to local Git revision
`9a2de40536a336bf07f2990fc1ab205f17590f20`. The x64 seed reproduced both
manifest-checked seeds byte for byte. Both versions of oarray emitted the
same source. Both compilers checked each form with `--must-use --strict-borrows`
and emitted identical bytes per form and target, with maps on x64 and
without maps on the ARM64 compiler. Both forms passed all traces and
probes on x64 and QEMU AArch64 11.1.4. Emulation was untimed.

Each collection used a new process, rebuild and shuffle. Each round
shuffled 16 jobs. Both launch orders occurred equally often within each
job, separately for two warmup pairs and the measured pairs. Only warmups
were excluded. The [timer](../array-reads/run.py) covers fresh processes,
I/O and exit. Every invocation must succeed with empty stderr. Exact stdout,
translated sources and executable bytes are checked outside the timer.
The [checker](check.py) takes `100 × (native − lowered) / lowered` per pair.
Interval ranks are 24 and 41 of 64 or 10 and 23 of 32, assuming independent
pairs with a common median and without adjusting across jobs.

The shared Ryzen AI Max+ 395 used logical CPU 14 (sibling 30), the powersave
governor and Btrfs scratch space. One-minute load ranged from 4.53 to 6.10
at round boundaries and 6.05 to 6.25 in the repeat. Frequency and competing
work were uncontrolled. These fixed traces include loop, error handling and
code layout effects. They cannot isolate one update or predict ARM64 speed.

## Reproduce offline

From the repository root with Python 3.11+, verify the archive and
regenerate the tables without Oil, Git history or an emulator.

```sh
b=bench/agent/array-updates
python3 -B -m unittest bench.agent.array-updates.test_check
python3 -B -m bench.agent.array-updates.check | diff -u "$b/results.md" -
```

Replay and collection also need Linux x64, the pinned local Git objects,
Bash, executable scratch space and `qemu-aarch64` on PATH or in
`QEMU_AARCH64`. Collection requires CPU 14 and GNU stat.

```sh
python3 -B -m bench.agent.array-updates.check --replay
d=$(mktemp -d)
python3 -B -m bench.agent.array-updates.run "$d/raw.json"
python3 -B -m bench.agent.array-updates.run --repeat "$d/repeat.json"
python3 -B -m bench.agent.array-updates.check --directory "$d"
```
