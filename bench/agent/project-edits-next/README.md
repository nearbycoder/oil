# One hash for a cached build key

The first cached build after a valid edit was faster in **565 of 768**
pairs. The median saving per case ranged from **0.62 to 0.80 ms**.
Invalid edits still failed at the compiler check, with faster rejection
in **640 of 768** pairs. Across all 1,536 first requests the median
paired saving was **0.74 ms**. Each case favored the change in both
pair orders by median time.

## Linux x64 results

Arrows show base and updated medians in milliseconds. The last two
columns compare first requests after the edit, paired by round. The
difference is updated minus base, with a 95% [sign interval](../../gaps.py)
for each case. Wins count faster updated requests out of 96. A repeat
of an invalid edit is another rejection.

| Project and edit | Clean | Cold | First after edit | Repeat | Paired difference | Wins |
|---|---:|---:|---:|---:|---:|---:|
| diamond/constant | 8.91 → 8.98 | 16.77 → 17.04 | 14.31 → 13.78 | 13.34 → 13.13 | -0.76 [-1.00, -0.52] | 71 |
| diamond/private | 8.90 → 9.18 | 16.81 → 17.07 | 14.52 → 13.74 | 13.69 → 12.70 | -0.72 [-0.92, -0.41] | 68 |
| diamond/signature | 9.10 → 9.31 | 16.51 → 16.78 | 14.45 → 13.38 | 13.63 → 12.94 | -0.78 [-1.05, -0.57] | 76 |
| diamond/renamed | 9.24 → 9.27 | 16.75 → 16.77 | 14.12 → 13.87 | 13.88 → 12.69 | -0.64 [-1.10, -0.49] | 70 |
| diamond/bad-signature | 6.92 → 7.00 | 11.43 → 11.45 | 10.24 → 9.37 | 10.09 → 9.41 | -0.84 [-1.00, -0.64] | 83 |
| diamond/bad-constant | 7.01 → 6.96 | 11.51 → 11.37 | 10.46 → 9.80 | 10.31 → 9.37 | -0.75 [-0.90, -0.58] | 82 |
| diamond/bad-private | 6.90 → 7.05 | 11.17 → 11.33 | 10.27 → 9.29 | 10.16 → 9.43 | -0.85 [-1.04, -0.67] | 84 |
| diamond/bad-test | 6.91 → 6.88 | 11.16 → 11.20 | 10.03 → 9.45 | 10.14 → 9.60 | -0.63 [-0.82, -0.47] | 78 |
| protocol/constant | 25.04 → 25.20 | 32.95 → 33.10 | 30.57 → 29.61 | 17.71 → 16.83 | -0.80 [-1.00, -0.51] | 73 |
| protocol/private | 24.97 → 24.98 | 34.49 → 34.13 | 31.22 → 30.93 | 17.78 → 16.93 | -0.72 [-1.01, -0.37] | 70 |
| protocol/signature | 25.06 → 25.13 | 33.63 → 33.49 | 31.10 → 30.67 | 17.45 → 16.89 | -0.79 [-0.95, -0.54] | 70 |
| protocol/renamed | 24.90 → 25.49 | 33.79 → 33.56 | 30.96 → 30.18 | 17.50 → 16.68 | -0.62 [-0.99, -0.20] | 67 |
| protocol/bad-signature | 18.19 → 18.41 | 22.96 → 22.93 | 22.10 → 21.14 | 21.80 → 21.00 | -0.57 [-0.83, -0.42] | 74 |
| protocol/bad-constant | 14.92 → 15.01 | 19.57 → 19.57 | 18.62 → 18.21 | 18.43 → 17.56 | -0.59 [-0.81, -0.43] | 76 |
| protocol/bad-private | 14.43 → 14.77 | 19.15 → 19.23 | 18.41 → 17.33 | 18.22 → 17.76 | -0.79 [-0.91, -0.62] | 84 |
| protocol/bad-test | 18.72 → 18.64 | 23.67 → 23.50 | 22.30 → 21.53 | 22.09 → 21.52 | -0.83 [-0.98, -0.64] | 79 |

All 16 first-request intervals and all 16 repeat intervals favored the
change. All cold intervals included zero. A clean build remained faster
than the first cached request by 4.17–4.81 ms in the valid cases. A
successful warm hit beat a clean build on Protocol, the larger project.
Diamond's clean builds remained faster than hits.

Three clean Protocol cases measured slower with intervals above zero.
The paired increases were 0.20 ms for signature, 0.31 ms for renamed
and 0.09 ms for bad-signature. Both sides use identical clean driver,
seed and packager bytes and skip loading `cache.sh`. This control shows
variation even without an executed code change. These results come from
one shared Ryzen AI Max+ 395 host with Btrfs. The largest retained delay
was 346 ms. Intervals are unadjusted for multiple comparisons.

## What changed

