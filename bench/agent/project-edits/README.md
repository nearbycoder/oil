# Locked builds after a transitive edit

The updated [project driver](../../../bootstrap/tools/oproject/) took
less time than its parent in **227 of 240** paired first cached builds
after a change. For the 8 valid cases the paired median savings
ranged from **2.10 to 2.54 ms**. The 2 invalid signatures still failed
during checking. The paired savings on those failures were 0.94 and
1.03 ms.

A clean build remained faster than the updated first cached build by
4.10–5.24 ms in the valid cases. Warm hits paid off on Protocol, the
larger fixture. On Diamond even a warm hit cost more than a clean build.
Cold results were close. For example, the Diamond private edit's
empty-cache median rose from 15.03 to 15.23 ms. All 8 valid
empty-cache paired intervals included zero.

## Timings on Linux x64

Each arrow goes from the parent to the updated median in milliseconds.
The final column gives the median within-round change in first cached
build time, with a separate 95% [sign interval](../../gaps.py) for each
case. Negative numbers favor the updated driver.

| Project and edit | Clean | Cold | First after change | Repeat | First paired difference |
|---|---:|---:|---:|---:|---:|
| diamond/constant | 8.86 → 8.18 | 14.65 → 14.63 | 14.73 → 12.49 | 13.06 → 12.03 | -2.12 [-2.67, -1.93] |
| diamond/private | 8.65 → 8.22 | 15.03 → 15.23 | 14.86 → 12.65 | 13.15 → 12.18 | -2.13 [-3.17, -1.92] |
| diamond/signature | 8.81 → 8.27 | 14.98 → 14.86 | 14.65 → 12.49 | 13.21 → 12.15 | -2.23 [-2.54, -1.89] |
| diamond/renamed | 8.58 → 8.18 | 15.04 → 14.82 | 14.54 → 12.30 | 12.78 → 11.94 | -2.24 [-2.69, -1.86] |
| diamond/bad-signature | 6.61 → 6.39 | 10.33 → 10.40 | 10.06 → 9.13 | 10.07 → 9.15 | -0.94 [-1.20, -0.70] |
| protocol/constant | 24.47 → 23.79 | 31.60 → 30.79 | 30.58 → 28.26 | 16.69 → 15.61 | -2.12 [-2.98, -1.74] |
| protocol/private | 23.89 → 23.51 | 30.73 → 30.33 | 30.73 → 28.72 | 16.85 → 15.68 | -2.50 [-3.14, -2.03] |
| protocol/signature | 24.87 → 23.99 | 30.96 → 30.97 | 31.00 → 29.02 | 16.84 → 15.66 | -2.10 [-2.38, -1.35] |
| protocol/renamed | 24.39 → 23.94 | 31.24 → 30.79 | 30.83 → 28.58 | 16.94 → 15.52 | -2.54 [-3.78, -2.02] |
| protocol/bad-signature | 17.78 → 17.54 | 21.79 → 21.49 | 21.60 → 20.32 | 21.59 → 20.49 | -1.03 [-1.39, -0.84] |

* Clean omits `--cache-dir`. Cold starts with an empty directory.
* First after change starts with a copy of that driver's cache from the
  original application. Every changed snapshot must miss.
* Repeat copies the state after the changed request. Successful snapshots
  must hit. Invalid signatures must miss again and reproduce the diagnostic.

[Raw nanosecond samples and checked outputs](local.json) include 1,920
measurements, with 1,536 for valid edits and 384 for invalid signatures.
Two warmup rounds precede 24 measured rounds. Each job
uses all 24 permutations of the phases. The two drivers run consecutively
per phase. Each goes first three times per phase at each position.
Jobs are shuffled within rounds with seed 73547. Sample indices pair
the same round across phases and drivers. The clock includes startup,
lock verification, compilation or lookup, publication, cleanup and
output collection. Preparing inputs and caches, executing the resulting
applications and checking results are outside the timer.

This was a shared Ryzen AI Max+ 395 Linux x64 machine, pinned to logical
CPU 10, with Btrfs and warm filesystem caches. All samples are retained,
including delays up to 672 ms. Intervals are unadjusted for multiple
comparisons. These numbers describe two projects on one host. The driver
changes also reduce process launches for clean builds. The comparison
measures the combined effect of those changes.

## What was verified

[Diamond and Protocol](../project-graph/) have four packages each, with
8 and 21 modules respectively. Edits change an imported constant, a private
implementation, an exported return type or a test name, or add an argument
without updating the caller. The untimed audit also breaks the constant,
private implementation and test body separately. Across both projects,
the compiler passed 10 snapshots and rejected 8.

The [runner](run.py) reuses the [project graph harness](../project-graph/run.py)
for independently predicted locks, graphs, stdout, diagnostics and cache
payloads. Each valid build, including every warmup and measurement, must
match the direct seed's check and executable bytes, size and SHA-256.
The runner executes each x64 application and checks its output. Every
request must match the expected status, stderr and complete report.
Rejected edits must publish no output and no compilation entry. Each
version has 18 distinct build keys. The harness checks both key stability
and separation.

* In both applications the new constant preserved the check report and
  changed the executable. The return-type edit kept the executable bytes
  unchanged and still required a new check and build.
* Before refreshing the lock, each edit must fail at packaging and name
  the changed file. Renaming `test_api` to `test_renamed` must also fail
  the original full-suite baseline with the exact missing and added rows.
* The [component verifier](../../../bootstrap/tools/oproject/verify.py)
  separately traces compiler calls on Linux x64 and emulated ARM64.
  A changed build reuses the verified packager and still checks and
  compiles every resolved file. A warm hit skips both project compiler
  calls. Corrupt helpers must rebuild before use.

## Check the archive offline

From the repository root, run these checks with Python 3.11+.
They require no Git history, compiler, emulator or timing run.

```sh
python3 -B -m bench.agent.project-edits.verify
python3 -B -m unittest bench.agent.project-edits.test_edits
```

The [verifier](verify.py) reconstructs the ordered locks, expected stdout
and rejection locations from the [fixtures](../project-graph/projects.py).
It checks the archived reports, image sizes and hashes, test renames,
tool identities and sample digest against this recording. It recomputes
all medians, paired wins, ties, losses and 95% intervals independently
of the collector, then checks the table and headline results above.
For 24 rounds the [sign interval](../regression/compare.py)
uses the seventh and eighteenth sorted within-round differences.

The archive stores one audit record per snapshot and a key count per
driver. It omits individual request reports, cache keys, executable bytes,
warmup times and an execution order log. The verifier checks the schedule
reconstructed from the seed, so it can establish the planned balance
only. Use the untimed replay below to exercise the drivers and compare
actual outputs and cache behavior again.

## Replay the drivers offline

Use the checkout containing this recording and local parent object
`8c1557bdd9204c4129cd0af3ab273b0191f54178`. Both toolchains use the
parent's Linux x64 seed, packager and fixtures. The updated copy takes
only `oproject` and `cache.sh` from this checkout. The recording identifies
both scripts by SHA-256. Run from the repository root with Python 3.11+,
Git, Bash, GNU coreutils and executable temporary storage.

```sh
python3 -B -m bench.agent.project-edits.run --verify bench/agent/project-edits/local.json
work=$(mktemp -d)
python3 -B -m bench.agent.project-edits.run --collect "$work/fresh.json"
```

The first command repeats the untimed audit and verifies the recorded
inputs, observations, sample digest and statistics. Only fresh timing
with `--collect` needs CPU 10. To repeat
the separate two-host verification, set `QEMU_AARCH64` to a local emulator
on Linux x64 and run `bootstrap/tools/oproject/verify.sh`.
