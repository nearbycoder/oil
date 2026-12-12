# Cost of checking exact workspace loans on Linux x64

**The newer compiler took about 30% longer to check 4,800 writes with
60 live loans.** Moving the destination far beyond the loans gave no
clear relief. Even a single live loan cost about 23% on this input.
These four strict checks were the only jobs whose individual 95%
intervals lay entirely above +5%, on both first and steady launches.
The newer compiler lost all 256 first-launch pairs and all 256 steady
file-pair comparisons on those jobs.

| Strict check | First launch % [95%] | Steady % [95%] | Steady extra ms | Extra user instructions |
|---|---:|---:|---:|---:|
| Near, 0 loans | +5.37 [4.37, 6.32] | +5.04 [4.55, 5.57] | 0.921 | 4.77 M |
| Near, 1 loan | +23.83 [22.48, 25.21] | +23.37 [22.58, 23.95] | 4.432 | 25.77 M |
| Near, 60 loans | +29.30 [28.17, 30.51] | +29.71 [28.85, 30.31] | 5.674 | 38.41 M |
| Far, 0 loans | +5.75 [4.86, 6.81] | +5.06 [4.71, 5.55] | 0.892 | 4.77 M |
| Far, 1 loan | +23.32 [21.20, 24.72] | +23.65 [22.89, 24.38] | 4.481 | 25.77 M |
| Far, 60 loans | +30.56 [29.84, 33.27] | +29.97 [28.92, 30.58] | 5.620 | 39.99 M |

