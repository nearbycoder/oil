# Cost of the Oil compiler changes from 048f3c5 to 1e0e261

On Linux x64, building seven Oil tools took **3.04–3.84% longer** across
the x64 and ARM64 targets. Rebuilding the compiler took **3.06% longer for
x64** and **2.67% longer for ARM64**. All 34 paired 95% intervals were
above zero. Nine cleared the [regression checker's](../regression/) 5%
allowance, all on generated programs. The newer compiler took longer in
2,017 of 2,074 pairs, with 57 wins and no ties.

**All 34 executable images matched byte for byte.** The 200,356-byte
and 211,102-byte x64 compilers are themselves different programs. Both
compiled the same 265,718-byte Oil source from `1e0e261` to that revision's
exact x64 and ARM64 seeds. There were no failed builds, image mismatches
or smoke test failures. These are build costs on one shared machine.
They say nothing about the speed of running the generated code.

## Default builds

For each target the table gives both median times in milliseconds and
the paired percentage change with its 95% interval. **Bold** means the unrounded
lower bound exceeds 5%. For example, the x64 fanout lower bound is
4.99973%, which rounds to 5.00%. Fourteen median changes exceeded 5%.

| Source | x64 ms | Change in % [95% interval] | ARM64 ms | Change in % [95% interval] |
|---|---:|---:|---:|---:|
| `oil` | 5.785 → 5.959 | +3.06 [2.46, 3.42] | 5.673 → 5.840 | +2.67 [2.33, 2.97] |
| `ogrep` | 10.247 → 10.620 | +3.39 [3.19, 3.76] | 10.176 → 10.514 | +3.15 [2.75, 3.60] |
| `ofd` | 5.977 → 6.220 | +3.73 [3.37, 4.03] | 5.808 → 6.023 | +3.34 [3.10, 3.78] |
| `odu` | 3.134 → 3.249 | +3.84 [3.56, 4.47] | 3.059 → 3.163 | +3.04 [2.47, 3.33] |
| `ojq` | 12.620 → 13.104 | +3.71 [3.36, 3.98] | 12.448 → 12.814 | +3.35 [2.92, 3.77] |
| `oawk` | 7.036 → 7.304 | +3.76 [3.58, 3.96] | 6.894 → 7.176 | +3.56 [3.38, 4.02] |
| `ofmt` | 1.233 → 1.264 | +3.10 [2.48, 3.37] | 1.209 → 1.248 | +3.43 [2.37, 4.00] |
| `oindex` | 2.764 → 2.879 | +3.73 [3.09, 4.36] | 2.737 → 2.841 | +3.75 [3.24, 4.32] |
| `many_functions` | 4.396 → 4.702 | **+6.46 [6.12, 6.91]** | 4.510 → 4.775 | **+6.15 [5.67, 6.56]** |
| `many_functions-forward` | 4.997 → 5.283 | **+6.60 [5.91, 7.08]** | 5.098 → 5.387 | **+5.73 [5.28, 6.19]** |
| `fanout` | 4.592 → 4.842 | +5.51 [5.00, 6.34] | 4.581 → 4.840 | +5.14 [4.67, 5.48] |
| `fanout-forward` | 4.964 → 5.263 | **+5.57 [5.05, 5.89]** | 4.960 → 5.185 | +5.08 [4.57, 5.34] |
| `deep_chain` | 3.980 → 4.157 | **+5.90 [5.31, 6.38]** | 4.073 → 4.214 | +3.42 [3.03, 4.64] |
| `deep_chain-forward` | 4.289 → 4.517 | +5.34 [4.84, 5.83] | 4.316 → 4.509 | +4.29 [3.79, 4.70] |
| `repeated_files` | 3.996 → 4.270 | **+5.85 [5.28, 6.35]** | 4.085 → 4.234 | +4.86 [4.00, 5.56] |
| `repeated_files-forward` | 4.265 → 4.471 | +4.95 [4.54, 5.23] | 4.278 → 4.491 | +5.01 [4.37, 5.56] |
| `records` | 3.745 → 3.974 | **+6.64 [6.14, 7.15]** | 3.638 → 3.863 | **+6.09 [5.74, 6.33]** |

The four [generated workloads](../../language/workloads.py) include
callees first and callers first (`-forward`). The additional `records`
case has 1,024 functions matching a two-variant enum, updating or
constructing records with `u8` and `u16` fields. Both endpoint compilers
already support record updates and narrow integers. The study measures
the cost on shared syntax. It does not time the new guarded arms, generic
record syntax or module constants against a compiler that cannot parse
them.

## Which changes to profile

Each row below compares two consecutive Linux x64 seeds on the same five
x64 inputs. The final step leaves `--map` off. Values are paired percentage
changes with 95% intervals. These are separate pairs in the same shuffled
rounds. Their medians need not add up to the endpoint comparison.

| Change | Oil | ojq | Many functions | Fanout | Records |
|---|---:|---:|---:|---:|---:|
| `048f3c5` → `bd2505a` Call recovery | +1.17 [0.67, 1.59] | +1.33 [0.76, 1.86] | +0.69 [0.30, 1.07] | +1.50 [1.19, 1.86] | +4.90 [4.39, 5.39] |
| `bd2505a` → `6ffb722` Guarded arms | +1.50 [1.06, 1.86] | +1.32 [0.86, 1.64] | -0.93 [-1.30, -0.58] | +2.29 [1.81, 2.61] | -1.59 [-2.30, -1.21] |
| `6ffb722` → `5a3682a` Generic records | -0.66 [-0.91, -0.43] | -0.25 [-0.51, 0.16] | +2.65 [2.11, 3.29] | +1.30 [0.74, 1.89] | +1.66 [1.45, 2.32] |
| `5a3682a` → `a2fec08` Constants | +2.06 [1.76, 2.28] | +1.50 [1.13, 1.95] | +16.96 [16.22, 17.70] | +5.28 [4.88, 5.95] | +5.61 [5.10, 5.97] |
| `a2fec08` → `1e0e261` Map support | -0.91 [-1.11, -0.66] | -0.64 [-0.98, -0.13] | -11.10 [-11.80, -10.72] | -4.57 [-5.13, -3.77] | -3.08 [-3.62, -2.76] |

1. **Start with many short functions.** The constants step added 0.750 ms
   here, then the map-support step recovered 0.587 ms even with mapping
   disabled. Profile `header`, `discover_header`, `bind` and `simple` in
   [the compiler](../../../bootstrap/oil.oil). With no constants,
   `find_constant` returns early, but call sites still perform checks and
   prepare diagnostic offsets. Test guarding those calls at the caller
   when the table is empty. Compare instructions, cycles and branch misses
   for all three seeds on the same input. The large reversal also warrants
   checking code layout before attributing the spike to lookup work.
2. **Separate successful calls from error handling.** The recovery step
   cost 4.90% on records and 1.50% on fanout, despite zero diagnostics.
   Count hits on the indexed argument path in `argument` and
   `function_argument`. Compare scalar and record calls at fixed counts
   and profile the recovery predicate with and without `--all` in a
   separate check study. Even the guarded-arm step moved fanout, which
   has no matches. A commit difference alone cannot identify a hot function.

## Opting into source maps

These five comparisons use **only 1e0e261**, targeting x64. Each pairs a
normal build with the same command plus `--map image.map`. The extra file
is part of the measured work. None of these pairs enter the 34 default
comparisons above.

| Source | Plain → mapped ms | Paired extra ms [95% interval] | Change in % [95% interval] | Functions | Mapped writes |
|---|---:|---:|---:|---:|---:|
| `oil` | 5.905 → 6.819 | 0.958 [0.928, 0.998] | +16.16 [15.55, 16.64] | 290 | 1,174 |
| `ojq` | 12.995 → 15.140 | 2.085 [2.008, 2.138] | +15.91 [15.43, 16.50] | 632 | 2,584 |
| `many_functions` | 4.595 → 22.111 | 17.544 [17.275, 17.889] | +385.50 [381.47, 389.99] | 8,193 | 32,786 |
| `fanout` | 4.719 → 9.419 | 4.691 [4.625, 4.766] | +99.18 [97.48, 100.73] | 2,049 | 8,210 |
| `records` | 3.908 → 6.363 | 2.453 [2.403, 2.497] | +62.79 [61.65, 64.11] | 1,025 | 4,114 |

**Try buffering the per-function map records first.** In a separate
[untimed run](writes.json), each plain build made one write. For these
explicit file lists, the mapped count was exactly
`11 + 3 × files + 4 × functions`. The [counter probe](writes.py) reads
`syscw` and `wchar` from the exited child's Linux procfs entry before
reaping it, checks the output hashes and accounts for every written byte.
In `write_map`, three `map_word` calls and a name write per function
explain the scaling. The 338,718-byte map for 8,193 functions required
32,785 extra writes. Test batching these records into bounded chunks,
holding the map and executable bytes fixed. Recheck the write counts and
timings separately. The timer also covers image hashing, statement
tracking, newline bits and file creation, so these data do not isolate
the time spent in syscalls.

## Evidence and limits

- The [runner](run.py) uses the [regression harness](../regression/compare.py)
  for generated inputs, schedule validation, paired changes and intervals,
  with a local matrix of Oil programs. It reads the six pinned revisions
  from local Git and checks the seed manifests. All application source
  files come from `1e0e261`. The [raw report](raw.json) records the ordered
  paths, length and SHA-256 of each input joined with LF, every compiler
  identity, output and map digests, schedule, warmups, samples and failures.
  Tool paths are relative to `bootstrap/`. The command for each target is
  `build FILES... -o image --target TARGET` except for the mapped side.
- All compiler processes ran natively on Linux x64, logical CPU 18 on an
  AMD Ryzen AI Max+ 395, sharing a physical core with CPU 2. Scratch files
  were on Btrfs. There was no CPU isolation, fixed frequency or cache flush.
  The [build timer](../../language/run.py) uses `perf_counter_ns` around a
  fresh process with an empty environment, including startup, file I/O
  and exit. It excludes image reads by the harness, validation and cleanup.
- Before the rounds, 93 distinct build commands had to pass. For each
  source and target, the first ELF underwent an architecture check and a
  smoke test or comparison to the pinned compiler seed. The generated
  programs and tools ran natively or under QEMU AArch64 11.1.4 with fixed
  expected status, stdout and stderr. Every subsequent image had to match
  the reference bytes exactly. Maps also had to repeat byte for byte after
  a header and image fingerprint check. Tool coverage is limited to one
  smoke input per image.
- Seed 73547 shuffled all 64 comparisons and the first side within each
  adjacent pair every round. Two warmup rounds preceded 61 measured
  rounds, giving 7,808 measured builds. All samples remain, including a
  44.702 ms mapped records build in measured round 40. No failures were
  retried or samples dropped. Splitting by which compiler ran first still
  gave positive medians for all 34 endpoints. For example, ARM64
  `ofmt` was 1.31% slower when the older compiler ran first and 4.59%
  slower when the newer compiler ran first.
- Within round, the change is `after − before`, or
  `100 × (after − before) / before`. The two-sided sign-test intervals
  use the 23rd and 39th ordered values of 61. Coverage assumes independent
  rounds with a common median and is per comparison. Other host activity,
  order effects and multiple comparisons limit interpretation. In
  particular, repeat measurements near the 5% margin before acting on a
  borderline classification.

## Reproduce locally

Use Python 3.11+ from the repository root with local Git history containing
the pinned objects. The first commands check the saved run and recompute
all unrounded changes, intervals, wins, losses, ties and statuses. They do
not run any Oil binaries or collect new timings. A successful check means
the evidence is consistent. Look at `endpoint_regressions` for slowdowns.

```sh
python3 -B -m bench.agent.compiler-cost.check
python3 -B -m unittest bench.agent.compiler-cost.test_cost bench.agent.regression.test_compare
```

For replay and timing, use Linux x64, an executable temporary directory,
GNU stat and `qemu-aarch64` on PATH or set `QEMU_AARCH64` to its local
path. Replay builds only the fixed commands, never commands from the
report. It verifies the recorded outputs and maps without another timing
study. The write probe requires readable Linux procfs I/O counters.

```sh
python3 -B -m bench.agent.compiler-cost.check --replay
taskset -c 18 python3 -B -m bench.agent.compiler-cost.writes
```

Time a new study separately on an available CPU. Set `TMPDIR` to an
executable Btrfs directory to match the filesystem. The runner creates
the report exclusively and stops on a failed build, preserving completed
samples and the failure. It never updates earlier studies.

```sh
d=$(mktemp -d)
python3 -B -m bench.agent.compiler-cost.run --core 18 "$d/run.json"
python3 -B -m bench.agent.compiler-cost.check "$d/run.json" --replay
```
