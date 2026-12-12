# Import loading in the Linux Oil compiler

At the 2,048-file limit, median `check --json` time fell **11.27%** on
a wide graph and **9.51%** on a deep chain. With 12,384 edges sharing
225 files, it fell **37.30%**. The three real programs with imports
took **3.13% to 5.19%** less time to check.

The candidate finished first in 792 of 837 pairs across the 27 jobs
with imports. All 27 had a 95% interval below zero for the median
paired difference. These are end-to-end times for a fresh compiler
process with warm filesystem caches. They include startup, I/O, checking
and code generation. No parser phase was timed in isolation.

## Paired checks

Medians are in milliseconds. Change is 100 × (candidate / seed − 1)
using the unrounded medians. Each pair came from one shuffled round.
The last column gives the median of candidate minus seed times and its
[sign-test interval](../../gaps.py), in microseconds. Intervals apply
to individual jobs without adjustment for multiple comparisons.

| Input | Seed ms | Candidate ms | Change | Wins/losses | Paired µs [95% interval] |
|---|---:|---:|---:|---:|---:|
| Wide | 6.3526 | 5.6366 | -11.27% | 28/3 | -749.6 [-957.7, -530.0] |
| Deep | 6.8566 | 6.2042 | -9.51% | 25/6 | -563.1 [-1005.3, -119.3] |
| Shared | 14.0286 | 8.7954 | -37.30% | 31/0 | -5181.6 [-5281.5, -5138.4] |
| Longer directory | 12.6205 | 6.6145 | -47.59% | 31/0 | -5809.0 [-6453.6, -5666.5] |
| Explicit | 8.4914 | 6.5003 | -23.45% | 31/0 | -2071.7 [-2628.9, -1802.8] |
| Larger bodies | 19.0530 | 16.7457 | -12.11% | 31/0 | -2349.7 [-2415.6, -2176.8] |
| Frame router | 0.4105 | 0.3974 | -3.20% | 28/3 | -16.0 [-25.1, -13.9] |
| Builtin profile | 0.5965 | 0.5778 | -3.13% | 23/8 | -15.2 [-24.3, -4.5] |
| odescribe | 1.1889 | 1.1272 | -5.19% | 28/3 | -56.6 [-67.1, -47.9] |
| Flat control | 2.0812 | 2.0774 | -0.18% | 17/14 | -2.8 [-22.2, +10.9] |
| Oil control | 5.8952 | 5.8509 | -0.75% | 27/4 | -39.6 [-52.6, -23.6] |

## Paired builds

Both targets were built by x64 compilers. The ARM64 column measures
cross-compilation. [Raw samples](raw.json) include all intervals and
losses for the builds as well.

| Input | x64 ms | Change | ARM64 ms | Change |
|---|---:|---:|---:|---:|
| Wide | 6.1500 → 5.4845 | -10.82% | 6.3323 → 5.5247 | -12.75% |
| Deep | 6.8623 → 6.0301 | -12.13% | 6.7343 → 6.0711 | -9.85% |
| Shared | 14.0615 → 8.8106 | -37.34% | 13.8128 → 8.6128 | -37.65% |
| Longer directory | 12.9948 → 6.7476 | -48.07% | 12.9479 → 6.5819 | -49.17% |
| Explicit | 8.3197 → 6.3881 | -23.22% | 7.9276 → 6.3199 | -20.28% |
| Larger bodies | 19.0750 → 16.8490 | -11.67% | 18.4881 → 16.3461 | -11.59% |
| Frame router | 0.4307 → 0.4154 | -3.54% | 0.4203 → 0.4018 | -4.40% |
| Builtin profile | 0.6121 → 0.5965 | -2.53% | 0.6057 → 0.5885 | -2.84% |
| odescribe | 1.1787 → 1.1148 | -5.43% | 1.1465 → 1.0884 | -5.06% |
| Flat control | 2.0752 → 2.0641 | -0.53% | 2.0584 → 2.0599 | +0.07% |
| Oil control | 5.8972 → 5.8494 | -0.81% | 5.7954 → 5.7587 | -0.63% |

