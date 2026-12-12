# Five-file runs and deep directory walks in odu

The [previous study](../du-next/) found small regressions after adding
lookahead to shallow walks. With the [updated walker](../../bootstrap/tools/odu/walk.oil),
the median paired time for five files between directories fell **2.7% on
tmpfs and 3.0% on Btrfs** relative to that implementation. For the deep
tree it fell **2.5% and 1.5%**. These percentages divide the paired change
by the starting median for `-sbl .`. Both cases also improved against the
older walker that always reopened eligible parents.

## What changed

* The walker can use full paths for a fifth file before the next descent
  when the parent lookup has at most two components. It counts separators
  in the operand once, after skipping redundant leading `./`, then accounts
  for the current depth. The existing 32-byte path, three-level depth and
  64-byte lookahead limits still apply. Exclusions still use full paths.
* Checking a directory against all its ancestors is costly at depth. The
  walker now counts active frames by the low nine bits of their inode in
  4 KiB of spare workspace. Zero rules out a cycle. On a hit, it still
  checks full device and inode pairs. Counters keep colliding ancestors
  visible when a child is popped. The worst case remains a full scan.
  The x64 image grew by 424 bytes and the ARM64 image by 480 bytes.

Untimed ARM64 traces of the five-file tree show open/close pairs dropping
from 2,753 to 1,473 on tmpfs and from 2,817 to 1,473 on Btrfs. Every version
made 9,665 metadata calls. For the deep tree all four syscall counts stayed
the same on each filesystem. Deep walks also improved with filters enabled.
The five-file filtered intervals include zero on both filesystems.

## Paired measurements

Each row compares the walker at `d511d75` with the updated walker. Times
are milliseconds. The first column per filesystem gives separate medians
before and after. The second gives the median of the 101 within-pair
differences and its [95% sign-test interval](../gaps.py). The two summaries
can disagree under load. Negative paired changes favor the updated walker.

| Tree / mode | tmpfs medians | tmpfs paired change | Btrfs medians | Btrfs paired change |
|---|---:|---:|---:|---:|
| lab/apparent | 8.036 → 7.376 | -0.107 [-0.235, +0.099] | 5.054 → 5.022 | -0.030 [-0.052, -0.016] |
| one/apparent | 6.610 → 6.742 | -0.010 [-0.084, +0.055] | 10.232 → 10.104 | -0.084 [-0.188, -0.025] |
| one/allocated | 6.779 → 6.910 | -0.021 [-0.094, +0.063] | 9.995 → 9.809 | -0.125 [-0.196, -0.085] |
| three/apparent | 4.221 → 4.210 | -0.033 [-0.054, +0.000] | 6.487 → 6.428 | -0.027 [-0.066, +0.007] |
| four/apparent | 3.593 → 3.585 | -0.003 [-0.018, +0.008] | 5.632 → 5.592 | -0.038 [-0.051, -0.015] |
| five/apparent | 3.497 → 3.407 | -0.095 [-0.106, -0.088] | 5.251 → 5.088 | -0.160 [-0.174, -0.147] |
| five/allocated | 3.480 → 3.391 | -0.094 [-0.103, -0.086] | 5.320 → 5.160 | -0.160 [-0.180, -0.127] |
| five/filtered | 3.238 → 3.238 | +0.002 [-0.006, +0.007] | 4.871 → 4.898 | +0.011 [-0.004, +0.030] |
| five-two/apparent | 3.535 → 3.492 | -0.050 [-0.069, -0.042] | 5.374 → 5.276 | -0.102 [-0.140, -0.052] |
| five-prefix/apparent | 3.722 → 3.711 | +0.002 [-0.011, +0.014] | 5.641 → 5.590 | -0.033 [-0.056, -0.016] |
| six/apparent | 3.273 → 3.257 | -0.011 [-0.020, +0.002] | 5.194 → 5.255 | -0.044 [-0.147, +0.003] |
| deep/apparent | 13.203 → 12.854 | -0.328 [-0.499, -0.159] | 20.751 → 20.156 | -0.303 [-0.457, -0.192] |
| deep/allocated | 13.590 → 12.885 | -0.447 [-0.574, -0.347] | 19.881 → 19.899 | -0.374 [-0.599, -0.194] |
| deep/filtered | 13.223 → 12.967 | -0.319 [-0.454, -0.179] | 18.955 → 18.718 | -0.181 [-0.308, -0.111] |
| deeper/apparent | 21.443 → 20.569 | -0.917 [-0.958, -0.879] | 32.537 → 31.237 | -0.989 [-1.107, -0.837] |

