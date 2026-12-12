# Reopening mixed directories in freestanding odu

The [walker](../../bootstrap/tools/odu/walk.oil) closes the parent before
descending into a child so traversal needs just one spare descriptor.
Reopening it pays off for long runs of files. On shallow paths with
frequent subdirectories, opening and closing it can cost more than
looking up each file by its full path.

After a descent the walker now checks the next 64 bytes of an unfiltered
listing for a directory hint. If it sees one after at most four files, it
uses full paths through the next descent. Tails under 64 bytes already
used full paths. Hints affect only how metadata is obtained. Traversal
order, inode checks and one lookup per entry are preserved.

In exploratory tests, applying this to longer runs or deep paths slowed
some walks because each lookup resolved the parent path again. The final
heuristic applies only in the first three directory levels and on paths
up to 32 bytes. Simplifying the leaf loop alone gave inconclusive results
on the standard tree, so that loop is unchanged.

**The improvement depends on tree shape.** With one file between
subdirectories, `--apparent-size -s .` took 10.2% less time on tmpfs and
4.0% less on Btrfs. On the [standard tree](../README.md) the intervals
include zero for both measurements. All its subdirectories are siblings
and each contains only files, so it never needs the new lookahead.
There is a small cost when the check leaves the decision unchanged.
With five files between subdirectories, the medians rose 0.6% and 0.7%.
The deep control skips lookahead but still tests the guard. Its medians
rose 0.4% and 0.3%, with the Btrfs interval including zero.

The untimed ARM64 QEMU traces for `-sbl .` show why the one-file case
changes. Open/close pairs fell from 8,001 to 4,161 on tmpfs and from
8,065 to 4,161 on Btrfs. Each version made 12,353 metadata calls.
Some directory-relative `newfstatat` calls became full-path `statx` calls.
Both versions used 129 opens and 16,513 metadata calls on the standard tree.

## Paired wall times

All operands are `.`. The tree names One through Five count files between
subdirectories. For each filesystem the first column gives the baseline
and updated medians in ms. The second gives the median paired difference
in ms with its 95% interval. Negative differences favor the update.

| Tree | Arguments | tmpfs, before → after | tmpfs, paired change | Btrfs, before → after | Btrfs, paired change |
|---|---|---:|---:|---:|---:|
| Lab | `-sbl` | 3.932 → 3.923 | +0.010 [−0.017, +0.021] | 11.395 → 11.329 | −0.054 [−0.156, +0.110] |
| Lab | `-skl` | 3.859 → 3.849 | −0.003 [−0.035, +0.014] | 11.995 → 11.948 | −0.051 [−0.138, +0.078] |
| One | `-sbl` | 6.174 → 5.552 | −0.624 [−0.638, −0.616] | 18.138 → 16.707 | −0.689 [−0.875, −0.568] |
| One | `-skl` | 6.210 → 5.590 | −0.621 [−0.630, −0.611] | 17.104 → 16.369 | −0.743 [−0.847, −0.530] |
| One | `-s` | 6.176 → 5.553 | −0.623 [−0.631, −0.612] | 17.501 → 16.617 | −0.865 [−1.038, −0.742] |
| One | `--apparent-size -s` | 6.140 → 5.515 | −0.628 [−0.636, −0.622] | 15.764 → 15.138 | −0.561 [−0.766, −0.416] |
| Three | `-sbl` | 3.972 → 3.780 | −0.191 [−0.197, −0.183] | 7.241 → 6.912 | −0.378 [−0.445, −0.226] |
| Three | `-skl` | 3.996 → 3.805 | −0.191 [−0.196, −0.183] | 6.726 → 6.517 | −0.205 [−0.278, −0.142] |
| Four | `-sbl` | 3.576 → 3.462 | −0.116 [−0.123, −0.111] | 5.587 → 5.410 | −0.160 [−0.180, −0.144] |
| Five | `-sbl` | 3.313 → 3.332 | +0.019 [+0.011, +0.025] | 4.953 → 4.986 | +0.025 [+0.014, +0.043] |
| Deep | `-sbl` | 10.120 → 10.158 | +0.024 [+0.013, +0.038] | 14.666 → 14.711 | +0.025 [−0.001, +0.083] |

## How to read the measurements

Both images came from the Linux x64 seed in `56cc08da4080c8060c1c74a2e1f88eb534828881`.
The [runner](run.py) extracts that exact seed and the old sources from local
Git history, checks the seed against the starting manifest, then uses it to
build both that walker and the current sources. Only `walk.oil` differs
among the four input files. The x64 image grew by 192 bytes and ARM64 by
216 bytes.

The lab tree reuses [the existing fixture](../delivery.py) of 128 directories
with 128 regular files apiece. Mixed trees have 64 parents of 128 entries.
Creation alternates one subdirectory containing a leaf with one, three,
four or five regular files, ending at 128 entries. Deep repeats the one-file
pattern below 36 more directories. Actual visit order depends on the filesystem.

Each job ran on logical CPU 12 of one shared AMD Ryzen AI Max+ 395. The
runner finishes one job before starting another to keep its tree warm.
It shuffles the two binaries within each adjacent pair with random seed
73547. The timer spans process creation through exit and pipe collection.
Every invocation must match GNU du 9.12 stdout, exit successfully and leave
stderr empty. The runner checks GNU du again after each job.

[Tmpfs](tmpfs.json) and [Btrfs](btrfs.json) retain all timings, including
two leading warmup pairs per job. In `first`, each `b` or `a` indicates
which version ran first. Only the next 101 pairs enter the medians and
[95% sign-test intervals](../gaps.py). These intervals describe each
paired median separately. Shared load, clock changes, serial correlation
and testing multiple cases limit confidence in small effects. The timings
cover warm trees on this x64 host. QEMU only supplied untimed ARM64 checks.
The [walker checks](../../bootstrap/tools/odu/check_walk.py) passed 1,157
GNU comparisons on both targets on both filesystems. These include the
110 shared odu scenarios and short runs with hard links, directory hints
inside filenames, timestamp output and only one spare descriptor.

## Reproduce

Run from this checkout on Linux x64 with Python 3.11+, local Git history,
GNU coreutils and two writable filesystems that permit execution. Choose
an available logical CPU and set `QEMU_AARCH64` to the emulator's absolute
path. Omitting `--qemu` skips the ARM64 builds and traces.

```sh
mkdir -p out
TMPDIR=/tmp python3 -B -m bench.du-next.run --core 12 --qemu "$QEMU_AARCH64" > out/du-tmpfs.json
TMPDIR="$PWD/out" python3 -B -m bench.du-next.run --core 12 --qemu "$QEMU_AARCH64" > out/du-disk.json
bootstrap/tools/odu/verify.sh
python3 -B bench/standalone_parity.py --tool odu
python3 -B bench/standalone_parity.py --tool odu --target linux-arm64
```
