# Copy the compiler and cached project helpers together

On this Linux x64 host the first cached build after a valid edit saved
**0.420 ms** by paired median against the previous driver. The updated
driver won **469 of 768** pairs. Clean builds still won **754 of 768**
comparisons with the updated first request. The median penalty for using
the cache on that request fell from **4.889 ms** to **4.506 ms**.

## Results

All figures are milliseconds. The table pools the individual pairs in
each group of eight edits. Negative differences favor the updated driver.
Brackets give 95% [sign intervals](../../gaps.py) for paired medians.
Repeat hits apply to valid edits. Repeated rejections must miss again.

| Phase | Valid, updated minus base | Wins / 768 | Rejected, updated minus base | Wins / 768 |
|---|---:|---:|---:|---:|
| Clean | −0.001 [−0.079, +0.075] | 384 | +0.065 [+0.016, +0.102] | 348 |
| Empty cache | +0.095 [−0.126, +0.232] | 371 | −0.003 [−0.085, +0.093] | 385 |
| First after edit | −0.420 [−0.569, −0.277] | 469 | −0.387 [−0.473, −0.315] | 491 |
| Repeat | −0.264 [−0.390, −0.182] | 455 | −0.373 [−0.448, −0.269] | 485 |

The valid first request saved time in seven of eight cases. Four
individual intervals excluded zero. The exception, Protocol test rename,
measured 0.03 ms slower with an even split of wins and losses. The
updated first request cost 3.92–5.40 ms more than clean across cases.
The pooled penalty was 4.506 ms [4.356, 4.666], compared with 4.889 ms
[4.710, 5.061] on the base driver. The two differences use separate
clean controls. Warm builds still lost to clean on Diamond and won on
Protocol by median.

All first rejections improved by paired median and six intervals excluded
zero. Clean rejections measured 0.065 ms slower overall. Protocol's bad
constant was the one clean rejection with an interval entirely above
zero. Clean commands skip the cache script but run the changed main
driver. No individual empty-cache interval excluded zero.

### Per edit

Arrows show base and updated medians. The last three columns give the
paired change on the first cached request, updated wins out of 96 and the
updated first request minus its clean control. The median of paired
differences can have a different sign from the difference of medians.

