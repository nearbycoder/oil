# Strict workspace checks after the store dispatch change

**Checking 4,800 disjoint writes took 10.29–11.49% less time with live
loans than at `7dd04cad`.** That saved 1.45–1.53 ms per steady check.
Both runs show a similar gain whether the writes land between slices
or far beyond them. Against the earlier `bdf6d0c0` compiler, checking
still took about 8% longer with one loan and 15% longer with 60.

Each cell gives the median paired change in steady strict check time
and its individual 95% sign interval, in percent. Negative means faster.

| Destination, loans | vs 7dd04cad, 64 pairs | vs 7dd04cad, 32 fresh | vs bdf6d0c0, 64 pairs | vs bdf6d0c0, 32 fresh |
|---|---:|---:|---:|---:|
| Near, 0 | -0.71 [-1.25, -0.41] | -0.87 [-1.37, -0.10] | +3.98 [+3.68, +4.66] | +4.18 [+3.33, +5.18] |
| Near, 1 | -11.49 [-11.87, -11.13] | -11.09 [-11.61, -10.65] | +8.10 [+7.87, +8.82] | +7.91 [+7.37, +8.88] |
| Near, 60 | -10.29 [-10.66, -10.03] | -10.65 [-11.36, -9.94] | +14.72 [+14.50, +15.19] | +14.56 [+13.90, +14.90] |
| Far, 0 | -0.79 [-1.09, -0.42] | -0.96 [-1.40, -0.54] | +4.12 [+3.65, +4.42] | +3.98 [+3.22, +4.83] |
| Far, 1 | -10.99 [-11.66, -10.73] | -11.30 [-12.03, -10.59] | +7.89 [+7.32, +8.18] | +8.07 [+7.60, +8.49] |
| Far, 60 | -10.66 [-10.93, -10.40] | -10.32 [-11.15, -10.06] | +14.72 [+14.41, +15.05] | +14.47 [+13.75, +15.13] |

With one or 60 loans, `cf78e59a` won 384/384 steady file pairs and
382/384 first launches against `7dd04cad`. It lost 384/384 steady
pairs and 379/384 first launches against `bdf6d0c0`. In both runs and
both phases, the simultaneous intervals show gains against the previous
compiler and slowdowns above 5% against the early one on all four jobs.
The [separate counter pass](results.md) found about 1.12 million fewer
user instructions against the previous compiler with no loans, 16.52
million fewer with one and 17.65 million fewer with 60.

### Controls and remaining slowdowns

* Against `7dd04cad`, no individual timing interval lay entirely above
  zero. The repeat's steady snapshot build was +0.32% [−0.31, +0.99].
  Five first-launch estimates were positive. The main run had reuse
  +1.17%, near-1 +0.15% and far-1 +0.02% builds. The repeat had the
  wire build +1.87% and ofmt check +0.35%. Launch order mattered on
  short jobs. The repeat's first wire build measured −3.41% with the
  previous compiler first and +4.51% with the current one first.
* The steady Oil build changed −0.33% and −0.58% against the previous
  compiler. The strict check changed −0.87% and −0.82%. The short-function
  build improved 4.08% and 4.24% with just 15 fewer median instructions,
  a reason to consider code layout alongside the work avoided.
* Against `bdf6d0c0`, **all 31 steady intervals were positive in both
  runs**. The Oil build cost 2.04% and 2.17% more, its strict check 1.49%
  and 1.25% more. Default builds of the six write inputs cost 4.69–5.05%
  more. Only the four live-loan strict checks met the regression rule.

**All 52 program and target combinations reproduced the original images.**
Both span-aware compilers reproduced all 12 strict rejections, including
the diagnostic locations, on both Linux hosts. The earlier compiler
accepted those inputs. See the [full results](results.md) for all timings,
quantiles, order splits and counters.

## Comparison

Each comparison uses adjacent launches on Linux x64. A is one of two
baselines and B is always the temporary `cf78e59a` compiler. The two
comparisons have separate samples, even for B.

| Version | Git revision | x64 stage, bytes | ARM64 stage, bytes |
|---|---|---:|---:|
| Previous | `7dd04cad7318c5789fb9fa8763a666827aab6c29` | 277,601 | 305,532 |
| Early | `bdf6d0c09b83541b7ee120097f6f5c094950bade` | 270,821 | 297,792 |
| Current | `cf78e59aad4cabd7dea73fb8f0d0203cde5859cb` | 277,721 | 305,680 |

