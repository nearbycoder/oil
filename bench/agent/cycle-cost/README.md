# Cost of the Oil dependency walk

The 2,048-function forward chain built **2.92% faster for Linux x64**
and **2.16% faster for Linux ARM64** than with `15cafea7`. The x64 compiler
won 200 of 201 x64 pairs and 195 of 201 ARM64 pairs. All 34 output images
matched the [original corpus](../compiler-cost/) byte for byte.

Across 6,834 default build pairs the candidate won 5,967 and lost 867.
Of the 34 jobs, 32 had 95% intervals below zero. **Both records jobs
slowed down**, by 0.55% [0.46, 0.73] on x64 and 1.77% [1.57, 1.95] on
ARM64. No interval reached the [5% regression threshold](../regression/).
See the [full table](results.md) for both orders and all controls.

## What changed

[The compiler](../../../bootstrap/oil.oil) scans a body locally until it
finishes or enters an unvisited function. At descent it saves the token
after the call. Returning resumes that scan. Calls to finished functions
leave the saved position alone. Neighboring token bytes come directly
from packed token rows. Ordinary parentheses outside a chain skip the
handler stack helper.

The old compiler already gated cycle rendering on a back edge and
`--json --detail`. The closing token now comes directly from the live
scan. Suspended callers still supply the other call sites. File indexing
remains on the fatal detailed path, beside the trace routines. The
[resume test](../../../bootstrap/tests/cycle-trace/verify.py) checks that
nested handlers, shared leaves and a return from a different callee do
not change the highlighted call or earlier edges.

## How much came from the walk

The [runner](run.py) also built two instrumented x64 compilers in
temporary storage. It read Oil's monotonic clock immediately before and
after the default `visit_functions` call. This excludes header indexing,
name table restoration and body compilation. It checked which programs
entered that call on **both** targets, then timed the seven positive
inputs separately for x64.

| Input | Walk change % [95% interval] | Whole x64 build change % [95% interval] |
|---|---:|---:|
| Forward chain | -34.77 [-35.07, -34.30] | -2.92 [-3.05, -2.83] |
| Forward fanout | -31.51 [-31.75, -31.16] | -3.64 [-3.80, -3.45] |
| Oil | -23.98 [-24.41, -23.45] | -2.95 [-3.01, -2.85] |
| ogrep | -26.25 [-26.73, -25.94] | -2.84 [-2.92, -2.75] |

All seven walk intervals fell below zero. The other ten inputs,
including records and the callee-first chain, skipped the walk. Their
timings still moved. Code layout changed, including the placement of
the error-only location indexer. Probes also change layout. The walk
saved a paired median 70.3 µs on the forward chain and the uninstrumented
build saved 108.1 µs in a separate run. Those measurements cannot
attribute the entire build change to the walk.

For context, the three [signed-cost](../signed-cost/) focus jobs also ran
in a separate shuffled pass. Forward chain rose 4.00% [3.86, 4.16] from
`8d822e80` to `7347f6fd`. The candidate still took 1.38% [1.19, 1.60]
longer than `1462112e` on this job. Each comparison used a fresh pair.
The older step changed obligations and diagnostics together.

## Scope and method

- The [raw data](raw.json) pin the candidate by Git blob, the five Linux
  seed revisions by commit and the corpus by report digest. Candidate
  stages grew from 243,961 to 244,161 bytes for x64 and from 266,888 to
  267,132 for ARM64. They are built in scratch space only.
- Preflight checks seed manifests and rebuilds both targets from every
  historical x64 compiler's own source. Both `15cafea7` and the candidate
  on x64 and QEMU ARM64 must regenerate both generations of both Linux
  images exactly. Each corpus image passes ELF checks and the original
  smoke test or Oil seed comparison. All later builds, including probes
  and warmups, must match its bytes.
- Each default timing covers one fresh x64 compiler process through exit,
  with empty environment and the original [build timer](../../language/run.py).
  ARM64 timings measure cross-compilation. Validation, cleanup and emulation
  occur outside that timer. These numbers describe compiler cost only.
- Logical CPU 11, sibling 27, shared AMD Ryzen AI Max+ 395, Linux x64,
  Btrfs, warm caches, no isolation or fixed frequency. One-minute load
  averages went from 3.72 to 6.85 during the default builds. Short
  exploratory runs informed the implementation. Host conditions and code
  layout may change the outcome when other work is integrated.
- Each suite shuffles jobs and side order every round. Each recorded
  triple gives the job with the first side, then both timings in execution
  order in nanoseconds. The first two rounds are warmups. All 201
  measured pairs per comparison count. The [checker](check.py) reports
  the median of `100 × (after − before) / before` and separately the
  median difference. The sign-test limits use ranks 87 and 115, assuming
  independent rounds with a common median. Coverage is per comparison,
  without a multiple-testing correction.

## Reproduce offline

Run from the repository root with Python 3.11+ and the local Git objects
used by [signed-cost](../signed-cost/) and this patch. The first two
commands check the data and regenerate the tables without running Oil.

```sh
b=bench/agent/cycle-cost
python3 -B -m unittest bench.agent.cycle-cost.test_cost
python3 -B -m bench.agent.cycle-cost.check --markdown | diff -u "$b/results.md" -
```

Replay and collection use Linux x64 with logical CPU 11 available,
executable temporary storage and `qemu-aarch64` on PATH or specified by
`QEMU_AARCH64`. Collection also needs GNU stat. The runner only creates
a new report.

```sh
python3 -B -m bench.agent.cycle-cost.check --replay --markdown | diff -u "$b/results.md" -
d=$(mktemp -d)
python3 -B -m bench.agent.cycle-cost.run "$d/raw.json"
python3 -B -m bench.agent.cycle-cost.check --markdown "$d/raw.json"
```
