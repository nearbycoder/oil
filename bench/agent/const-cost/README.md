# Native Oil compiler latency

On a Linux x64 host, the median time to build the Oil compiler for x64
fell from **7.363 to 6.153 ms** between `69248b7` and `d814013`, a
**16.43% reduction**. Replacing only the input reader cut 7.44% from
the baseline. The remaining changes together cut another 9.70% from the
reader-only median. The full change reduced x64 build time by **19.37%
for ojq** and **18.84% for oawk**.

The [recorded run](local.json) contains 31 shuffled rounds per job after
two warmups. All three compilers ran on logical CPU 20 of the same shared
AMD Ryzen AI Max+ 395 machine with Btrfs. ARM64 builds measure cross-compilation
from x64. Each sample includes starting a fresh compiler process, reading
warm-cache inputs, checking or building, and collecting its output.

## Paired results and losses

Each row compares 27 jobs × 31 rounds. A win means the first compiler
finished sooner than the second in that job and round. No samples tied.

| Comparison | Wins | Losses | Jobs with 95% interval below zero | Jobs with interval including zero |
|---|---:|---:|---:|---:|
| Reader vs baseline | 787 | 50 | 27 | 0 |
| Final vs baseline | 821 | 16 | 27 | 0 |
| Final vs reader | 803 | 34 | 26 | 1 |

The frame router accounted for 15 of the final compiler's 16 losses
against baseline. The other was one ARM64 build of ojq. Against the
reader alone, the only slower job median was the frame router check,
up **0.57%** from 0.535294 to 0.538364 ms. Its 16 wins and 15 losses
gave a median paired difference of −0.88 µs with a 95% interval of
[−22.70, +21.16] µs. The data leave the direction of that change open.

The [sign-test intervals](../../gaps.py) apply to the median of within-round
time differences for each job, without correction for multiple comparisons.
The tables below use the separate compiler medians in milliseconds.
A reduction is 100 × (1 − new median / reference median), calculated
before rounding. Reader and final reductions use the original compiler
as the reference. Extra reduction uses the reader-only compiler.

### Linux x64 builds

| Input | Baseline ms | Reader ms | Final ms | Reader reduction | Final reduction | Extra reduction |
|---|---:|---:|---:|---:|---:|---:|
| Oil compiler | 7.363 | 6.815 | 6.153 | 7.44% | 16.43% | 9.70% |
| ojq | 14.847 | 13.545 | 11.971 | 8.77% | 19.37% | 11.62% |
| oawk | 8.346 | 7.752 | 6.774 | 7.12% | 18.84% | 12.62% |
| Frame router | 0.566 | 0.551 | 0.541 | 2.79% | 4.49% | 1.74% |
| Plain integers | 5.820 | 5.577 | 4.884 | 4.18% | 16.08% | 12.42% |
| Named constants | 6.056 | 5.967 | 5.001 | 1.47% | 17.41% | 16.18% |
| 64 live locals | 3.514 | 3.327 | 2.856 | 5.31% | 18.72% | 14.17% |
| Forward calls | 6.001 | 5.626 | 4.797 | 6.24% | 20.05% | 14.73% |
| Mixed features | 7.596 | 7.153 | 6.294 | 5.83% | 17.14% | 12.01% |

### Linux ARM64 builds

| Input | Baseline ms | Reader ms | Final ms | Reader reduction | Final reduction | Extra reduction |
|---|---:|---:|---:|---:|---:|---:|
| Oil compiler | 7.192 | 6.645 | 5.962 | 7.61% | 17.11% | 10.28% |
| ojq | 14.538 | 13.399 | 11.923 | 7.84% | 17.99% | 11.02% |
| oawk | 8.024 | 7.436 | 6.591 | 7.33% | 17.87% | 11.37% |
| Frame router | 0.559 | 0.546 | 0.534 | 2.30% | 4.46% | 2.21% |
| Plain integers | 5.712 | 5.457 | 4.798 | 4.48% | 16.01% | 12.08% |
| Named constants | 6.028 | 5.771 | 4.888 | 4.27% | 18.91% | 15.30% |
| 64 live locals | 3.419 | 3.294 | 2.803 | 3.66% | 18.04% | 14.92% |
| Forward calls | 6.005 | 5.617 | 4.845 | 6.47% | 19.33% | 13.74% |
| Mixed features | 7.438 | 7.022 | 6.101 | 5.59% | 17.98% | 13.12% |