The [compiler change](../../../bootstrap/oil.oil#L4639) computes the
destination end once per span scan. It uses builtin arity and signature
to skip unrelated writer tests and stops classifying a store once its
name matches, even on a miss. It also separates user call summaries
from builtin operand tracking. The loop still visits the known spans.
The previous comparison measures the combined edit, including code
layout. The early comparison also includes generic option inference,
strict overlap checking and array update changes. The
[original study](../checker-spans/) used `9b8bc89a` as its newer stage.

### Fixed workload

The [runner](run.py) uses all 31 original jobs for both comparisons and
both runs. It times these whole compiler commands, including code
generation during a check.

```text
oil build FILES... -o NEW --target linux-x64
oil check --json --all --must-use --strict-borrows FILES...
```

* The six [write inputs](../checker-spans/cases.py) each have 20 functions
  with 60 aligned, eight-byte slices spaced 16 bytes apart. Each function
  borrows the first 0, 1 or 60 and binds the others with padded `let`.
  It makes 80 groups of `packed_set`, `put_cell` and `slice_put` calls,
  then checks the destination and all 60 first bytes. That gives 4,800
  static writes at known, disjoint addresses.
* Near starts at byte 12,000,472 in the gap between slices 29 and 30
  (zero-based). Far starts at byte 28,000,472 beyond the last slice.
  With one loan only slice 0 is borrowed. At each distance, source length,
  token positions and output bytes stay fixed across loan counts.
* Controls include the same 368,625-byte Oil source, ojq, oawk, ofmt,
  wire, 8,192 short functions, 2,048 calls with the caller first and
  1,024 record constructions or updates inside enum matches. The six
  write inputs and these eight controls each get a default build and a
  strict check. Three more default builds cover snapshot, reuse and frames.
  All real inputs come from `bdf6d0c0`, including the historical versions
  of those last three programs. Later revisions moved or removed their loans.

### Correctness before timing

[Preflight](verify.py) reads three local Git trees and verifies each
Linux seed against its manifest. The previous and current trees have
identical seed bytes. The early x64 seed checks and builds the compiler
sources into fresh x64 and ARM64 stages. Each stage rebuilds its source
with both safety flags for both targets and must reproduce both images
byte for byte. Early and previous stages also match their shipped seeds.
Current differs from both. All temporary files stay outside the checkout.

We rerun the [original verifier](../checker-spans/verify.py) with the early
stage and each span-aware stage in separate output directories. The
[original archive](../checker-spans/raw.json) pins the ordered input
paths, hashes, smoke commands, expected output, successful JSON checks,
ELF hashes and rejection diagnostics.

* Both compiler hosts emit both targets with default flags and, where
  accepted, both safety flags. All builds for a given input and target must
  match one ELF. Preflight checks ELF layout and executes each distinct
  program image with fixed input, requiring expected stdout, empty stderr
  and exit zero. The Oil input instead reproduces the verified early
  stages, which themselves run during preflight. For successful checks,
  only the host-dependent `imageBytes` field may differ across hosts.
* The early compiler accepts all 26 inputs. The other stages reject
  snapshot's `packed_copy`, reuse's `slice_put` and frames' `packed_set`
  under strict checking. Nine additional cases hit loan 0, 29 or 59 with
  one of the three local writers. The checks must return 2 with the same
  `write overlaps borrowed slice` diagnostic and source position. A strict
  build must return 2 with the expected error and leave no executable.
  Default execution observes the mutation. No rejection is timed.
* Native Linux x64 and QEMU AArch64 11.1.4 run correctness checks.
  Only native Linux x64 compiler processes enter the timing and event data.

## Sampling and uncertainty

The [main collection](raw.json) uses 64 blocks with seed 61828. A separate
process builds fresh stages and copies for the [repeat](repeat.json),
32 blocks with seed 61829. Each block shuffles 62 jobs (31 per baseline).
The [original copy and timing code](../checker-spans/run.py) creates
two new, byte-verified executable files per job per block. All files
exist before timing and remain until collection ends. Creation order
and first launch order are balanced together per job, 16 file pairs per
combination in the main run and eight in the repeat.

The first execution of each file precedes two warmup pairs and six
steady pairs, three with each side first. Sources and copies were read
beforehand and caches were never flushed. First launch measures the
first exec of a new file with warm data. Every launch uses a fresh
process in an empty environment. The monotonic wall clock covers launch
through exit, including I/O. Full x64 ELF or successful JSON byte
comparison and cleanup follow each invocation outside the timer. Every
build uses a new output path. Failures stop the run with a partial report.
The two runs retain 107,136 durations from 11,904 files, including
23,808 warmup observations. There were no retries or outlier exclusions.

Each raw row contains the block, baseline/job, first side written, the
nine first sides in launch order, first side for counters, A and B
nanoseconds, then A and B event vectors. The separate [counter pass](../placement/count.c)
runs one more checked invocation per file after all timing in that run.
Events are user cycles, instructions, L1 instruction and data read misses,
and instruction TLB read misses. These totals cover the entire command.

The [checker](check.py) uses the [original estimators](../checker-spans/check.py).
For each adjacent pair it computes B − A and 100 × (B − A) / A. Each
file pair contributes one first result and one median over its six steady
pairs. Warmups remain in the archive and are excluded from estimates.
Job medians and interpolated P10 and P90 use file pairs. Absolute times
are separate medians. The JSON output also gives process P10, P50, P90,
P95 and maximum in milliseconds, and estimates by chronological half.

Individual 95% sign intervals use ranks 24 and 41 of 64, or 10 and 23
of 32. The [regression rule](../regression/) flags an unrounded lower
percentage bound above +5%. We also give simultaneous 95% intervals for
all 248 percentage comparisons (31 jobs × two baselines × two phases ×
two runs). The Bonferroni allowance of 0.05 / 496 per tail gives ranks
17 and 48 or 6 and 27. These intervals assume independent file pairs
with a common median. Host load and frequency changes may violate this
assumption. Order splits and counter intervals are descriptive.

### Shared host

The Linux x64 host used an AMD Ryzen AI Max+ 395, the powersave governor
and tmpfs scratch space. Logical CPU 20 shared a physical core with CPU 4.
Neither CPU was isolated. The [tables](results.md) include one-minute load
ranges and CPU busy fractions from the first eight fields of `/proc/stat`
at block boundaries. Idle and I/O wait count as nonbusy. CPU totals
include other work and cannot identify which process caused a delay.

The 523-second main run had a one-minute load range of 4.36–12.18.
CPU 4 was busy 2.2% of the time. Block 29 includes a 1,099.497 ms
warmup of the current compiler on `build/far-0`. A 189.766 ms first
launch of the early compiler on `build/near-60` and a 77.278 ms steady
strict check of ojq by the current compiler remain in the estimates.
The 262-second repeat had a load range of 3.74–7.83 and CPU 4 was
busy 1.7% of the time. The earlier study reported 84.2% sibling activity.
Compare adjacent pairs within each run. Absolute timings across studies
reflect very different machine loads.

The study covers whole compiler invocations on these inputs. It cannot
measure native ARM64 performance, isolate one changed function, establish
the cost of a dynamic destination or generalize to writes through helpers.

## Reproduce locally

Use Python 3.11+ from the repository root. These commands check the
samples and regenerate [all tables](results.md) without Git history,
Oil execution or QEMU.

```sh
b=bench/agent/checker-spans-next
(cd "$b" && sha256sum -c SHA256SUMS)
python3 -B -m unittest bench.agent.checker-spans-next.test_study
python3 -B -m bench.agent.checker-spans-next.check | diff -u "$b/results.md" -
```

For a full untimed replay, use Linux x64, an executable scratch directory
and all three Git revisions available locally. Provide `qemu-aarch64` on
PATH or set `QEMU_AARCH64` and any required `LD_LIBRARY_PATH`. The checker
rebuilds the fixed inputs, compares the results to both archives and
never executes archived commands.

```sh
export TMPDIR=/tmp
python3 -B -m bench.agent.checker-spans-next.check --replay | diff -u "$b/results.md" -
```

For new data allow at least 2.3 GiB of executable scratch space and use
GNU stat. Run sequentially on one available logical CPU. Omit `--counters`
on both runs if the C compiler, Linux performance headers or five
unmultiplexed user events are unavailable. Each report requires a new path.

```sh
set -e
d=$(mktemp -d)
python3 -B -m bench.agent.checker-spans-next.run main --core 20 --counters "$d/raw.json"
python3 -B -m bench.agent.checker-spans-next.run repeat --core 20 --counters "$d/repeat.json"
python3 -B -m bench.agent.checker-spans-next.check --directory "$d"
python3 -B -m bench.agent.checker-spans-next.check --directory "$d" --json > "$d/estimates.json"
```
