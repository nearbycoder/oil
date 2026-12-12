# Oil compiler cost at 1462112 on the original 34 jobs

**No default build still exceeds the 5% slowdown allowance.** All 34 paired
95% intervals for `1462112` versus `048f3c5` and all 34 versus `1e0e261`
ended below +5%. All 34 output images matched the [original study](../compiler-cost/)
byte for byte. The two `records` builds still warrant attention.

Against `048f3c5`, 32 jobs were faster and the new compiler won 1,908 of
2,074 pairs. Against `1e0e261`, all 34 jobs were faster, with 2,002 wins.
There were no ties. Building the original Oil source took **10.57% less
time for x64 and 11.32% less for ARM64** than with `048f3c5`.
The [full tables](results.md) give times, paired differences, intervals,
image sizes and results by which compiler ran first.

## What happened to the nine regressions?

The original data flagged both targets of `many_functions`,
`many_functions-forward` and `records`, plus x64 `fanout-forward`,
`deep_chain` and `repeated_files`. Seven now have intervals entirely below
zero versus `048f3c5`. The two remaining jobs are below the allowance.

As a control we also reran `048f3c5` → `1e0e261`. All 34 intervals were
again positive. Five cleared +5% this time, including both targets of
`many_functions`, x64 `fanout`, x64 `repeated_files` and ARM64 `records`.
Sixteen intervals included +5%. Host load, CPU and the other jobs in the
shuffled rounds differed from the original study. Compare adjacent builds
within each run.

### The remaining records cost

This input has 1,024 functions matching enum variants and constructing
or updating records with narrow fields. We repeated just these two jobs
with a new shuffle and 201 pairs after seeing their initial results.
Each cell shows the median paired change in percent and its 95% interval.
Positive changes mean slower builds.

| Target | 61 pairs vs 048f3c5 | 201 pairs vs 048f3c5 | 61 pairs vs 1e0e261 | 201 pairs vs 1e0e261 |
|---|---:|---:|---:|---:|
| x64 | +0.92 [0.46, 1.78] | +2.16 [1.89, 2.43] | -5.26 [-6.37, -4.72] | -4.01 [-4.17, -3.78] |
| ARM64 | +0.17 [-0.52, 1.52] | +1.34 [1.05, 1.63] | -4.97 [-5.60, -4.47] | -4.90 [-5.13, -4.73] |

ARM64's initial interval includes zero and its median changed sign with
pair order. In the [focused repeat](records.md), both targets took longer
than with `048f3c5` in both orders. The paired increases were 87.1 µs for
x64 and 51.8 µs for ARM64. The two studies remain separate.

## Startup, input and code generation

We repeated the schedule with four clock reads added to temporary copies
of each compiler. In the full study **all 68 startup intervals** comparing
`1462112` with either older compiler included zero. The driver and input
stage was faster in every such comparison. On x64 Oil versus `048f3c5`,
the paired startup change was −2.4 µs [−11.2, 20.2], driver and input
−540.8 µs [−548.2, −536.2], and declarations −122.2 µs [−131.4, −95.0].

**Only the two records jobs cleared +5% in the declarations stage versus
`048f3c5`.** That stage includes dependency ordering, type and range checks,
code generation and linking. The compiler performs these together. A
separate `check` invocation would still generate code internally.

| Target | Declarations % [95%], 61 pairs | Declarations % [95%], 201 pairs | Input µs [95%], 201 pairs | Startup µs [95%], 201 pairs |
|---|---:|---:|---:|---:|
| x64 | +11.39 [11.04, 11.87] | +8.93 [8.69, 9.14] | -232.3 [-234.0, -230.6] | +1.6 [-0.2, 5.0] |
| ARM64 | +10.31 [9.66, 10.83] | +8.47 [8.23, 8.66] | -231.5 [-232.3, -227.8] | +1.8 [-1.0, 7.3] |

Faster input processing offsets much of the extra work on records. The
next place to measure is declaration processing on this input, splitting
matches from record construction and updates. These timings cannot
assign the difference to a specific function or to instruction emission
alone. Instrumentation changes the binary and runs separately under
varying load. For example, the repeat's instrumented ARM64 records total
changed by −0.45% [−0.66, −0.33] versus +1.34% for the unmodified seeds.
Only unmodified seed timings enter the build verdict.