### JSON checks

| Input | Baseline ms | Reader ms | Final ms | Reader reduction | Final reduction | Extra reduction |
|---|---:|---:|---:|---:|---:|---:|
| Oil compiler | 7.484 | 6.866 | 6.126 | 8.25% | 18.15% | 10.79% |
| ojq | 15.017 | 13.816 | 12.403 | 8.00% | 17.41% | 10.23% |
| oawk | 8.333 | 7.691 | 6.894 | 7.70% | 17.27% | 10.36% |
| Frame router | 0.549 | 0.535 | 0.538 | 2.50% | 1.95% | **-0.57%** |
| Plain integers | 5.808 | 5.587 | 4.912 | 3.80% | 15.43% | 12.08% |
| Named constants | 6.106 | 5.859 | 4.991 | 4.05% | 18.26% | 14.81% |
| 64 live locals | 3.493 | 3.312 | 2.839 | 5.21% | 18.73% | 14.27% |
| Forward calls | 5.905 | 5.558 | 4.765 | 5.87% | 19.31% | 14.27% |
| Mixed features | 7.654 | 7.234 | 6.289 | 5.49% | 17.83% | 13.06% |

## What changed

The [runner](run.py) builds three compilers from local Git objects with
the x64 seed from `69248b72a146247eec351decb217fc2c362a4916`.

* **Baseline** uses the compiler source from that same commit.
* **Reader** replaces just `read_input` with the version from
  `d8140132142af9d7ca63e51c90e4b83d3ed6fc7a`. It searches each returned
  input span for NUL using `packed_find`, handles short reads and probes
  one byte beyond the source limit.
* **Final** uses the complete compiler from `d814013`. It skips hashing
  absent constant initials, reuses verified operands for instruction
  selection and range proofs, reads call metadata once and bypasses
  indexed argument parsing for scalar calls. The reader comparison
  measures the combined effect of the remaining changes.

All timed jobs use identical baseline sources across the three compilers.
The Oil input is 289,063 bytes. The frame router includes its imported
protocol. Two generated cases spell the same 1,250 functions using
plain integers or named constants. Another reads one constant 5,800
times with 64 live locals sharing its initial. The forward case puts
the caller ahead of 2,048 callees. The mixed case uses 768 forward
calls with guarded enum matches, generic records, updates, `u8` and
options.

The runner shuffles jobs and then compiler order in each job using a
single random generator seeded with 73547. It runs `check --json` or
`build` with an explicit target in an empty environment. Each build
starts with no output file. Outside the timer the runner checks every
report or ELF image byte for byte, including warmups, then removes the
image. These timings measure compiler latency. They give no estimate
of program execution speed.

## Verification

All three x64 compilers reproduced themselves via stdin. The runner
checked both revisions' Linux seeds against their manifests. Each
compiler rebuilt both original and updated compiler sources to the
corresponding x64 and ARM64 seeds. The updated Linux compiler binaries
grew by 1,380 bytes on x64 and 1,452 bytes on ARM64.

Both timing and replay compare the three compilers' JSON reports in
ordinary, `--detail` and `--all` modes, mapped and unmapped builds,
source maps and rejected builds. The runner checks that rejected builds
leave no image or map. The plain and named cases emitted identical
programs. All five generated programs produced their expected output
on x64 and under QEMU ARM64 outside the timer.

The corpus comparison covered 55 accepted and 293 rejected programs
plus two `--strict-borrows` checks. These include callbacks, field
guards, nested options and slice aliases. Nine additional rejection
checks include a NUL at a page boundary. The [raw data](local.json)
store the samples, report and image hashes, failure diagnostics and
a digest of the corpus comparisons. Replay checks these and recomputes
all timing summaries.

## Reproduce offline

Run from the repository root with Linux x64, Python 3.12 or newer,
Git, GNU stat and both pinned revisions available locally. Set
`QEMU_AARCH64` to a local emulator to repeat ARM64 execution. Choose
another available CPU with `--core` if necessary. The runner uses the
system temporary directory and honors `TMPDIR`.

```sh
python3 -B -m bench.agent.const-cost.run --verify bench/agent/const-cost/local.json
python3 -B -m bench.agent.const-cost.run --core 20 > /tmp/oil-const-cost.json
```