| Project/edit | Clean | Cold | First | Repeat | First change | Wins | First minus clean |
|---|---:|---:|---:|---:|---:|---:|---:|
| diamond/constant | 11.47 → 11.35 | 20.09 → 20.33 | 16.25 → 15.92 | 15.36 → 15.13 | -0.40 [-0.70, +0.04] | 58 | +4.46 [+4.03, +4.82] |
| diamond/private | 11.42 → 11.57 | 20.22 → 20.17 | 16.05 → 15.61 | 15.31 → 15.17 | -0.28 [-0.60, -0.01] | 61 | +3.92 [+3.49, +4.63] |
| diamond/signature | 11.42 → 11.35 | 20.72 → 20.62 | 15.95 → 15.42 | 15.28 → 14.75 | -0.42 [-0.73, -0.05] | 61 | +3.99 [+3.52, +4.32] |
| diamond/renamed | 11.47 → 11.44 | 20.60 → 20.11 | 15.96 → 15.65 | 15.47 → 15.28 | -0.23 [-0.58, +0.01] | 56 | +4.10 [+3.85, +4.57] |
| diamond/bad-signature | 8.76 → 8.88 | 13.82 → 13.93 | 11.59 → 11.05 | 11.39 → 10.92 | -0.41 [-0.54, -0.23] | 67 | +2.15 [+1.99, +2.37] |
| diamond/bad-constant | 8.72 → 8.86 | 13.82 → 13.61 | 11.23 → 11.01 | 11.38 → 10.85 | -0.21 [-0.49, -0.02] | 60 | +2.42 [+2.03, +2.70] |
| diamond/bad-private | 8.67 → 8.71 | 13.69 → 13.66 | 11.31 → 10.98 | 11.24 → 11.04 | -0.48 [-0.71, -0.26] | 66 | +2.14 [+1.92, +2.49] |
| diamond/bad-test | 8.81 → 8.92 | 13.66 → 13.72 | 11.60 → 11.05 | 11.56 → 11.21 | -0.28 [-0.60, -0.06] | 60 | +2.00 [+1.83, +2.28] |
| protocol/constant | 30.77 → 30.65 | 40.06 → 40.76 | 36.63 → 35.98 | 20.13 → 19.92 | -0.71 [-0.95, -0.30] | 65 | +5.24 [+4.65, +5.86] |
| protocol/private | 31.03 → 30.84 | 40.39 → 40.08 | 35.88 → 36.07 | 20.60 → 19.80 | -0.43 [-0.90, +0.28] | 56 | +4.99 [+4.48, +5.65] |
| protocol/signature | 30.99 → 30.58 | 40.51 → 40.45 | 36.44 → 35.40 | 20.08 → 19.68 | -0.87 [-1.38, -0.23] | 64 | +4.71 [+3.97, +5.16] |
| protocol/renamed | 30.96 → 31.08 | 40.37 → 40.24 | 36.49 → 36.81 | 20.46 → 19.49 | +0.03 [-0.68, +0.52] | 48 | +5.40 [+4.26, +6.16] |
| protocol/bad-signature | 22.87 → 23.16 | 27.96 → 27.89 | 25.63 → 25.27 | 25.66 → 25.14 | -0.38 [-0.79, +0.01] | 57 | +2.48 [+2.17, +3.00] |
| protocol/bad-constant | 18.76 → 18.85 | 23.85 → 23.91 | 21.79 → 21.62 | 21.51 → 21.14 | -0.32 [-0.76, -0.01] | 59 | +2.66 [+2.21, +3.09] |
| protocol/bad-private | 18.38 → 18.30 | 23.56 → 23.81 | 21.27 → 21.09 | 21.23 → 20.89 | -0.35 [-0.72, +0.01] | 58 | +2.80 [+2.42, +3.00] |
| protocol/bad-test | 22.70 → 22.68 | 27.93 → 27.63 | 25.75 → 25.14 | 25.42 → 25.17 | -0.74 [-1.04, -0.34] | 64 | +2.37 [+2.11, +2.63] |

### Uncertainty

The order of each driver pair mattered. The valid first request saved
0.544 ms when the base ran first and 0.278 ms when the update ran first.
The four successive blocks saved 0.486, 0.415, 0.576 and 0.197 ms.
The last block's interval included zero. First rejections saved 0.537
and 0.273 ms by order. Intervals are descriptive, with no adjustment
for multiple comparisons, shared workloads or correlation between rounds.

This was one shared Ryzen AI Max+ 395 host with Btrfs and Bash 5.3.20.
The one-minute load averages at the block boundaries were 6.62, 7.92,
8.90, 10.71 and 8.99. The longest retained command took 498 ms.
The timings cover complete requests. They do not isolate hash CPU time
or predict the gain on a different filesystem.

## What changed

The [driver](../../../bootstrap/tools/oproject/oproject) used to copy
the compiler to a private file named `seed`. On an existing private
cache, [cache.sh](../../../bootstrap/tools/oproject/cache.sh) could then
run a second `cp` to bring in the compiled packager. Both files have to
be present before the first hash. One command now copies both. The
compiler keeps its `oil-linux-x64` basename on this host, even when it
is the only file copied. The driver hashes its own scripts and the new
relative compiler name, so an upgrade invalidates prior entries.

A copy is still private to the invocation. A cached build selects only
`opack`. A cached test selects both `opack` and `suite` or neither.
All candidate files must be regular and the complete set must have a
stamp. A failed copy stops the request. Only a matching stamp and
executable private copies permit helper reuse. Both directory permission
checks on the populated build path remain in place.