## Evidence and limits

- The [runner](run.py) verifies the original report's SHA-256 and reuses
  the [original fixtures](../compiler-cost/run.py). The Oil source and
  seven tool bundles come from `1e0e261`. Four generated cases run with
  each declaration order, plus `records`. Every compiler received the
  same ordered paths and bytes. Each input digest covers file contents
  joined by LF. The [main data](raw.json) and [repeat data](records.json)
  include full Git IDs, compiler source and probe hashes, seed and
  manifest hashes, fixture and image sizes and hashes, both warmups,
  every measured sample, schedule and host information.
- The x64 compilers grew from 200,356 to 211,102 to 233,433 bytes.
  Before timing, each seed rebuilt its own revision's Linux x64 and
  ARM64 seeds exactly. The timed Oil input is always the same 265,718-byte
  source. It produces the 211,102-byte x64 and 228,616-byte ARM64
  images of `1e0e261`. This measures shared accepted syntax and default
  build latency. It says nothing about execution speed, new language
  features or optional flags.
- Preflight covered all 204 combinations of compiler, job and probe
  mode. Each reference ELF passed a layout check and matched the
  original digest. Oil builds matched the reference seeds. Other images
  passed one fixed smoke test each, natively or under QEMU AArch64 11.1.4.
  Every further image had to match the reference bytes. Neither study
  recorded a failure, retry or discarded sample.
- Linux x64 host, AMD Ryzen AI Max+ 395, logical CPU 22 sharing a core
  with CPU 6, Btrfs scratch, warm caches, no isolation or fixed frequency.
  One-minute load averages went from 8.18 to 11.44 during the full
  default pass and 4.83 to 5.01 during the focused default pass.
  The [original timer](../../language/run.py) covers a fresh process in
  an empty environment, `build FILES... -o image --target TARGET`,
  including file I/O and exit. Output verification and cleanup are outside.
- The separate probes use the same Linux monotonic clock in the parent
  and child. Startup ends at the first statement of `main`. Driver and
  input ends just before `compile`. Setup, lexing and imports end just
  before `declarations(true)`. The next interval ends after linking and
  patching. Finish includes writing four timestamps, writing the ELF and
  returning to the parent. The probe total sums phases per invocation.
- Seed 73547 shuffled 102 comparisons per round and the order inside
  each adjacent pair. Two warmups preceded 61 measured rounds, giving
  12,444 measured default builds and as many probe builds. The repeat
  used seed 73548, six comparisons and 201 rounds after two warmups.
  The [paired analysis](../regression/compare.py) takes the median of
  `100 × (after − before) / before` and separately the median difference.
  Sign-test intervals use ordered ranks 23 and 39 of 61 or 87 and 115
  of 201. The regression rule is an unrounded lower percentage bound
  strictly above 5%. Coverage assumes independent rounds with a common
  median and applies per comparison without adjustment for multiple tests.

## Reproduce offline

Run from the repository root with Python 3.11+ and local Git history for
all revisions in the original runner and `1462112`. The checker verifies
the fixtures and prints unrounded results without executing Oil. Tests
recompute the intervals and both published tables.

```sh
b=bench/agent/integrated-cost
python3 -B -m bench.agent.integrated-cost.check
python3 -B -m bench.agent.integrated-cost.check "$b/records.json"
python3 -B -m unittest bench.agent.integrated-cost.test_cost
```

For replay or measurement use Linux x64, GNU stat, an executable temporary
directory and `qemu-aarch64` on PATH or set `QEMU_AARCH64` to its path.
Replay runs the fixed preflight commands and checks the saved probe
identities. Select an available logical CPU and use a Btrfs temporary
directory to match the study. Collection creates each report exclusively.

```sh
python3 -B -m bench.agent.integrated-cost.check --replay --markdown | diff -u "$b/results.md" -
python3 -B -m bench.agent.integrated-cost.check --replay --markdown "$b/records.json" | diff -u "$b/records.md" -
d=$(mktemp -d)
python3 -B -m bench.agent.integrated-cost.run --core 22 "$d/full.json"
python3 -B -m bench.agent.integrated-cost.run --core 22 --records "$d/records.json"
python3 -B -m bench.agent.integrated-cost.check --replay "$d/full.json"
python3 -B -m bench.agent.integrated-cost.check --replay "$d/records.json"
```
