# PERF-2 · Disk launch order

**Oil won all 16 first-launch comparisons on shallow trees.** Across
all trees, 55 of 72 first-launch intervals favored Oil, nine favored a
peer and eight included zero. The [paired results](results.md) cover
two runs of allocated KiB and apparent bytes on warm Linux x64 trees.
[Raw evidence](raw.json) includes every launch in order, both warmups,
the command arrays, observed output, exit checks, build reports and
fixture identities.

## Where order mattered

On the shallow tmpfs tree, all eight comparisons where Oil launched
earlier than the named peer favored Oil. The [release study](../commands-passes/v0.2.0/nine/orders.md)
found eight losses on the same tree. The Oil image is unchanged.
The different mix of surrounding commands, output capture and host
conditions limit what this reversal tells us about the walker.

**GNU du won all eight balanced comparisons with hard-link deduplication.**
Its advantage ranged from 0.40 to 1.23 ms across both modes, runs and
filesystems. It also won all eight earlier-launch comparisons. Requiring
Oil to start ahead of both peers left one of those intervals inconclusive.
Counting each name on those same trees (`-l`) favored Oil in all eight
balanced comparisons against GNU du.

**Blood won both balanced deep-tree comparisons on tmpfs in run 2.**
Oil took an extra 2.72 ms for allocated KiB and 3.65 ms for apparent
bytes at the paired median. The corresponding run 1 intervals included
zero. On Btrfs, both deep-tree modes favored Oil in both balanced runs.

On the million-entry tmpfs tree, all eight first-launch intervals favored
Oil. Median first-launch differences ranged from −84.64 to −27.35 ms.
The one-minute load peaked at 33.77 in the first million-entry test and
133.59 in the second. Treat the two runs separately.

## What ran

- The [collector](run.py) extracts the candidate from local commit
  `242765562d7962ede8e498309593a8407053fd73`. It checks the Linux x64
  [v0.2.0 seed](../../../docs/releases/v0.2.0.md) against the manifest and
  [PERF-1 pins](../perf-baseline/evidence.json). It checks and builds
  `bootstrap/oil.oil` with that seed and repeats with the first stage.
  The resulting 323,465-byte compilers share SHA-256
  `e595e0c9cd0ce5132713349e077a7470ae0c1c3165b08ab4a5da3bad16715ef0`.
- The **rebuilt compiler** checks and builds [odu](../../../bootstrap/tools/odu/)
  with ordinary flags and with `--must-use --strict-borrows`. Both use
  `check --json --all` before `build`, the default target `linux-x64`, and
  the same ordered files from `bootstrap/` listed in `plan.sources`.
  Both images match the 83,579-byte release image with SHA-256
  `cc0f4eb7add77126eefc57ed51405db99200489349489af73e2feb24122822cb`.
  Only the strict copy is timed. Each image has its own preflight and
  postflight checks. Build durations in `builds` are single observations
  of the build command, separate from checks and walks.
- Blood **bdu 0.1.1** uses `-j 1`. GNU **du 9.12** and Oil use the same
  mode and operand without that prefix. Both peer executable hashes and
  versions must match PERF-1. All programs run from executable tmpfs with
  just `LC_ALL=C`, stdin from `/dev/null` and the fixture as working
  directory. Each operand is `.`.
