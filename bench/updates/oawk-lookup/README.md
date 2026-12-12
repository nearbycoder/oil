# Exact array keys in freestanding oawk

Grouping 8,000 log records took **2.947 ms**, down **10.95%** from
3.309 ms on shared Linux x64 CPU 13. The update saved 13.22% with
1,024 account keys and 13.87% for comma-delimited totals and counts.
GNU awk and bawk still had lower medians on every interpreter case
they could run. On the 8,000-row workload, GNU awk took 1.580 ms
and bawk took 0.555 ms.

The [interpreter](../../../bootstrap/tools/oawk/engine.oil) used the
general string ordering routine for array lookup. Array keys require
exact bytes even when `IGNORECASE` is set. After checking the owner and
length, lookup now compares bytes directly. The hash loop also reads
cells directly. A successful search stops with the matching entry in
the chain cursor, saving a scratch slot and a link read. The hash
function, key storage and arithmetic are unchanged. The x64 executable
grew by 100 bytes to 181,844 bytes.

## What longer keys cost

The last six cases use 16,384 records with the same 1,024 groups.
Field one has a prefix and a four-byte suffix. Field two contains
the same suffix. Both scripts add field three and print the group
count and sum of squared totals. Only the subscript changes.
Within each pair, the input bytes and expected output are identical.

With two four-byte keys, the baseline medians differed by 0.008 ms.
With a 64-byte first key, using it instead of field two added **7.010 ms**
before and **3.226 ms** after. The corresponding differences were
1.046 ms for GNU awk and 0.274 ms for bawk. These differences of
unrounded medians include key insertion and traversal as well as
repeated lookups.

The two-column `key` cases vary key width in bytes and distinct key count.
Both the 16-key and 1,024-key cases saved over 32% at 64 bytes.
The `value` cases keep the account keys fixed. Switching from unsigned
integers to negative fixed-point values increased the updated median
from 4.916 to 7.500 ms. The numeric inputs also differ in byte length.

## Results

The first twelve rows repeat the [grouping study](../oawk-groups/).
The next four use the same logs to count records, increment a scalar,
increment a group and add a field to a group. Times are median wall
milliseconds over [51 rounds](samples.json). Change compares unrounded
oawk medians. The paired column gives the median of after minus before
within each round and the [95% sign-test interval](../../gaps.py).
Wins count rounds with lower time than the baseline.

| Workload | Before | After | Change | Paired ms [95% interval] | Wins | GNU awk | bawk |
|---|---:|---:|---:|---:|---:|---:|---:|
| records | 2.477 | 2.319 | -6.36% | -0.161 [-0.169, -0.146] | 51 | 1.387 | 0.412 |
| long | 1.619 | 1.274 | -21.35% | -0.334 [-0.352, -0.322] | 51 | 1.033 | 0.441 |
| grouped | 4.185 | 3.606 | -13.83% | -0.582 [-0.594, -0.569] | 51 | 1.839 | 0.750 |
| field | 4.316 | 3.765 | -12.77% | -0.547 [-0.559, -0.541] | 51 | 1.864 | 1.342 |
| all_match | 7.104 | 6.150 | -13.42% | -0.966 [-0.985, -0.952] | 51 | 2.291 | 0.621 |
| mixed_branches | 39.720 | 38.940 | -1.96% | -0.690 [-0.767, -0.664] | 51 | 3.272 | 6.365 |
| unfiltered | 3.309 | 2.947 | -10.95% | -0.355 [-0.371, -0.346] | 51 | 1.580 | 0.555 |
| packed | 2.780 | 2.748 | -1.17% | -0.034 [-0.050, +0.019] | 31 | 13.904 | 2.989 |
| many_keys | 8.503 | 7.379 | -13.22% | -1.122 [-1.147, -1.100] | 51 | 2.948 | 1.186 |
| nested | 34.409 | 31.721 | -7.81% | -2.775 [-2.922, -2.637] | 50 | 6.633 | — |
| delimited | 14.012 | 12.069 | -13.87% | -1.921 [-1.988, -1.887] | 51 | 4.237 | 1.409 |
| wide | 8.535 | 8.085 | -5.27% | -0.457 [-0.473, -0.442] | 51 | 3.775 | 2.045 |
| count_records | 1.228 | 1.162 | -5.36% | -0.059 [-0.076, -0.043] | 48 | 0.891 | 0.439 |
| counter | 1.961 | 1.897 | -3.26% | -0.064 [-0.079, -0.047] | 50 | 0.939 | 0.420 |
| counter_map | 2.781 | 2.431 | -12.56% | -0.349 [-0.367, -0.336] | 50 | 1.281 | 0.499 |
| sum_map | 3.306 | 2.951 | -10.75% | -0.357 [-0.367, -0.343] | 51 | 1.579 | 0.551 |
| key_4_16 | 5.206 | 4.482 | -13.91% | -0.726 [-0.735, -0.717] | 51 | 2.252 | 0.697 |
| key_4_1024 | 5.299 | 4.600 | -13.20% | -0.713 [-0.724, -0.692] | 51 | 2.511 | 0.780 |
| key_16_16 | 6.627 | 5.204 | -21.48% | -1.386 [-1.419, -1.369] | 51 | 2.517 | 0.796 |
| key_16_1024 | 6.748 | 5.383 | -20.23% | -1.381 [-1.398, -1.359] | 51 | 2.782 | 0.898 |
| key_64_16 | 12.874 | 8.565 | -33.47% | -4.295 [-4.385, -4.248] | 51 | 3.596 | 0.922 |
| key_64_1024 | 13.158 | 8.946 | -32.01% | -4.170 [-4.259, -4.100] | 51 | 3.876 | 1.037 |
| value_unsigned | 5.766 | 4.916 | -14.74% | -0.859 [-0.873, -0.852] | 51 | 2.439 | 0.794 |
| value_signed | 7.460 | 6.072 | -18.60% | -1.373 [-1.401, -1.361] | 51 | 2.461 | 0.797 |
| value_decimal | 8.784 | 7.500 | -14.62% | -1.293 [-1.316, -1.275] | 51 | 2.680 | 0.823 |
| length_4_use_1 | 6.753 | 5.995 | -11.23% | -0.750 [-0.766, -0.720] | 51 | 2.642 | 1.124 |
| length_4_use_2 | 6.745 | 6.003 | -11.00% | -0.734 [-0.754, -0.711] | 51 | 2.647 | 1.128 |
| length_16_use_1 | 8.568 | 7.025 | -18.01% | -1.524 [-1.567, -1.497] | 50 | 2.983 | 1.308 |
| length_16_use_2 | 7.115 | 6.371 | -10.45% | -0.734 [-0.762, -0.712] | 51 | 2.736 | 1.202 |
| length_64_use_1 | 16.111 | 11.430 | -29.05% | -4.694 [-4.812, -4.645] | 51 | 4.256 | 1.470 |
| length_64_use_2 | 9.100 | 8.204 | -9.85% | -0.930 [-0.980, -0.897] | 51 | 3.211 | 1.195 |