| Locked build | Base cp calls | Updated cp calls | SHA-256 commands on either driver |
|---|---:|---:|---:|
| Clean | 0 | 0 | 1 |
| Cold success | 2 | 2 | 3 |
| First valid edit | 2 | 1 | 3 |
| Repeated success | 2 | 1 | 4 |
| Rejection with a verified helper | 2 | 1 | 2 |

The [process test](test_edits.py) traces real utility arguments outside
timing. Cold success still needs a separate copy for staging the new
helper. On a first valid edit the three checksum commands have different
inputs at different points in the request.

1. Before executing a cached packager, hash the private compiler and
   packager, driver scripts and packager build inputs.
2. After packing and lock verification, hash the terminated snapshot
   with its build context and helper hashes. A miss runs the full
   compiler check and build.
3. Before publication, hash both the exact output image and the staged
   entry prefixed with its key. The driver seals and renames the entry,
   then publishes the image at a new path.

The process test also forces a failed copy and a failed helper hash
after the utilities have produced the correct files or digest text.
Both must stop before lookup with exit 2, no output and an unchanged
cache. Damaging only the private packager must trigger a rebuild before
execution. Removing just the cached suite must trigger a fresh pair.

## Experiment

The [runner](run.py) reuses the [follow-up study](../project-edits-followup/)
schedule and the [locked build fixtures](../project-edits/). The base is
`bdf6d0c09b83541b7ee120097f6f5c094950bade`. Its two driver scripts match
the updated side of the follow-up study. This run uses a newer compiler.
Both sides use the base compiler, packager inputs and projects. Only the
two driver scripts differ. Compare versions within this recording.
Each study reads the updated scripts from its working tree. To replay
the earlier follow-up recording, use the scripts at `bdf6d0c0`.

Each of four shuffled blocks discards two warmups and retains all 24
orders of clean, cold, changed and warm for each edit. At every position
each driver leads three times per phase in each block. The two drivers
run consecutively on the same locked input, with separate caches. Clean
omits the cache. Cold starts empty. Changed starts from a copy of the
base project's populated cache. Warm starts from the state after the
edit. Cache preparation, relocking and validation are outside the timer.
Each timed command includes process startup, packaging, compilation or
lookup, any publication, cleanup, exit and collection of its report.

Every request checks status, stderr, the full JSON report and any key
and cache payload. Each successful image matches a direct compiler build
byte for byte and runs with the expected stdout. Each rejection must
match the expected diagnostic, publish no image and miss again on retry.
The untimed audit checks stale locks, empty caches after cold rejection,
unchanged populated caches after rejection and the exact baseline changes
from a renamed test. The [recording](local.json) retains all 12,288
measurements, input digests, checked outputs and summaries.

## Reproduce locally

Use Linux x64, Bash, GNU coreutils, Python 3.11+, executable temporary
storage and the local base Git object. Run from the repository root.
Collection uses logical CPU 16. Verification reruns the audit and
recomputes the statistics from the recorded samples.

```sh
python3 -B -m unittest bench.agent.project-edits-driver.test_edits
python3 -B -m bench.agent.project-edits-driver.run --verify bench/agent/project-edits-driver/local.json
work=$(mktemp -d)
python3 -B -m bench.agent.project-edits-driver.run --collect "$work/fresh.json"
```

For the separate correctness runs set `QEMU_AARCH64` to a local emulator
on Linux x64 and run both commands below.

```sh
bootstrap/tools/oproject/verify.sh
bootstrap/tests/project-cache-replay/verify.sh --both
```

The [driver verifier](../../../bootstrap/tools/oproject/verify.py) also
plants an intact image under the key for a changed transitive constant.
The compiler reports are identical. Both Linux targets rejected the old
entry, rechecked and rebuilt the project, restored the exact entry and
printed the changed value. The [replay](../../../bootstrap/tests/project-cache-replay/)
checks interrupted publication and recovery, mixed check policies and
moved tests. ARM64 ran through user-mode QEMU with native Bash and
filesystem utilities. Only native x64 was timed.