- The shared Linux 7.2.10 host has an AMD Ryzen AI Max+ 395 with 32
  logical CPUs. The collector ran with Python 3.14.8.
  The driver, meter and commands share logical CPU 9. Its sibling 25
  remained available to other work. The governor was `powersave`.
  [Collection windows](results.md#collection-windows) give UTC times
  and the range of one-minute system load at round starts.

## Trees and expected totals

The [generator and independent filesystem checks](fixtures.py) use a
private temporary directory per tree. Counts exclude the root. Depth
counts directory components below the root.

| Tree | Filesystems | Depth | Directories | File names | File inodes | Names per inode |
|---|---|---:|---:|---:|---:|---:|
| Shallow | tmpfs, Btrfs | 1 | 128 | 16,384 | 16,384 | 1 |
| Deep | tmpfs, Btrfs | 128 | 128 | 16,384 | 16,384 | 1 |
| Linked | tmpfs, Btrfs | 1 | 128 | 16,384 | 4,096 | 4 |
| Million | tmpfs | 1 | 1,000 | 999,000 | 999,000 | 1 |

The shallow tree repeats the [release recipe](../../run.py) and its content
hash. Under `pkgIII`, file `partJJJ` has extension `rs`, `md`, `oil` or
`txt` selected by `(i + j) % 4` and contains `(11*j + i) % 128` copies
of `x`. Both indexes start at zero. Deep puts the packages in a chain.
Linked uses the same shallow paths and contents. For package offset
`d = i % 4`, link part `j` to part `(j + 35*d) % 128` in package `i - d`
when `d` is nonzero. This preserves every length and crosses directories.
The million-entry control uses the same 1,000 × 999 file layout as the
[listing study](../million-walk/). Here part zero in each directory
contains `1 + i % 128` copies of `x` and the other files are empty.
This gives both disk modes a nonzero total at modest space cost.

Before launching, the driver requires two consecutive matching inspections.
It verifies directory counts, regular files, lengths, contents, link counts
and device/inode equality for every alias. The SHA-256 covers relative
file path, NUL, payload and NUL in ascending package and part order.
The final inspection must reproduce the input and allocation. No tool
provides the oracle.

| Mode | Quantity | Hard links |
|---|---|---|
| `-skl` | Allocated KiB | Count each name |
| `-sbl` | Apparent bytes | Count each name |
| `-sk` | Allocated KiB | Count each inode once on the linked tree |
| `-sb` | Apparent bytes | Count each inode once on the linked tree |

For allocation, add the root and directory `st_blocks` to the selected
file blocks, then round up once from 512-byte units to KiB. For apparent
size, sum the selected regular files' byte lengths. Multiply only the file
contribution by four when counting all names on the linked tree. The
expected stdout is the decimal total, a tab, a period and LF. Any mismatch,
nonzero exit, signal or diagnostic stops collection.

## Pairing and limits

The second run reverses the fixture order and creates fresh trees. Each
mode gets two warmups in opposite launch orders, then 360 measured
rounds on shallow trees or 36 on the other trees. Each block of six uses
all permutations of strict Oil, Blood and GNU once per mode. Mode order
is also shuffled within each round. Seeds start at 73547 and 868660 plus
the zero-based position in the first run's fixture list. No measured
samples were trimmed or retried.

The [release meter](../../meter.c) times from before fork through wait
with a monotonic clock. This includes executable startup and output.
CPU and peak RSS come from the child via `wait4`. A successful meter
requires normal child exit zero. We retain that implied status and require
exactly one meter line on stderr. Direct checks record the child's status.
Unlike the [release runs](../commands-passes/v0.2.0/), the collector
captures even timed stdout through a pipe. It runs in the private fixture
directory without a mount namespace. Round arrays hold Unix time in ns,
load and triples of launches. Each triple starts with mode and order,
followed by samples in that order. The columns are in `plan.columns`.
`O`, `B` and `N` mean strict Oil, Blood and native. `D` is the ordinary
Oil build used in the untimed checks.

The [audit](verify.py) uses the [release estimator](../commands-options/verify.py)
for within-round Oil minus peer wall time. **Earlier** includes Oil second
when the named peer is third. **First** requires Oil ahead of both peers.
Each block estimate averages the earlier and later medians within that
block. The [sign intervals](../regression/compare.py) use exact binomial
ranks for the median. An interval touching zero is inconclusive. Six
blocks give a wide interval spanning their extrema. The individual 95%
intervals assume independent observations with a common median. Rounds
can be correlated and there is no correction for multiple comparisons.

All walks reuse already inspected metadata and follow untimed checks.
The study interleaves disk modes on the same tree. The release campaign
also interleaved unrelated commands. No caches were flushed and the CPU
was shared. These observations cannot isolate a cache mechanism, prove
a compiler speedup, or predict cold storage, other hosts or ARM64 results.

## Verify or repeat

From the repository root with Python 3.11+, audit offline without compiling
or walking large trees. The tests also exercise small real hard links,
allocation rounding, failures, corrupted records and changed launch orders.

```sh
python3 -B -m bench.agent.disk-03.verify
python3 -B -m unittest bench.agent.disk-03.test_verify
```

To replay, use Linux x64 with CPU 9 available, the pinned Git objects,
executable tmpfs, Btrfs scratch, GNU stat, Clang 23.1.3 and the exact
peer executables. The shared host probe also queries `bwrap --version`.
Place GNU du first on PATH and set `BLOOD_DIR` to the directory containing
the [pinned bdu](../../blood-linux-x86_64.json). The checks require the
same Clang-built meter hash. This example assumes the checkout is on
Btrfs. Change `scratch` to an existing Btrfs directory otherwise.

```bash
set -euo pipefail
export TMPDIR=/tmp BLOOD_DIR="$PWD/out/wave5/blood12"
scratch="$PWD"
m=bench.agent.disk-03
python3 -B -m "$m.run" --disk "$scratch" --small
python3 -B -m "$m.run" --disk "$scratch"
```

The first command checks the six smaller fixtures without timing.
The second includes the million-entry tree. Collection creates one
fixture at a time and removes it before writing that fixture's results.
The smaller trees require 1 GiB each of free space and available memory.
The million-entry tree runs only on tmpfs with at least 8 GiB each free
and available. The driver also requires 100,000 spare inodes beyond the
fixture on filesystems reporting a fixed supply. The million-entry tree
uses substantial inode and directory memory even with tiny payloads.

Use a new path to time both runs. An interrupted recording is incomplete
and fails the audit. Verification checks internal consistency and cannot
authenticate historical timing or host conditions.

```bash
out=$(mktemp -d)
python3 -B -m "$m.run" --disk "$scratch" --collect "$out/raw.json"
python3 -B -m "$m.verify" --render "$out/raw.json" > "$out/results.md"
(cd "$out" && sha256sum raw.json results.md > SHA256SUMS)
```
