# Measure the build image with fewer shell processes

On this shared Linux x64 host the first cached build after a valid edit
saved **0.110 ms** by paired median, with a 95% interval of 0.019–0.197 ms
and **415 wins in 768 pairs**. All eight valid edit medians favored the
change. Each individual interval included zero. Clean builds and repeat
hits saved more time, about 0.32 ms each.

**The gap to clean builds widened.** Clean won 750 of 768 comparisons
with the candidate's first cached request. The first-request penalty
was 4.012 ms [3.838, 4.129] on the base and 4.226 ms [4.097, 4.387] on
the candidate. Within each round, subtracting the two clean controls
from their corresponding first requests and then comparing the two
penalties gave a median increase of 0.379 ms [0.205, 0.487]. This
paired difference can differ from subtracting the two pooled medians.

## Results

All times are milliseconds. Changes are paired medians of candidate
minus base. Negative values favor the candidate. Brackets show 95%
[sign intervals](../../gaps.py). Each group pools eight edits.

| Phase | Valid change | Wins / 768 | Rejected change | Wins / 768 |
|---|---:|---:|---:|---:|
| Clean | -0.316 [-0.381, -0.253] | 524 | +0.011 [-0.028, +0.039] | 370 |
| Cold | -0.132 [-0.257, -0.001] | 413 | +0.008 [-0.047, +0.091] | 379 |
| First after edit | -0.110 [-0.197, -0.019] | 415 | +0.008 [-0.040, +0.057] | 380 |
| Repeat | -0.326 [-0.400, -0.257] | 484 | -0.013 [-0.075, +0.058] | 388 |

First valid builds saved 0.190 ms when the base ran first and 0.038 ms
when the candidate ran first. Only the former interval excluded zero.
Successive blocks measured −0.080, −0.393, +0.028 and −0.036 ms. Only
the second block's interval excluded zero. The first-build improvement
is small and sensitive to order and host conditions. The measured
reduction in process count applies to each successful build.

All eight clean success intervals and six of eight repeat hit intervals
favored the change. The Diamond test rename took 0.15 ms longer on an
empty cache. All individual cold intervals included zero. On a repeat
hit, the candidate still lost to clean on Diamond and beat it on Protocol
by median for every valid edit.

Rejections skip the image measurements. Their four pooled intervals
included zero. The repeated Diamond test rejection slowed by 0.26 ms
[0.08, 0.41], the only rejection interval above zero across all edits
and phases. First rejections measured −0.059 and +0.087 ms when the
base and candidate respectively ran first.

This run used logical CPU 14 on a shared Ryzen AI Max+ 395 host with
Btrfs and Bash 5.3.20. The one-minute load averages at block boundaries
were 20.07, 12.71, 14.00, 14.16 and 13.15. The longest retained command
took 234 ms. The intervals are descriptive, with no adjustment for
multiple comparisons, correlated rounds or other users of the machine.

### Individual edits

Arrows show base and candidate medians. The final columns give the
paired change on the first request, candidate wins in 96 pairs and
the candidate's first request minus its own clean control. The
separate candidate medians were higher for five valid first requests
and seven cold requests. Pairing each run with its adjacent control
gave a smaller time for all eight valid first requests by median.

