# Fewer shell processes for cached builds

On this Linux x64 host the first cached build after a valid edit was
**0.325 ms faster** by paired median, winning **469 of 768** pairs.
Cold builds saved **0.399 ms** and won **471 of 768** pairs. Clean builds
still beat the updated first cached builds by 3.80–4.96 ms across the
eight valid cases. The pooled gap fell from 4.45 to 4.11 ms on this run.

## Linux x64 results

Each cell with an arrow shows base and updated medians in milliseconds.
The last columns compare the first cached requests after each edit.
Differences are medians of updated minus base within pairs, with a
95% [sign interval](../../gaps.py). Wins count faster updated requests
out of 96. Differences of unpaired medians can have the opposite sign.

| Project and edit | Clean | Cold | First after edit | Repeat | Paired difference | Wins |
|---|---:|---:|---:|---:|---:|---:|
| diamond/constant | 10.51 → 10.39 | 18.85 → 18.46 | 14.63 → 14.23 | 14.47 → 13.93 | -0.24 [-0.47, +0.03] | 55 |
| diamond/private | 10.44 → 10.59 | 18.44 → 18.19 | 14.84 → 14.60 | 14.08 → 14.01 | -0.31 [-0.49, -0.03] | 62 |
| diamond/signature | 10.50 → 10.48 | 18.54 → 18.09 | 14.52 → 14.40 | 14.02 → 13.77 | -0.25 [-0.51, -0.03] | 62 |
| diamond/renamed | 10.48 → 10.26 | 18.48 → 18.13 | 14.94 → 14.40 | 14.63 → 14.05 | -0.47 [-0.73, -0.20] | 65 |
| diamond/bad-signature | 7.91 → 7.89 | 12.31 → 12.44 | 10.39 → 10.05 | 10.28 → 10.23 | -0.16 [-0.34, -0.03] | 62 |
| diamond/bad-constant | 8.01 → 8.06 | 12.73 → 12.32 | 10.48 → 10.43 | 10.48 → 10.73 | -0.07 [-0.22, +0.13] | 52 |
| diamond/bad-private | 8.21 → 8.05 | 12.93 → 12.64 | 10.68 → 10.69 | 10.59 → 10.64 | -0.19 [-0.33, -0.03] | 60 |
| diamond/bad-test | 7.97 → 8.10 | 12.69 → 12.61 | 10.58 → 10.32 | 10.62 → 10.43 | -0.20 [-0.34, +0.03] | 58 |
| protocol/constant | 28.35 → 28.63 | 37.81 → 37.54 | 33.87 → 32.98 | 18.46 → 18.25 | -0.63 [-0.96, -0.23] | 64 |
| protocol/private | 29.11 → 29.42 | 37.16 → 37.24 | 33.72 → 34.09 | 18.89 → 18.57 | -0.23 [-0.56, +0.15] | 56 |
| protocol/signature | 28.64 → 28.96 | 37.29 → 36.83 | 33.15 → 33.18 | 18.27 → 18.14 | -0.17 [-0.57, +0.21] | 53 |
| protocol/renamed | 28.97 → 29.29 | 37.95 → 37.44 | 34.78 → 34.29 | 18.36 → 18.48 | -0.27 [-0.95, +0.37] | 52 |
| protocol/bad-signature | 20.73 → 20.89 | 26.02 → 26.18 | 23.85 → 23.51 | 23.70 → 23.48 | +0.04 [-0.35, +0.28] | 46 |
| protocol/bad-constant | 17.50 → 17.59 | 22.85 → 22.42 | 20.72 → 20.23 | 20.62 → 20.26 | -0.14 [-0.53, +0.03] | 56 |
| protocol/bad-private | 16.84 → 16.37 | 21.66 → 21.44 | 19.88 → 19.47 | 19.64 → 19.69 | -0.21 [-0.37, -0.06] | 60 |
| protocol/bad-test | 20.88 → 20.83 | 26.05 → 26.28 | 23.84 → 23.76 | 24.16 → 23.92 | +0.11 [-0.18, +0.28] | 45 |

Every valid case favored the change by paired median on cold and first
requests. Four of eight intervals in each phase excluded zero. Pooled
first-edit savings were 0.403 ms with the base first and 0.195 ms with
the update first. All four blocks favored the change on valid edits.
Two cases, Diamond constant and Protocol signature, measured slower
when the update ran first. Repeated valid builds saved 0.147 ms overall.
Diamond private had a 0.009 ms paired increase on repeats.

