# Short literal searches in freestanding ofd

For `ofd -j 1 -H -I -t f -g '*.rs' .`, the new matcher saved about
**0.09–0.10 ms per traversal** on this Linux x64 host. The first tmpfs
comparison was inconclusive. A separate 201-round run found a reduction
on both filesystems. The [earlier study](../#follow-up-on-odu-exclusion-filtering)
compared different revisions and also had a wide interval for ofd.

The [walker](../../../bootstrap/tools/ofd/walk.oil) previously checked the
three bytes of `.rs` in a loop for each of 16,384 files. For ASCII literals
up to eight bytes, the [filter](../../../bootstrap/tools/ofd/filter.oil)
now prepares a value and mask once. The walker compares one word ending
at the candidate's last byte. The mask discards preceding bytes and can
ignore case on ASCII letters. Unicode folding and longer literals retain
their existing paths. The x64 binary grew by 448 bytes to 172,805 bytes.

## Results

Times are median milliseconds. Change is the percentage change in medians
from the unrounded values. Wins count pairs in which the updated ofd finished
first. Differences are the median of after minus before within each round,
with [95% sign-test intervals](../../gaps.py).

| Run | Filesystem | b7478b0 | After | Change | Wins | Paired difference [95% interval], ms | fd 10.5.0 |
|---|---|---:|---:|---:|---:|---:|---:|
| [Eight searches](samples.json) | tmpfs | 1.718 | 1.633 | −4.95% | 60/101 | −0.0915 [−0.1680, +0.0067] | 6.136 |
| Eight searches | Btrfs | 1.414 | 1.312 | −7.22% | 100/101 | −0.0958 [−0.1121, −0.0879] | 5.440 |
| [Target only](replication.json) | tmpfs | 2.356 | 2.240 | −4.94% | 117/201 | −0.0929 [−0.1833, −0.0163] | 6.986 |
| Target only | Btrfs | 1.392 | 1.299 | −6.67% | 195/201 | −0.0987 [−0.1110, −0.0852] | 5.318 |

The target-only run followed the inconclusive tmpfs result. It used fresh
trees and a different random seed. Absolute times varied on this shared
host. Compare the adjacent pairs within each run. The updated ofd finished
ahead of fd in all 604 target comparisons.

### Other searches from the first run

Each kept `-j 1 -H -I -t f` and root `.`. The first three also use the new
comparison. The remaining rows check other paths. Intervals are per row,
without a correction for multiple comparisons.

| Search | Filesystem | b7478b0 | After | Wins / 101 | Paired difference [95% interval], ms | fd |
|---|---|---:|---:|---:|---:|---:|
| `-g '*.toml'` | tmpfs | 1.881 | 1.808 | 63 | −0.1269 [−0.2136, −0.0094] | 6.434 |
| `-g '*.toml'` | Btrfs | 1.405 | 1.316 | 98 | −0.0957 [−0.1134, −0.0729] | 5.390 |
| `-g 'part01*'` | tmpfs | 1.919 | 1.839 | 71 | −0.1356 [−0.2724, −0.0593] | 6.117 |
| `-g 'part01*'` | Btrfs | 1.481 | 1.296 | 100 | −0.1910 [−0.2124, −0.1731] | 5.230 |
| `-F art01` | tmpfs | 2.213 | 2.051 | 84 | −0.2787 [−0.3711, −0.1749] | 6.031 |
| `-F art01` | Btrfs | 1.775 | 1.527 | 100 | −0.2515 [−0.2665, −0.2401] | 5.175 |
| `-g '*art001.rs'` | tmpfs | 1.825 | 1.799 | 58 | −0.0500 [−0.1323, +0.0756] | 5.945 |
| `-g '*art001.rs'` | Btrfs | 1.406 | 1.389 | 48 | +0.0070 [−0.0259, +0.0191] | 5.155 |
| `-g 'part0??.*'` | tmpfs | 2.598 | 2.495 | 60 | −0.0466 [−0.1246, +0.0098] | 7.149 |
| `-g 'part0??.*'` | Btrfs | 1.822 | 1.812 | 62 | −0.0083 [−0.0212, −0.0035] | 6.016 |
| `-e rs ''` | tmpfs | 1.761 | 1.673 | 54 | −0.0434 [−0.0783, +0.0485] | 6.628 |
| `-e rs ''` | Btrfs | 1.289 | 1.286 | 50 | +0.0026 [−0.0195, +0.0182] | 5.840 |
| All files | tmpfs | 2.064 | 2.021 | 47 | +0.0264 [−0.0138, +0.0874] | 6.823 |
| All files | Btrfs | 1.432 | 1.429 | 46 | +0.0094 [−0.0073, +0.0235] | 5.989 |

All-files searches on both filesystems and the long literal and extension
on Btrfs had positive paired differences. Each interval included zero.
An exploratory suffix-only implementation also slowed a prefix glob in a
Btrfs pilot. The shared literal comparison improved that prefix search.

## Method and reproduction

The [runner](run.py) uses the [command study](../../agent/commands/) fixture,
timer and validator. It rebuilds the manifest-checked compiler from b7478b0
and uses that compiler and its libraries for both builds. Only the local
`tools/ofd` sources replace pinned sources. Inputs are 128 directories of
128 regular 4 KiB files each. Each run creates fresh tmpfs and disk trees
and warms them with two rounds. These are warm directory walks.

All children inherit logical CPU 14. Every round shuffles the searches,
the two adjacent Oil runs and whether fd comes first or last. Timings
include process startup and output capture. After timing, every invocation
must exit successfully with empty stderr and exactly the expected sorted
LF-terminated records, including duplicates. The target has 4,096 matches.
The two JSON files include input, output, source and executable hashes,
warmups, raw nanoseconds in execution order per search, and paired results
against both peers.

The [ofd suite](../../../bootstrap/tools/ofd/verify.sh) passed 775 fd
comparisons per target. All eight searches were also checked separately
against fd on both filesystems on Linux x64 and QEMU ARM64. Timings cover
x64 only.

Run from the repository root on Linux x64 with fd on PATH and a local copy
of b7478b0. Use an available CPU and supply `--tmpfs` or `--disk` if needed.
The defaults use `/tmp` and this report's directory. Set `QEMU_AARCH64` to
include ARM64 execution in verification.

```sh
bootstrap/tools/ofd/verify.sh
python3 -B -m bench.updates.ofd-followup.run --core 14 > /tmp/ofd-samples.json
python3 -B -m bench.updates.ofd-followup.run --core 14 --replicate > /tmp/ofd-replication.json
```