The lab tree has 128 directories of 128 files. The other trees use
[the mixed fixture](../du-next/run.py), 64 parents with 128 entries each.
Names one through six give the number of regular files between directories
in creation order. Each subdirectory contains a leaf. Enumeration order
depends on the filesystem. Five-two adds one level above the parents.
Five-prefix passes `x/x/x/x/x/y` as the operand, so a shallow frame has
many components to resolve. All other operands are `.`. Deep and deeper
repeat the one-file case below 36 and 110 extra levels, respectively.
Apparent uses `-sbl`, allocated uses `-skl`, and filtered uses
`-sbl --exclude=dir012 --exclude=leaf` to prune both directories and files.

## Earlier gains and rejected alternatives

Each probe used 41 pairs with `-sbl`. In the early rows the first walker
is from `56cc08d`, before lookahead, and the second is the updated walker.
The one-file and four-file savings persist. In the other rows the first
walker is from `d511d75` and the second changes only one decision.

* Fixed-five raises the cutoff to five for every shallow parent. Resolving
  the short but multi-component operand repeatedly cost 6.8% on tmpfs
  and 5.0% on Btrfs. This motivated the component limit.
* All-depths removes the path and depth limits on the original four-file
  heuristic. Repeated full-path resolution cost 3.9% and 2.8% in the deep
  case. Keeping relative lookups and speeding up cycle checks helped here.

| Probe / tree | tmpfs medians | tmpfs paired change | Btrfs medians | Btrfs paired change |
|---|---:|---:|---:|---:|
| early/one | 10.070 → 8.925 | -0.722 [-1.056, -0.335] | 10.853 → 9.954 | -0.752 [-0.824, -0.649] |
| early/four | 3.700 → 3.574 | -0.136 [-0.140, -0.118] | 5.792 → 5.612 | -0.184 [-0.216, -0.136] |
| early/five | 3.457 → 3.386 | -0.075 [-0.090, -0.052] | 5.331 → 5.188 | -0.123 [-0.232, -0.068] |
| fixed-five/five | 3.943 → 3.989 | -0.044 [-0.093, +0.087] | 5.472 → 5.222 | -0.178 [-0.292, -0.103] |
| fixed-five/five-prefix | 3.691 → 3.942 | +0.250 [+0.221, +0.274] | 6.219 → 6.454 | +0.314 [+0.212, +0.489] |
| early/deep | 11.346 → 11.228 | -0.300 [-0.475, -0.015] | 15.630 → 15.205 | -0.335 [-0.520, -0.117] |
| all-depths/deep | 10.821 → 11.220 | +0.423 [+0.284, +0.478] | 15.638 → 16.003 | +0.431 [+0.328, +0.592] |

## Correctness

The [walker tests](../../bootstrap/tools/odu/check_walk.py) passed 1,179
GNU du comparisons per target on each filesystem, including all 110 shared
cases. The new cases cover hard-link ordering, visible rows and totals,
exclusions, long and multi-component operands, and one spare descriptor.
A collision case nests two real directories with matching low inode bits
and links back to the parent. On both filesystems it caught two deliberate
faults in temporary builds, treating every bucket hit as a cycle and
clearing the whole bucket on pop. Standalone parity also matched 110/110
on native x64 and ARM64 under QEMU.

## Reproduction

The [runner](run.py) extracts the Linux x64 compiler, its checksum manifest
and common sources from `d511d75b8c2dd9f59035c51e50b47053e350413f` in local
Git history. It verifies the seed, then changes only the walker source.
[Tmpfs](tmpfs.json) and [Btrfs](btrfs.json) include hashes, per-pair order
(`b` or `a` first), raw nanoseconds including two discarded warmup pairs
per job, and ARM64 syscall counts. Seed 38329 shuffles the two executions
in each pair. Timing spans process creation through output collection.
Every execution must succeed with empty stderr and match GNU du 9.12
stdout. GNU du runs again after each job.

These were warm trees on logical CPU 14 of a shared Ryzen AI Max+ 395.
Concurrent load, serial correlation, filesystem order and multiple
comparisons limit confidence in small effects. The intervals describe
individual jobs. QEMU supplied correctness checks and traces only.

From the repository root on Linux x64 with GNU coreutils and Python 3.11+,
choose an available CPU and executable temporary directories on the desired
filesystems. Set `QEMU_AARCH64` to the absolute emulator path or omit
`--qemu` to skip traces. Redirect the JSON outside the source tree.

```sh
disk=$(mktemp -d "$HOME/oil-walk.XXXXXXXX")
TMPDIR=/tmp python3 -B -m bench.walk-followup.run --core 14 --qemu "$QEMU_AARCH64" > /tmp/walk-tmpfs.json
TMPDIR="$disk" python3 -B -m bench.walk-followup.run --core 14 --qemu "$QEMU_AARCH64" > /tmp/walk-disk.json
TMPDIR=/tmp bootstrap/tools/odu/verify.sh
TMPDIR="$disk" bootstrap/tools/odu/verify.sh
rmdir "$disk"
python3 -B bench/standalone_parity.py --tool odu
python3 -B bench/standalone_parity.py --tool odu --target linux-arm64
```