First rejections saved 0.132 ms overall with 439 wins in 768 pairs.
Protocol bad-signature and bad-test measured 0.04 and 0.11 ms slower.
Both intervals included zero. Rejections were sensitive to order.
The median difference was −0.265 ms with the base first and +0.009 ms
with the update first. No clean interval excluded zero. The pooled
clean difference for valid edits was +0.013 ms.

All pooled figures describe individual pairs across the eight cases in
each group. Intervals are per case and unadjusted for multiple comparisons.
These 12,288 measurements come from one shared Ryzen AI Max+ 395 host
with Btrfs and Bash 5.3.20, pinned to logical CPU 16. One-minute load
averages at block boundaries were 6.67, 5.67, 7.78, 7.58 and 6.75.
The longest retained request took 158 ms. This run uses a different
seed and logical CPU from the previous study, so compare versions
within this run.

## What changed

The only change to the driver is in
[`cache.sh`](../../../bootstrap/tools/oproject/cache.sh). Two Bash command
substitutions run a checksum utility with redirected standard input.
On this host Bash forked an extra process for each utility and waited
for it. Using `exec` replaces the shell inside each substitution. The
driver still waits for the exit status and consumes the same output.

* Every cached build hashes the terminated private snapshot with the
  existing build context and helper stamp appended.
* A successful miss also hashes the image to be published and the
  staged, key-prefixed cache entry in one invocation. The driver still
  seals the entry and publishes it by atomic rename.

The [process test](test_edits.py) records parent IDs through a temporary
`sha256sum` wrapper outside timing. On this Bash both commands became
direct children of the driver. Other Bash versions may already optimize
a substitution. Total checksum calls stayed the same.

| Locked build | SHA-256 commands on either version | Extra shells removed |
|---|---:|---:|
| Clean | 1 | 0 |
| Cold success | 3 | 2 |
| First valid edit | 3 | 2 |
| Repeated success | 4 | 1 |
| Compiler rejection with a verified helper | 2 | 1 |

The test also makes each changed command return real digest text and
then exit 17. Lookup on a warm entry and publication on a miss must both
fail at the cache stage with status 2, leave the populated cache intact
and create no output. A retry must succeed. All key inputs and byte
formats are unchanged. The driver hashes its own scripts, so installing
the change invalidates previous entries as usual.

## Experiment

The [runner](run.py) reuses the [previous experiment](../project-edits-next/)
with `0d56f999b622a965743b305270eedc120f4c09f0` as the base. Both sides use
its seed, packager, project fixtures and main driver. The clean control
never loads the cache script. Each pair uses one locked project and two
isolated caches. Cold starts empty. The first edit starts from a copy of
the populated base cache. Repeat starts from the state after that edit.
The harness prepares fixtures and copies caches outside timing. It times
the command from startup through cleanup, exit and collecting its report.

Each of four shuffled blocks uses two discarded warmup rounds and all
24 phase permutations for each case. At every phase position each
version leads three times per block. The [recording](local.json)
keeps every measured request, corresponding pairs by round, paired
statistics for all phases and the first-edit split by which version
ran first. A repeat of a rejected edit must miss again.

Every request checks status, stderr, the full report and any cache key
and payload. Successful images match the direct compiler byte for byte
and run with the expected stdout. Rejections must match the predicted
diagnostic, produce no image and save no failed compilation. The untimed
audit checks stale locks, unchanged cache contents after rejection,
empty caches after cold rejection and the exact test lost and added
when a test is renamed against the old baseline.

## Reproduce locally

Run from the repository root on Linux x64 with Python 3.11+, Bash,
GNU coreutils, executable scratch space and the base Git object.
Collection pins CPU 16. Verification replays the audit and recomputes
the summaries from the saved samples.

```sh
python3 -B -m unittest bench.agent.project-edits-followup.test_edits
python3 -B -m bench.agent.project-edits-followup.run --verify bench/agent/project-edits-followup/local.json
work=$(mktemp -d)
python3 -B -m bench.agent.project-edits-followup.run --collect "$work/fresh.json"
```

For separate correctness checks, run
[`bootstrap/tools/oproject/verify.sh`](../../../bootstrap/tools/oproject/verify.sh)
with `QEMU_AARCH64` set to a local emulator. This covers native x64
and emulated ARM64, including helper damage and invalidation, concurrent
writers, exclusive output publication, baseline enforcement and full
and focused test discovery. Only native Linux x64 was timed.
