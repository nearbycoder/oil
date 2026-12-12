# Did the freestanding directory walks slow down?

**The large increases in the published medians did not recur on identical
inputs.** Across 1,024 adjacent revision pairs, median wall-time changes
ranged from −1.27% to +1.35%. All eight individual 95% intervals include
zero. Small changes remain possible. These runs cannot identify what
changed between the two historical measurements.

## Which binaries ran

The [earlier report](../../results/history/freestanding-recovery-3.json)
and [later report](../../results/freestanding.json) were published together
at `baaa98cbc68acff85568d5a155c71ad84e417c55`. The source revisions
precede publication. Reading the live report *at* either source revision
would select an older build.

| Linux x64 | Earlier | Later |
|---|---|---|
| Source | `e3054759d8b0ba52b401adb38fde8b24b86e8359` | `caa5c3639a8efce0195747da5e53b15411227d4c` |
| ofd bytes and SHA-256 prefix | 158,143 · `dd058fd0c4d7` | 173,053 · `50ed187fccad` |
| odu bytes and SHA-256 prefix | 79,339 · `5d1c8c8e9343` | 83,335 · `388490eeff72` |

The [runner](run.py) reads exact local Git objects with lazy fetching
disabled. It checks each seed against its manifest and report, checks
`oil.oil`, reproduces the seed byte for byte, then builds the ordered,
hash-checked sources with that compiler. It uses the common `check --json`
and the original build flags. The earlier compiler treats `--all` as a
filename, and opt-in `--must-use` reports discarded results in the later
tools. Neither option was part of the published builds. Both revisions
must match the published ELF sizes and full digests before timing.
The [raw record](raw.json) contains those identities, all four commands,
warmups, observations and results.

## Published and controlled wall times

The original runs were on CPU 6 at different times, with 31 rounds each.
The table shows the unpaired wall medians in milliseconds.

| Task | Command | Earlier | Later | Change |
|---|---|---:|---:|---:|
| allfiles | `ofd -j 1 -H -I -t f '' .` | 2.3627 | 6.3331 | +168% |
| find | `ofd -j 1 -H -I -t f -e rs '' .` | 1.2368 | 6.1160 | +395% |
| usage | `odu -skl .` | 5.1202 | 15.3218 | +199% |
| apparent | `odu -sbl .` | 5.8195 | 14.7677 | +154% |

The new control uses one warm tree per filesystem on shared CPU 9.
The first two timing columns are separate medians. The changes are medians
of **later minus earlier within each pair**, with percentages relative to
that pair's earlier time. Negative favors the later build. Brackets give
individual 95% sign-test intervals. There were no wall-time ties.

| Filesystem | Task | Earlier ms | Later ms | Paired ms [95%] | Paired % [95%] | Later faster / slower |
|---|---|---:|---:|---:|---:|---:|
| tmpfs | allfiles | 4.5288 | 4.5653 | +0.0520 [−0.1355, +0.1695] | +1.35 [−2.90, +3.41] | 60 / 68 |
| tmpfs | find | 4.5241 | 4.5537 | −0.0660 [−0.1941, +0.1004] | −1.27 [−4.13, +2.30] | 69 / 59 |
| tmpfs | usage | 12.4791 | 12.6180 | +0.1640 [−0.0554, +0.2879] | +1.34 [−0.43, +2.20] | 55 / 73 |
| tmpfs | apparent | 12.6298 | 12.5701 | +0.1120 [−0.0852, +0.2486] | +0.91 [−0.64, +2.12] | 60 / 68 |
| Btrfs | allfiles | 1.7518 | 1.7175 | −0.0076 [−0.0204, +0.0127] | −0.46 [−1.14, +0.79] | 68 / 60 |
| Btrfs | find | 1.6380 | 1.6348 | +0.0027 [−0.0217, +0.0391] | +0.16 [−1.40, +2.50] | 62 / 66 |
| Btrfs | usage | 13.8431 | 13.8324 | −0.0418 [−0.1676, +0.0524] | −0.32 [−1.18, +0.41] | 69 / 59 |
| Btrfs | apparent | 13.8027 | 13.8078 | −0.0132 [−0.1045, +0.0843] | −0.10 [−0.81, +0.65] | 66 / 62 |