The flat control contains the wide program's declarations in the same
order. Its three intervals include zero. Its ARM64 build had the only
higher candidate median, up 0.07%. The other control is the original
single-file Oil compiler. Neither control loads imports, so timing
differences there cannot be attributed to faster graph traversal.

## Inputs and implementation

- Wide imports 2,047 leaves in a single directory and prints every
  result. The longer directory case moves those files under
  `analytics/reports/finance/quarterly/regional/exports/generated/`.
  Explicit lists all the leaves on the command line before the importer.
  Those three layouts and the flat control emit identical images per target.
- Deep imports one sibling per level and calls through all 2,047 dependencies
  in order. Wide and deep each have 38,905 source tokens.
- Shared runs 96 reports, each of which imports and calls the same 128
  functions. The larger bodies case calls 4,096 arithmetic functions across 64
  imports with a leading constant and 192,723 source tokens.
- The frame router, Linux builtin profile, odescribe and compiler control
  use unmodified sources from `1e62d99e`. The timed inputs stay fixed
  across both compilers.

The [loader](../../../bootstrap/oil.oil) hashes the directory once per
explicit input, keeping its hash in the root's unused name length slot.
Sibling lookups extend that hash from source bytes. Within one root
they compare full module names. Across roots they still compare entire
paths byte for byte. A hit ends the bucket walk. New dependencies copy
the directory from argv in bulk and retain one path snapshot per file.
The general comparison across roots can still rescan long argv strings.

Each depth-first step consumes three tokens or finishes a file. Even counting
the whole token table, this bounds traversal by 349,525 directives plus
2,048 file completions, below the old 352,256-step budget. Each root
now stops as soon as it finishes. Delimiter checks use the source
position already in the token. Prefix grouping leaves the suffix after
the last prefix in place. Import order, stack storage and the separate
validation of a previously copied explicit fragment are unchanged.

## Verification and replay

The [runner](run.py) uses the local Git objects for the two Linux seeds
and baseline source at `1e62d99e` and the candidate compiler source blob
`bf8224948076377a8e2be913a96cf67a56e94273`. It checks the seed manifest
and requires all four compilers to reproduce both versions for both
targets with `--strict-borrows --must-use`. The candidate compiler images
grew by 1,044 bytes on x64 and 1,292 bytes on ARM64. Seeds are unchanged.

The runner compares check reports in ordinary, detailed and all-errors
JSON modes on each host. Mapped images and maps must match byte for byte
across versions and hosts for each target. Unmapped builds on x64 must
give the same image. All generated programs run with expected output
on x64 and under QEMU ARM64. It also checks two same-name modules in
one hash bucket, a legal explicit split and nine rejections.
Those include a closed effects list without a body at byte 44 in all
three input orders, mixed delimiters, 70,000 and 70,001 open delimiters,
a 2,049th file and a 4,096-byte path after a successful 4,095-byte path.
Rejected builds must produce neither an image nor a map.

The recorded run used logical CPU 12 of a shared AMD Ryzen AI Max+ 395
Linux x64 machine with Btrfs. Each of 33 jobs had two warmup pairs and
31 measured pairs. Python's random generator, seeded with 73547, shuffled
job order and then compiler order within each pair. Each timed process
ran in an empty environment. The timer stops after collecting the process
output. The runner then compares every report or image, including warmups,
and deletes any generated executable before the next build.

From the repository root use Linux x64, Python 3.11+, Git, GNU stat and
a local ARM64 user-mode emulator. Set `LD_LIBRARY_PATH` if needed for
the emulator. Replay regenerates the inputs and outputs and recalculates
the statistics. Set `TMPDIR` to a directory on the filesystem to measure.

```sh
export QEMU_AARCH64=/absolute/path/to/qemu-aarch64
python3 -B -m bench.agent.import-cost.run --verify bench/agent/import-cost/raw.json
TMPDIR="$PWD" python3 -B -m bench.agent.import-cost.run --core 12 > /tmp/oil-import.json
bootstrap/tests/imports/verify.sh
bootstrap/tests/module-graph/verify.sh
bootstrap/tests/layout/verify.sh -v
```