| Edit | Clean | Cold | First | Repeat | First change | Wins | First minus clean |
|---|---:|---:|---:|---:|---:|---:|---:|
| diamond/constant | 10.68 → 10.45 | 19.02 → 19.32 | 15.05 → 14.84 | 14.36 → 13.93 | -0.11 [-0.39, +0.16] | 53 | +3.84 [+3.63, +4.36] |
| diamond/private | 10.71 → 10.43 | 18.61 → 18.69 | 15.00 → 14.75 | 14.43 → 13.96 | -0.17 [-0.39, +0.16] | 56 | +3.91 [+3.61, +4.22] |
| diamond/signature | 10.82 → 10.64 | 18.87 → 18.90 | 14.85 → 14.98 | 14.40 → 13.71 | -0.07 [-0.39, +0.28] | 52 | +4.22 [+3.74, +4.47] |
| diamond/renamed | 10.62 → 10.51 | 18.72 → 18.97 | 14.34 → 14.88 | 14.30 → 13.98 | -0.01 [-0.36, +0.33] | 48 | +4.13 [+3.58, +4.77] |
| diamond/bad-signature | 8.30 → 8.14 | 12.86 → 12.70 | 10.08 → 10.23 | 10.43 → 10.29 | -0.10 [-0.26, +0.02] | 56 | +1.98 [+1.71, +2.19] |
| diamond/bad-constant | 8.28 → 8.32 | 13.35 → 12.94 | 10.57 → 10.35 | 10.32 → 10.49 | -0.05 [-0.14, +0.08] | 53 | +1.93 [+1.78, +2.17] |
| diamond/bad-private | 8.25 → 8.17 | 13.00 → 12.97 | 10.30 → 10.17 | 10.08 → 10.24 | -0.05 [-0.21, +0.06] | 51 | +1.87 [+1.67, +2.13] |
| diamond/bad-test | 8.42 → 8.39 | 12.87 → 13.05 | 10.45 → 10.26 | 10.14 → 10.36 | +0.02 [-0.18, +0.18] | 46 | +2.03 [+1.83, +2.31] |
| protocol/constant | 30.17 → 29.86 | 39.04 → 39.31 | 34.65 → 35.04 | 18.85 → 18.78 | -0.11 [-0.41, +0.23] | 50 | +4.61 [+4.28, +5.48] |
| protocol/private | 30.38 → 29.92 | 38.50 → 39.07 | 34.65 → 34.42 | 18.60 → 18.29 | -0.07 [-0.43, +0.22] | 51 | +4.30 [+3.91, +4.83] |
| protocol/signature | 30.25 → 30.02 | 38.89 → 39.32 | 34.31 → 34.67 | 18.67 → 18.27 | -0.27 [-0.66, +0.17] | 55 | +4.19 [+3.71, +5.11] |
| protocol/renamed | 30.56 → 30.01 | 39.26 → 38.29 | 34.63 → 34.93 | 18.78 → 18.51 | -0.10 [-0.31, +0.43] | 50 | +5.01 [+4.32, +5.61] |
| protocol/bad-signature | 22.23 → 22.39 | 26.94 → 27.11 | 24.30 → 24.39 | 24.52 → 24.72 | +0.07 [-0.11, +0.24] | 44 | +2.22 [+1.98, +2.45] |
| protocol/bad-constant | 18.54 → 18.24 | 23.14 → 23.43 | 20.44 → 20.71 | 20.97 → 20.93 | +0.17 [-0.07, +0.29] | 40 | +2.39 [+2.12, +2.59] |
| protocol/bad-private | 17.60 → 17.47 | 23.01 → 22.66 | 19.97 → 20.02 | 19.73 → 19.86 | +0.20 [-0.05, +0.36] | 43 | +2.35 [+2.06, +2.74] |
| protocol/bad-test | 22.18 → 22.51 | 27.15 → 26.89 | 24.74 → 24.69 | 25.10 → 24.67 | +0.00 [-0.16, +0.28] | 47 | +2.39 [+1.97, +2.61] |

## What was tested

The [previous study](../project-edits-driver/) combined the compiler
and helper copy. This experiment targets the last two measurements in
[oproject](../../../bootstrap/tools/oproject/oproject). On Bash 5.3.20
a command substitution with redirected input started a shell that
waited for the measurement utility. Using `exec` inside the substitution
lets the utility take that shell's place. The driver still waits for
the result and checks the exit status before linking a new output.

| Locked build | SHA-256 calls | Byte counts | Waiting shells removed here |
|---|---:|---:|---:|
| Clean success | 1 | 1 | 2 |
| Empty cache success | 3 | 1 | 1 |
| First success after edit | 3 | 1 | 1 |
| Repeat hit | 4 | 1 | 2 |
| Rejected edit with verified helper | 2 | 0 | 0 |