Order mattered. On tmpfs `find`, the later build's median paired change
was −10.13% when it ran second and +6.78% when it ran first. The
[verifier](verify.py) also averages the two order-specific median differences
in each eight-round block and computes a sign interval over the 16 block
estimates. All eight of those intervals include zero too. For example,
tmpfs `find` gave −0.1270 ms [−0.2124, +0.0193]. The CPU-time intervals
in the raw record also all include zero.

## Procedure and limits

- Both builds walked the same 128 × 128 files from
  [the suite fixture](../../run.py) on each filesystem. Paths and contents
  hashed identically across trees. Both versions returned 65,024 allocated KiB and
  1,040,384 apparent bytes. The original reports omit the filesystem.
  This host enumerated the tmpfs entries in reverse creation order and
  Btrfs entries in creation order. The two filesystem runs were sequential,
  so their absolute times cannot isolate a filesystem effect.
- The harness pinned itself and its children to logical CPU 9 on an AMD
  Ryzen AI Max+ 395, with SMT sibling 25 available to other work. On
  12 December 2026 UTC the timed rounds ran from 19:45:02 to 19:45:16 on
  tmpfs and 19:45:18 to 19:45:30 on Btrfs. One-minute system load ranged
  from 10.24 to 10.56 and from 10.53 to 10.66 respectively. Each round
  records a Unix timestamp and the 1, 5 and 15 minute load averages.
- Two warmup pairs per task preceded 128 measured pairs. Seed 73547
  shuffles tasks within rounds and balances first positions four each in
  every eight rounds. No samples were removed. Each launch has a fresh
  Bubblewrap namespace with the same read-only tree and published paths.
  Setup is outside [the original meter](../../meter.c). It times fork
  through child exit with a monotonic clock, stdin and stdout on
  `/dev/null`, and requires successful exit. The recorded columns are
  wall and CPU nanoseconds converted from the meter's milliseconds,
  peak RSS in KiB and exit status.
- Before and after timing, native output had to match the fixture byte
  for byte after sorting only the `ofd` lines, retaining duplicates and
  terminators. The 16 untimed QEMU ARM64 checks used the same trees.
  Unsorted output hashes also matched across versions and targets on
  each tree. All parity checks required exit zero and empty stderr.
  Timed stdout was discarded as in the published suite.
- Load, cache state and correlations can affect the intervals. They have
  no multiple-comparison adjustment. Both compiler and program sources
  changed. These controls cover warm Linux x64 walks only and cannot
  attribute a difference to a particular edit or establish cold-cache
  or native ARM64 performance.

## Reproduce locally

From the repository root, audit the saved data and exercise rejection
tests with Python 3.11+. With the original reports in place this needs
neither Git history nor a compiler. If a report has since moved, the
verifier looks up the pinned publication locally with `git show`.

```sh
python3 -B -m bench.agent.walk-controls.verify
python3 -B -m unittest bench.agent.walk-controls.test_verify bench.agent.regression.test_compare
```

To repeat the full run, use Linux x64 with CPU 9 available, local Git
history, Clang, Bubblewrap, GNU stat and qemu-aarch64. The example assumes
an executable tmpfs at `/tmp` and a Btrfs checkout. Supply the two scratch
directories in that order. Set `QEMU_AARCH64` and `QEMU_LIB` for a local
unpacked emulator. The harness cleans up both trees.

```sh
(
  set -eu
  result=$(mktemp)
  python3 -B -m bench.agent.walk-controls.run --scratch /tmp bench/agent/walk-controls \
    --qemu "${QEMU_AARCH64:-qemu-aarch64}" --qemu-lib "${QEMU_LIB:-}" > "$result"
  python3 -B -m bench.agent.walk-controls.verify "$result"
  printf '%s\n' "$result"
)
```
