# Declaration order and disk walks

This local experiment compares `d103a96` with `91fbca5` (including the
walker change in `bb90823`). The measurements are separate from the
published benchmark series. Both versions used the same bootstrap seeds.

## Declaration order

The [compiler](../../bootstrap/oil.oil) now uses existing cell and integer
intrinsics inside the temporary name index and iterative depth-first traversal.
It reuses the previous token byte and restores the descriptor count once
after removing the temporary bucket links. Header checks, call order,
descriptor layout and generated program ABI stay the same. Rebuilt compiler
images grew by 412 bytes on x64 and 328 bytes on ARM64.

On the [four generated workloads](../language/workloads.py), median
callers-first builds took **1.7% to 4.0% less time**. The direct path also
moved slightly even though it skips the graph. To account for that, the
table includes both layouts. Each arrow shows baseline → updated.
The penalty is the ratio of callers-first to callees-first medians minus one.

| Workload | Output | Callees first (ms) | Callers first (ms) | Penalty | Change in penalty (ms), paired median [95% interval] |
|---|---|---:|---:|---:|---:|
| Many functions | x64 | 13.409 → 13.296 | 14.688 → 14.095 | 9.53% → 6.01% | −0.435 [−0.490, −0.373] |
| Many functions | ARM64 | 15.100 → 15.042 | 16.299 → 15.872 | 7.94% → 5.52% | −0.409 [−0.538, −0.308] |
| Fanout | x64 | 10.843 → 10.662 | 11.555 → 11.204 | 6.57% → 5.09% | −0.164 [−0.189, −0.132] |
| Fanout | ARM64 | 11.287 → 11.253 | 12.029 → 11.812 | 6.58% → 4.97% | −0.194 [−0.261, −0.116] |
| Deep chain | x64 | 9.254 → 9.133 | 9.895 → 9.527 | 6.92% → 4.31% | −0.216 [−0.260, −0.169] |
| Deep chain | ARM64 | 9.711 → 9.655 | 10.322 → 10.106 | 6.29% → 4.67% | −0.171 [−0.251, −0.131] |
| Repeated files | x64 | 9.290 → 9.184 | 9.754 → 9.458 | 4.99% → 2.98% | −0.179 [−0.219, −0.129] |
| Repeated files | ARM64 | 9.616 → 9.607 | 10.094 → 9.918 | 4.97% → 3.23% | −0.182 [−0.248, −0.113] |

For the last column, subtract the direct build time from the forward build
time for each compiler within each round, then subtract the baseline gap
from the updated gap. [Raw samples](compiler.json) include this comparison
as `order_effect`. Each of the 1,056 builds, including warmups, produced
the same bytes for a given target, program and layout across both compilers.
The runner checked the ELF machine type and ran each distinct job's first
image against the expected stdout. ARM64 executables ran under QEMU
outside the timer. All timings measure x64 processes.

[Exploratory runs](pilots.json) also tried skipping a second duplicate
lookup in `header` after indexing, by replacing `find_fn(name) == 0` with
`(cell(96) == 2 || find_fn(name) == 0)`. Combining that shortcut with the
graph changes slowed two callees-first ARM64 cross-build controls in
paired comparisons. Testing each change separately gave mixed results
for the shortcut. We kept only the graph changes and measured them again
above. Pilot arrays include two leading warmups and use the matching
prefix of the final compiler schedule, with identical inputs and outputs.
No pilot samples enter the table.

## Disk walks

The [walker](../../bootstrap/tools/odu/walk.oil) compiles a single leading
star followed by literal bytes into a suffix comparison. This avoids
retrying the pattern along every path. The walker grew by 204 bytes on
x64 and 200 bytes on ARM64. The directory and inode accounting code
is unchanged.

The tree has 128 directories of 128 files. One quarter have the `.tmp`
extension. Both `--exclude=*.tmp` (suffix) and `--exclude=part???.tmp`
(glob) exclude those same 4,096 files. Every measured process had to
exit successfully with empty stderr and match GNU du 9.12 stdout exactly.
Allocated KiB uses `-skl .` and apparent bytes uses `-sbl .`.