Only [the build key](../../../bootstrap/tools/oproject/cache.sh) changed
relative to `558679fc5c85dd555aae68dca145efaba0189108`. After successful
packaging the driver appends text to the private snapshot and hashes
that file through standard input. With a verified helper this removes
one SHA-256 process. On an empty cache the parent hashed the snapshot
and helper inputs in the same call. Both drivers still need two calls
to produce a key in that case.

The [process trace test](test_edits.py) counts actual `sha256sum`
invocations outside timing. Counts include helper verification, cache
body verification on hits and artifact hashing on success.

| Locked request | Base | Updated |
|---|---:|---:|
| Clean build | 1 | 1 |
| Cold build | 3 | 3 |
| First build after edit | 4 | 3 |
| Warm build | 5 | 4 |
| Rejected edit with verified helper | 3 | 2 |

### Input boundaries and trust

* The driver runs `opack snapshot-locked DIRECTORY --manifest-digest`
  or, in unlocked mode, `opack snapshot DIRECTORY --manifest-digest`.
  The stream starts with the lowercase manifest SHA-256, two spaces,
  `Oil.pack` and LF. Each ordered path and its original source end with
  NUL. A final empty path ends the snapshot. Paths are nonempty and
  sources can be empty. Neither can contain NUL.
* The suffix starts with `oproject-v1`, host, target, `true` or `false`
  for lock policy, each enabled flag in canonical order (`--must-use`,
  `--strict-borrows`) and `build`, each followed by LF. The complete
  helper stamp follows, including its final LF. Unpacking stops at the
  empty path. No suffix byte can terminate
  a truncated field. An append or hash error stops lookup. Check, test
  and standalone runner keys retain their existing input formats.
* The driver computes the stamp from the host and the hashes of the
  pinned compiler, private executable packager, both driver scripts,
  packager build script, ASCII and SHA-256 libraries and all four
  packager sources. A separate seed resolved through a symlinked
  packager is included too. A reused helper must match those values
  before execution. A missing, damaged or non-executable helper causes
  a fresh build and recomputation. Symlinks in helper slots are errors.
* A helper hit still requires packaging and full lock verification in
  locked mode. A new snapshot still goes through the compiler check.
  A project hit requires the digest of the private entry body and key
  to match. As before, use a stable toolchain and trusted local storage.
  The cache directory must be owned by the current user with mode 0700.
  Anyone able to replace both bytes and digests could supply code.

## Experiment

The [runner](run.py) reuses the [earlier study](../project-edits/) and
[project graph fixtures](../project-graph/) without modifying them. Each
four-package project has four valid edits and four compiler rejections.
The cases change an imported constant, private implementation, exported
signature or test. The valid test edit renames a test. The invalid one
breaks its return type.

Each pair uses one locked input and separate caches. Clean omits
`--cache-dir`. Cold starts empty. Changed starts with a copy of the
original project's populated cache and must miss. Warm copies the state
after the changed request. Successful repeats must hit. Rejections must
miss again. Preparing the starting cache and refreshing the lock happen
outside the timer. Each measurement covers process startup through driver
exit, including packaging, publication, cleanup and collecting the report.

The [raw recording](local.json) contains 12,288 nanosecond measurements
on Linux x64 pinned to logical CPU 14. Four shuffled blocks each start
with two discarded warmups and use all 24 phase orders for every case.
At each position in each block, each driver goes first three times per
phase. Both drivers run consecutively within a pair. Sample indices
identify the same round across jobs, versions and phases. All measured
rounds are retained. The recording includes the input revision, seed,
packager and script digests, schedule digest, checked outputs, medians,
paired differences and a breakdown by which driver went first.

Each invocation checks exit status, empty stderr and the full report.
Every successful build must match the direct seed's executable bytes,
length, SHA-256 and check report, run on x64 and produce the predicted
stdout. The harness verifies the cache payload and key identity. Each
compiler rejection must return status 2, match the expected diagnostic,
leave no executable and store no failed compilation. The untimed audit
also compares all populated cache bytes after rejection, checks that
a cold rejection stores no helper, exercises stale locks and verifies
that a renamed test fails the original full-suite baseline.

## Reproduce offline

Run from the repository root with the local base Git object, Python 3.11+,
Bash, GNU coreutils and an executable temporary filesystem. Only collection
requires CPU 14. Replay rebuilds the fixtures, repeats the correctness
audit and recomputes the saved statistics.

```sh
python3 -B -m unittest bench.agent.project-edits-next.test_edits
python3 -B -m bench.agent.project-edits-next.run --verify bench/agent/project-edits-next/local.json
work=$(mktemp -d)
python3 -B -m bench.agent.project-edits-next.run --collect "$work/fresh.json"
```

For the separate two-host checks run
[`bootstrap/tools/oproject/verify.sh`](../../../bootstrap/tools/oproject/verify.sh)
on Linux x64 with `QEMU_AARCH64` set to a local emulator. The native x64
and emulated ARM64 seeds, helpers and programs ran in verification.
Only x64 was timed.