All 31 medians fell. The packed sum won 31 pairs and lost 20 against
baseline. Its interval spans zero. Across the eleven original interpreter
cases the update won 560 of 561 pairs against baseline. The long-record
filter and some other scripts without grouped totals also sped up.
Code layout and other whole-binary effects may contribute to these
results. The intervals assume independent rounds with a common median
and have no adjustment for multiple comparisons.

## Evidence and reproduction

The [samples](samples.json) preserve the original measurement file byte
for byte. Its `revision` names the local checkout `e5de4f69`. The
[manifest](manifest.json) maps the exact measured files to three
commits in published history. The runner needs only these three pins.

| Inputs | Commit |
|---|---|
| Baseline tool and earlier benchmark fixtures | `cc8f2187e15cb0a850a35e49c63b30ba4145ea87` |
| Linux seeds and bootstrap checksum list | `3f0246f0223bcce8ee809bfb0126473e4d7097ea` |
| Updated tool and collision tests | `7159b926811238c3103a25c4c34388ff1006685e` |

The baseline and both peers match the SHA-256 hashes in the grouping
study. GNU awk 5.4.1 supplied the expected output. Every timed invocation
used identical arguments and input for that case and had to exit
successfully with the expected stdout and empty stderr. The untimed
bawk 0.1.1 probe rejected the nested array script with status 2, so
that case omits bawk.

The [verification suite](../../../bootstrap/tools/oawk/verify.sh) passed
on Linux x64 and emulated ARM64. Each passed 707 CLI cases, 375 interpreter
comparisons, record edits, the number suite and 15,237 regex matches plus
26 invalid patterns. The [new tests](../../../bootstrap/tools/oawk/engine/test.py)
cover colliding keys, embedded NUL and high bytes, deletion, reuse under
another owner and case sensitivity. The ARM64 seed reproduced the
cross-compiled ARM64 image. QEMU 11.1.4 also ran the 31 workloads on
the updated image outside the timer.

The study used an AMD Ryzen AI Max+ 395 and regular-file stdin on Btrfs.
Seed 73547 shuffled cases, the order within each adjacent oawk pair and
the position of the peers each round. Two warmup rounds preceded the
51 measured rounds. Elapsed time covers process startup, execution,
capturing output and exit. Concurrent work and warm caches can affect
the results.

From the repository root, the [runner](run.py) can validate the saved
file offline with Python alone. It regenerates the inputs and execution
orders, checks every summary including peer comparisons and verifies
the table above.

```sh
python3 -B -m bench.updates.oawk-lookup.run --check
```

For an untimed replay on Linux x64, make the three commits available
locally, put the matching GNU awk on PATH and supply bawk and QEMU.
The runner archives the pinned files into a temporary directory,
checks hashes, rebuilds both x64 images and the updated ARM64 image,
checks ELF layouts and verifies outputs including the bawk exclusion.
Use an available CPU with `--core` if CPU 13 is unavailable.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
python3 -B -m bench.updates.oawk-lookup.run --replay --core 13 --bawk /path/to/bawk
```

To collect a separate result, set `TMPDIR` to a directory on Btrfs
and replace `--replay` with `--measure`. This performs the replay
first and writes fresh timing JSON to stdout.