The jump from zero to one loan warrants profiling alongside the span
scan. In B, a live known span enables operand tracking in
`argument` and destination classification in `invoke_known`.
[`overlaps_loan`](../../../bootstrap/oil.oil#L4639) visits the live
spans even for a disjoint destination beyond all of them. The counter
pass measures the entire command. It cannot apportion the extra work
among these functions. Each percentage compares revisions on one input.
Near and far jobs were shuffled separately.

**All 31 steady intervals were positive.** On the real programs, median
build increases ranged from 0.84% to 3.47% and successful strict checks
from 0.84% to 2.73%. Building Oil took 2.71% longer [2.18, 3.21] and
checking it took 2.56% longer [2.08, 2.92]. Default builds of the six
write-heavy programs slowed by 4.68–5.39%, with all six steady intervals
crossing +5%. First-launch intervals included zero for the wire, snapshot
and reuse builds. Some short jobs were sensitive to order. For example,
the first wire build measured −2.88% with A first and +5.76% with B first.
The [full tables](results.md) include both order splits, absolute times,
distributions, intervals and the separate count pass.

**All 52 program/target combinations matched byte for byte** on the
successful builds. Three real inputs and nine untimed probes intentionally
write into live loans. Only the newer compiler rejected those strict
checks and builds. Both compiler hosts agreed on the diagnostics.

## What changed

A is `bdf6d0c09b83541b7ee120097f6f5c094950bade`. B is
`9b8bc89a8ffd1dd41a7034903a8152be176d7ee2`. B adds strict overlap
checking and includes earlier changes to generic option fields. The
comparison covers the entire revision range, including compiler code
layout. It cannot assign a timing difference to just one patch.

The [runner](run.py) benchmarks 17 default x64 builds and 14 successful
strict checks. The commands are `build FILES... -o NEW --target linux-x64`
and `check --json --all --must-use --strict-borrows FILES...`. Oil also
generates code during a check. These are whole compiler invocations.
Generated program execution and ARM64 emulation are untimed.

### Inputs

* Both sides build A's 368,625-byte compiler source for the `oil` job.
  The other real inputs match across both revisions. They include
  [ojq](../../../bootstrap/tools/ojq/), [oawk](../../../bootstrap/tools/oawk/),
  [ofmt](../../../bootstrap/tools/ofmt/), the [wire packet example](../../../bootstrap/lib/wire/examples/)
  and three programs with changed strict behavior, listed below.
* The generated controls use 8,192 short functions, 2,048 leaf calls
  with the caller first, and 1,024 record updates or constructions inside
  enum matches. See [language workloads](../../language/workloads.py)
  and [compiler-cost](../compiler-cost/run.py).
* Each [loan program](cases.py) has 20 functions with the same 60 distinct
  eight-byte slices, spaced 16 bytes apart from byte 12,000,000. The
  suffix counts live loans per function. The first 0, 1 or 60 bindings
  use `borrow`, with padded `let` for the rest. All 60 slices remain
  in scope for all writes and are read afterwards. Each function has 80
  unrolled groups of `packed_set`, `put_cell` and `slice_put`, for 4,800
  static writes in all. A local byte address, cell index and independent
  mutable slice select the same destination. The programs check each
  return value and verify the final byte and every loan's first byte.
* `near` writes at 12,000,472. The cell fits exactly between slices 29
  and 30 (zero-based), inside the range spanned by 60 loans. With one
  loan only slice 0 is borrowed. `far` adds 16,000,000 bytes to the
  destination, beyond every slice. Both addresses are aligned and in
  bounds. At each distance the three programs have the same source length,
  token positions and ELF bytes per target. The local values are known
  exactly at compile time. Dynamic addresses and helper-mediated writes
  are outside this comparison.

### Successful builds and strict rejections

[Preflight](verify.py) reads both local Git trees and checks the Linux seed
hashes against the common manifest. The x64 seed builds fresh x64 and
ARM64 compilers from each source. Each resulting compiler rebuilds its
own source with both safety flags for both targets. Every self-rebuild
matches its corresponding fresh stage byte for byte. A also reproduces
both shipped Linux seeds. The timed x64 stages have 270,821 and 277,109
bytes respectively.

For each program both x64 and QEMU AArch64 compilers build both targets
with default flags and with both safety flags where accepted. Every
successful build of the same input and target must match one ELF,
including across flags. Preflight checks ELF layout and runs each distinct
program/target pair once against expected stdout, empty stderr and exit
zero. The compiler job instead reproduces A's verified stages, which run
throughout preflight. Successful JSON checks must agree across hosts
except for `imageBytes`, which must match the host's ELF length.

A accepts all inputs. B rejects these three unmodified programs under
strict checks. Their **default builds** remain in the timings.

| Input | First rejected write | Loan |
|---|---|---|
| [snapshot tests](../../../bootstrap/lib/snapshot/tests.oil#L137) | `packed_copy(15, 14, 4)` | bytes 14–17 |
| [reuse example](../../../bootstrap/lib/snapshot/reuse.oil#L10) | `slice_put(frame, 2, 7)` | bytes 1–2 |
| [frames contracts](../../../bootstrap/lib/frames/tests/contracts.oil#L136) | `packed_set(600, …)` | byte 600 |

Nine additional untimed controls direct one of the three local writes
at loan 0, 29 or 59. The ordinary programs read the changed byte back
through the affected loan. For all 12 rejections the two B hosts must
report `write overlaps borrowed slice` at the expected file and byte
offset. Both strict check and strict build must exit 2, with no executable
left behind. Comparing a rejection to A's successful check would conflate
different work.

## How the pairs were collected

The [schedule](../guard-cost/run.py) shuffles all 31 jobs in each of 64
blocks with seed 61827. Each job in each block gets two new files with
distinct inodes and verified compiler bytes. All 3,968 files exist before
timing and stay until the end. Per job each combination of creation and
first launch order occurs 16 times. **First launch** means the first exec
of that file. Files were written and read back, inputs had been used in
preflight, and caches were never flushed. This measures a cold first
launch of a new executable file with warm data.

Each pair's first launches precede two warmup pairs and six steady pairs,
three with each side first. Every sample uses a fresh process with an
empty environment on logical CPU 20. The wall clock wraps process launch
through exit, including I/O. Output comparison and cleanup are outside
the interval. Each build uses a fresh path and must match the full x64
ELF. Checks must reproduce the complete successful JSON bytes. All
35,712 durations are retained, including 7,936 warmup observations.
A separate [counter helper](../placement/count.c) then makes 3,968 more
checked invocations, one per file, measuring user-mode events only.
There are no retries or outlier exclusions.

The [analysis](check.py) computes B − A and 100 × (B − A) / A for each
adjacent pair, then takes the median within each file pair for steady
launches. First launches use one pair directly. Each row reports medians
across 64 file pairs. The 10th and 90th percentiles use linear interpolation
on the 64 percentage changes. The individual 95% sign intervals use
ordered values 24 and 41. The [regression rule](../regression/) compares
the unrounded lower bound with +5%. Intervals assume independent pairs
with a common median. Shared host activity and drift may violate those
assumptions. There is no adjustment for multiple comparisons.

### Host load and uncertainty

The 423-second run used Linux x64 on an AMD Ryzen AI Max+ 395 with
tmpfs scratch space, the powersave governor and no CPU isolation.
QEMU AArch64 11.1.4 ran only during verification. The one-minute load
average ranged from 4.87 to 102.84 at block boundaries on this 32-thread
host. The raw data retain a 588.164 ms steady `many_functions` build in
block 43. CPU 4 shares a physical core with CPU 20 and was busy for
84.2% of the sampled time, 100% in the first half and 66.0% in the second.

After observing the load spike, we split the same run chronologically
into two sets of 32 blocks (interval ranks 10 and 23). The steady
60-loan estimates were +29.57% and +29.71% near, +29.90% and +30.09%
far. Both halves also exceeded +5% for the single-loan strict checks.
This split is a sensitivity check within one shared-host run. Repeat
borderline results on a quiet host before treating them as stable.

## Replay offline

Use Python 3.11+ from the repository root with both pinned Git objects
available locally. The [raw report](raw.json) includes source and binary
hashes, ordered input paths, check reports, diagnostics, load samples and
the original measurements. Each row holds the block, job, first copy
written, first side per launch pair, first side for counts, A and B
nanoseconds, then A and B event counts. Events are cycles, instructions,
L1 instruction and data read misses and instruction TLB read misses.
The first commands run without Oil, QEMU or performance counters.

```sh
b=bench/agent/checker-spans
(cd "$b" && sha256sum -c SHA256SUMS)
python3 -B -m unittest bench.agent.checker-spans.test_study
python3 -B -m bench.agent.checker-spans.check | diff -u "$b/results.md" -
python3 -B -m bench.agent.checker-spans.activity
```

For a full untimed replay on Linux x64, provide an executable temporary
directory and `qemu-aarch64` on PATH or set `QEMU_AARCH64` to its local
path with any required `LD_LIBRARY_PATH`. Replay builds only the fixed
commands defined by the harness. It compares the resulting evidence
with the archive. Add `--json` to the checker for unrounded estimates.

```sh
python3 -B -m bench.agent.checker-spans.check --replay | diff -u "$b/results.md" -
```

For fresh data, allow at least 1.2 GiB of executable scratch space and
use GNU stat. Choose an available CPU if 20 is unavailable. Omit
`--counters` when `cc`, Linux performance headers or the five unmultiplexed
events are unavailable. The runner creates its report exclusively.

```sh
d=$(mktemp -d)
TMPDIR=/tmp python3 -B -m bench.agent.checker-spans.run --core 20 --counters "$d/run.json"
python3 -B -m bench.agent.checker-spans.check "$d/run.json" --replay
```

The [supplemental CPU trace](cpu.csv) uses the first eight accounting
fields per logical CPU from Linux `/proc/stat`. A separate observer ran
on CPU 7 at roughly one-second intervals. [activity.py](activity.py)
uses the first and last samples within the timing window
(including endpoints if present), counting idle and I/O wait as nonbusy.
These CPU-wide totals cannot identify individual processes. On a machine
with the same topology, the optional observer can run in a second terminal
with the same paths as the collector. Start it before or during collection.
It stops once the report has data.

```sh
taskset -c 7 python3 -B -m bench.agent.checker-spans.activity --record "$d/run.json" "$d/cpu.csv"
python3 -B -m bench.agent.checker-spans.activity "$d/run.json" "$d/cpu.csv"
```