| Filesystem | Measure | Filter | Median ms, baseline → updated | Faster pairs | Paired change (ms), median [95% interval] |
|---|---|---|---:|---:|---:|
| tmpfs | Allocated | None | 4.322 → 4.544 | 13/31 | +0.083 [−0.123, +0.198] |
| tmpfs | Allocated | Suffix | 11.801 → 3.771 | 31/31 | −7.833 [−8.059, −7.711] |
| tmpfs | Allocated | Glob | 5.887 → 5.753 | 25/31 | −0.167 [−0.265, −0.080] |
| tmpfs | Apparent | None | 4.243 → 4.183 | 17/31 | −0.004 [−0.126, +0.114] |
| tmpfs | Apparent | Suffix | 11.936 → 3.955 | 31/31 | −7.809 [−7.985, −7.690] |
| tmpfs | Apparent | Glob | 5.807 → 5.674 | 23/31 | −0.117 [−0.244, −0.033] |
| Btrfs | Allocated | None | 6.262 → 6.275 | 16/31 | −0.003 [−0.254, +0.255] |
| Btrfs | Allocated | Suffix | 12.856 → 4.752 | 31/31 | −7.769 [−7.995, −7.634] |
| Btrfs | Allocated | Glob | 6.686 → 6.669 | 24/31 | −0.201 [−0.376, −0.106] |
| Btrfs | Apparent | None | 5.913 → 5.856 | 14/31 | +0.058 [−0.239, +0.248] |
| Btrfs | Apparent | Suffix | 12.391 → 4.681 | 31/31 | −7.796 [−7.954, −7.709] |
| Btrfs | Apparent | Glob | 6.792 → 6.759 | 22/31 | −0.140 [−0.313, −0.054] |

Median times fell **62.2% to 68.0% for the suffix filter**. The
[results on tmpfs](odu-tmpfs.json) and [Btrfs](odu-btrfs.json) leave
unfiltered traversal inconclusive. The general glob still uses the old
matcher. Small shifts there may reflect code layout or host conditions.
In separate untimed ARM64 QEMU syscall traces on tmpfs, both versions
used 16,384 `newfstatat` and 129 `statx` calls without filters. Both filters
used 12,417 `statx` calls each. One metadata lookup per visited entry remains.

## Method and reproduction

The [runner](run.py) pinned itself and its children to logical CPU 27 on
one shared AMD Ryzen AI Max+ 395. Two warmup rounds preceded 31 recorded
rounds. Random seed 73547 shuffles the cases and then the two versions
within each adjacent pair. Each entry in `pair_order_first_side` ends in
the version run first. The timer spans process creation through exit and
pipe collection, including image creation for builds. Fixture preparation,
reading and comparing built images, and cleanup are outside the timer.

The host was busy with other work. Scheduling, CPU frequency, code
layout and filesystem cache state can move these warm-cache measurements.
The [sign-test intervals](../gaps.py) describe individual paired medians
without adjustment for multiple comparisons. Repeated trials can be
correlated. All samples, including outliers, are retained. These runs
do not establish performance on cold trees, other hardware or native ARM64.

Use a Linux x64 host with Python 3.11+, Bash, GNU coreutils, local Git
history for both revisions and `qemu-aarch64` on PATH or in
`QEMU_AARCH64`. Choose an allowed CPU and an executable temporary
filesystem. Run from the repository root.

```sh
d=$(mktemp -d)
bench/sprint01/rebuild.sh "$d/images"
TMPDIR=/tmp python3 -B -m bench.sprint01.run compiler \
  "$d/images/"{before,after}/oil-linux-x64 --core 27 > "$d/compiler.json"
TMPDIR=/tmp python3 -B -m bench.sprint01.run odu \
  "$d/images/"{before,after}/odu-linux-x64 --core 27 > "$d/odu-tmpfs.json"
TMPDIR="$PWD" python3 -B -m bench.sprint01.run odu \
  "$d/images/"{before,after}/odu-linux-x64 --core 27 > "$d/odu-disk.json"
```

The filesystem recorded in each run depends on where `TMPDIR` lives.
[Rebuilding](rebuild.sh) verifies the manifests, checks both self-builds
for each revision and runs the [descriptor and diagnostic tests](declarations/check.py).
Pass another local commit as the second argument to compare an integrated
revision. The temporary binaries are independent of the tracked seeds.