On a successful miss, the existing cache publication step hashes the
image and the key-prefixed record together. That step already uses
`exec`. Only the final `wc -c` runs differently on this path. On a clean
build or a hit the standalone image checksum also uses `exec`. Both
utilities read the exact image about to be published. Compiler
rejections never reach these commands. Both cache directory checks,
the lock verification, helper hashes, compilation checks and entry
sealing are unchanged. A change to the driver itself invalidates old
keys.

### Checks outside timing

The [parity test](test_edits.py) uses the [replay toolchain](../../../bootstrap/tests/project-cache-replay/)
to run both drivers on the locked tiles application. It records the
actual utility calls and compares parent process IDs. On this Bash the standalone
image checksum and byte count changed from indirect to direct children
of the driver. Other Bash versions may already optimize these commands.

* Each checksum failure returns correct text and then exits 17. A failed
  helper or key hash stops before lookup. Failed body verification stops
  a hit. Failed sealing leaves the truncated entry unchanged. A failed
  output hash or byte count prevents publication. Every failure must
  exit 2 with the expected stage and message and no output file.
* A successful repair seals the complete cache entry **before** counting
  the output bytes. A failed byte count at this point leaves a repaired
  entry on both drivers. The retry must hit and produce the exact image.
* Removing `test_limit` first fails the stale lock. After relocking, the
  changed build must miss and its repeat must hit. The old baseline
  must reject the missing test on a miss and again after a successful
  unguarded test run has populated the cache.

The component suite also checks helper damage, misplaced intact images,
rejected edits, cross-builds and concurrent publication. The separate
replay interrupts actual renames and checks recovery. The Linux x64
programs ran natively. ARM64 seeds, helpers, tests and applications ran
under user-mode QEMU with native Bash and file utilities. Only x64 was
timed. No macOS run was made.

## Reproduction

The [collector](run.py) reuses the prior study's full schedule and
[locked fixtures](../project-graph/). The base is
`3225f800b900f8427dd841cc2e76d352293bb70a`. Both sides use its compiler,
packager and projects, with separate caches. Only the main driver
differs. Compare versions within this run, since the seed, CPU and
host load differ from earlier studies.

Each of four shuffled blocks starts with two unrecorded warmup rounds.
The remaining 24 rounds cover all phase permutations per edit. At each
position each driver leads three times per phase. The two drivers run
consecutively on identical inputs. Clean omits caching. Cold starts
empty. First uses a copy of that driver's populated pre-edit cache.
Repeat copies the state after the edited request. Invalid edits must
miss again. Preparation, relocking and validation are outside timing.
Recorded wall time includes startup, packing, lookup or compilation,
any publication, cleanup, process exit and report collection.

The [recording](local.json) retains all 12,288 measured requests in
nanoseconds by round, the schedule digest, tool and input identities,
checked outputs and summaries. Every invocation including warmups must
match the expected exit, stderr, JSON and any cache identity and body.
Successful images must match direct compiler output byte for byte and
print the expected result. Rejections must reproduce the diagnostic
without publishing an image or caching a failure. The audit also checks
stale locks, cache contents after rejection and exact test rename rows.

Use Linux x64, Bash, GNU coreutils, Python 3.11+, executable temporary
storage and the local base Git object. Run from the repository root
with `QEMU_AARCH64` set to a local emulator for both targets. Verification
reruns the audit and recomputes all statistics. Collection needs logical
CPU 14 and a new output path.

```sh
bootstrap/tools/oproject/verify.sh
bootstrap/tests/project-cache-replay/verify.sh --both
python3 -B -m unittest bench.agent.project-edits-tail.test_edits
python3 -B -m bench.agent.project-edits-tail.run --verify bench/agent/project-edits-tail/local.json
work=$(mktemp -d)
python3 -B -m bench.agent.project-edits-tail.run --collect "$work/fresh.json"
```
