# Oil performance investigations

## Self-hosted commands

The [first Linux x64 run](results/history/freestanding-first.json) trailed
Blood on all eleven medians. The [latest three runs](README.md#self-hosted-tools-on-linux-x64)
placed Oil ahead of Blood and the native commands on all 33 task
medians each. The [site](https://nearbycoder.github.io/oil/?suite=pure#benchmarks)
retains earlier measurements. Each result describes a particular workload and host.

### Remaining costs

On the [caa5c363 build](README.md#self-hosted-tools-on-linux-x64), Oil
finished later in 81 paired rounds against Blood and 44 against the
original commands. Of the 81 losses, 30 came from file discovery and
16 from numbered search. Of the 44 losses, 33 came from disk accounting.
The [prior series](README.md#before-native-fixed-arrays) had 34 and 27
losses respectively. The host was busy during the new study. Test both
builds side by side before assigning a slowdown to a compiler change.

The [mixed directory study](du-next/) found regressions on deep trees and
runs of five files. The [follow-up](walk-followup/) compared the two walkers
under the same seed in 101 shuffled pairs. Deep walks improved by 2.5% on
tmpfs and 1.5% on Btrfs. Five-file runs improved by 2.7% and 3.0%. File
filters made the five-file difference inconclusive.

Apparent disk usage had the only slower median in the earlier records series.
The [first run](results/history/freestanding-values-1.json) measured
7.378 ms for odu, 7.066 ms for bdu and 6.836 ms for du. In individual
paired rounds that same run, Oil completed sooner than bdu 21 of 31 times
and sooner than du 20 of 31 times. Independent medians and paired counts
can disagree when the time to scan the tree varies across rounds.
Across all three batches, Oil led in 79 of 93 rounds against bdu and 76
against du. Keep both statistics and measure the metadata path across
filesystems before attributing the change to a code regression.

The self-contained ojq executable grew from 334,186 to 365,356 bytes.
The 30,800-byte jq executable loads shared libraries, so file size alone
understates its installation cost.

### Compiler changes

[Integrated measurements](order-followup/#integrated-compiler) cover the
new type checker and forward index together. A [source representation
experiment](agent/) measures model tokens separately from compilation
and verifies executable identity.

Between `56cc08d` and `42c141f` the x64 compiler gained generic functions
and grew by 2,016 bytes. It now computes diagnostic offsets on failure,
skips metadata lookups on scalar-only calls and emits function entry and
exit instructions as little-endian words. The lexer classifies each byte
once and looks ahead only for punctuation.

[Generated programs](language/) compiled in 33.9% to 49.2% less time with
dependencies first and 33.1% to 46.9% less with callers first. The remaining
[order cost](language/#declaration-order) is 4.1% to 8.8% on this machine.
[Oil, ojq and the Crude gallery](compile-apps/) took 30.47% to 34.14% less
time to compile in the repeat run. The first run had seven slower pairs
under higher load. Both compilers produced identical application images.

## Input delivery

Five commands now use a [shared reader](../bootstrap/lib/streams/bulk.oil).
After a short read of at most 4 KiB, it offers the CPU to the writer
before reading again. If another small read follows, it backs off for
15 reads. This reduces handoffs on a shared CPU. Larger reads bypass the
hint. The x64 runtime also accelerates full blocks of byte counts and
masks on AVX2 hosts, retaining the fallback for other CPUs. The
[packed compactor](../bootstrap/README.md#packed-workspace-bytes) lets
otr remove arbitrary sets of bytes in one forward pass.

For inherited regular stdin, [owc](../bootstrap/tools/owc/) can use the
current position and the end of a stable file to count remaining bytes.
It leaves the descriptor at EOF after counting and reads through
pipes normally. For disk accounting, odu uses a smaller metadata result
when timestamps are unnecessary.

[The experiment](delivery.py) rebuilt both Oil revisions and interleaved
them with GNU tools on the same host. It checked stdout and status before
timing, shuffled tasks and tool order, discarded two warmups and retained
31 measured rounds. The reader ran on logical CPU 6. The pipe writer used
CPU 6 or 4. File input used the same 2,752,554 bytes in tmpfs. Each disk
tree had 128 directories of 128 files. The wall clock includes fork and
exec. Output went to the null device.

Medians are milliseconds. **Saved** compares [7f9f3da](results/history/delivery-seek.json)
with the previous build at [dcfa2a7](https://github.com/nearbycoder/oil/tree/dcfa2a7).
A positive percentage favors the new build. The last column is the 95%
sign-test interval for the paired difference in milliseconds, new minus
old. Negative differences favor the new build. These are individual
intervals with no adjustment for multiple comparisons.

| Input | Command | Previous | New | GNU | Saved | Paired difference (ms) |
|---|---|---:|---:|---:|---:|---:|
| One CPU | `owc -l` | 2.3038 | 1.0503 | 2.2689 | +54.4% | -1.3441 to -1.1754 |
| One CPU | `owc -c` | 2.2728 | 1.0604 | 2.2666 | +53.3% | -1.2560 to -1.1283 |
| One CPU | `ocut -d, -f2` | 2.0537 | 1.6619 | 2.3818 | +19.1% | -0.4183 to -0.2911 |
| One CPU | `ocut -b 1-8` | 2.1908 | 1.4527 | 2.0356 | +33.7% | -0.8169 to -0.6426 |
| One CPU | `otr -d 0-9` | 2.0387 | 1.6655 | 2.0668 | +18.3% | -0.4201 to -0.3825 |
| Two CPUs | `owc -l` | 0.9608 | 0.9393 | 1.1695 | +2.2% | -0.0401 to +0.0046 |
| Two CPUs | `owc -c` | 0.9596 | 0.9803 | 1.1009 | -2.2% | +0.0025 to +0.0651 |
| Two CPUs | `ocut -d, -f2` | 0.9808 | 0.9479 | 1.6862 | +3.4% | -0.0812 to +0.0221 |
| Two CPUs | `ocut -b 1-8` | 0.9974 | 0.9663 | 1.0908 | +3.1% | -0.0985 to +0.0220 |
| Two CPUs | `otr -d 0-9` | 1.3379 | 0.8791 | 0.9820 | +34.3% | -0.4930 to -0.3325 |
| Regular file | `owc -l` | 0.2743 | 0.2635 | 0.4701 | +3.9% | -0.0305 to +0.0046 |
| Regular file | `owc -c` | 0.2908 | 0.0992 | 0.2473 | +65.9% | -0.2491 to -0.1386 |
| Regular file | `ocut -d, -f2` | 0.9421 | 0.8834 | 1.5911 | +6.2% | -0.1221 to -0.0069 |
| Regular file | `ocut -b 1-8` | 0.7004 | 0.6822 | 1.0024 | +2.6% | -0.0707 to +0.0454 |
| Regular file | `otr -d 0-9` | 1.2624 | 0.8575 | 1.0109 | +32.1% | -0.4339 to -0.3520 |
| tmpfs | `odu -skl` | 10.8561 | 10.5503 | 11.5235 | +2.8% | -2.1953 to +1.9958 |
| tmpfs | `odu -sbl` | 11.1961 | 9.2364 | 11.9878 | +17.5% | -2.9668 to +1.2302 |
| Btrfs | `odu -skl` | 9.5171 | 12.2738 | 10.9336 | -29.0% | -0.6846 to +3.1698 |
| Btrfs | `odu -sbl` | 9.9678 | 9.6369 | 11.1994 | +3.3% | -1.9375 to +0.5189 |

**Where it helped.** All five shared-CPU pipe tasks improved. Digit
deletion also improved with a separate writer and on a regular file.
The [intermediate experiment](results/history/delivery-flow.json) at
dd9bb74 exposed a remaining cost for byte counting on regular stdin.
The seek change reduced that median to 0.0992 ms in the final study.

**Where to look next.** With the writer on a different CPU, byte counting
took 2.2% longer than the old Oil build. Measure the price of unsuccessful
yields on different pipe sizes and CPU placements. Allocated space on
Btrfs took 12.2738 ms against 10.9336 ms for GNU du and 9.5171 ms for the
old build. All four disk intervals span zero. Repeat on controlled warm
and cold filesystems before attributing the difference to metadata layout.
These results do not establish hardware ARM64 performance.

Reproduce with the two commits in local Git history, Clang for the meter,
GNU coreutils and two available CPUs. Put the second tree on another
filesystem with `--disk` if needed. Use `--before-seek` for the
intermediate comparison. The verification checks executable hashes
against the corresponding three-way and pipe studies.

```sh
TMPDIR=/tmp python3 bench/delivery.py --reader 6 --writer 4 >out/delivery.json
python3 -m unittest discover -s tests -p test_delivery.py
```

### Earlier allocated-space result

In [run 2](results/history/freestanding-parity200-2.json),
the wall median for odu was 0.0499 ms higher than GNU du. Subtracting the
two tools' times *within each round* instead gave a median difference of
−0.7402 ms and a 95% sign-test interval of −0.9937 to −0.4346 ms. GNU du
had the lower overall median. Oil won 28 of 31 paired rounds. Sorting each
tool independently can select different rounds as the two medians. Both
comparisons matter when the filesystem varies between rounds. Test more
filesystems before generalizing.

### Prior work on the five tools

| Workload | Earlier bottleneck | Change to investigate or reuse |
|---|---|---|
| [Numbered search](../bootstrap/tools/ogrep/README.md) | Locating both ends of a matching line and formatting individual digits | Check two 64-byte windows, pack pairs of decimal digits and batch output. Resume the ordinary scan for longer records. |
| [File listing](../bootstrap/tools/ofd/README.md) | Repeated copying and sorting of names | Read packed names and stream large listings in 32 KiB batches. |
| [Disk usage](../bootstrap/tools/odu/README.md) | Repeated path resolution for siblings | Retain the directory used for enumeration during sibling metadata lookups. Preserve per-entry accounting and a path fallback. |
| [JSON extraction](../bootstrap/tools/ojq/README.md) | Building intermediate values to project simple fields | Scan pages directly for supported shapes. Fall back to ordinary evaluation for other records. |
| [Numeric fields](../bootstrap/tools/oawk/README.md) | Finding separators one byte at a time | Use delimiter masks for 64-byte spans and check numeric conversion before accumulating. |

The observations measure entire builds. They cannot isolate the contribution
of each change. Two results in the [earlier disk batching study](README.md#earlier-disk-batching-study) deserve particular scrutiny.

* In run 3, numbered search had a 10.24% lower wall median than bgrep,
  but the 95% interval for the median paired difference spanned −0.702
  to +0.314 ms. The ratio of two medians and the median of paired
  differences answer different questions.
* For allocated disk usage against GNU du, Oil finished sooner in 69 of
  93 rounds. The run 2 paired interval included zero. That run also had
  substantial slowdowns across the other commands. Retain it and measure
  independently on other filesystems before extrapolating.

The [self-compilation study](selfhost.md) measures the compiler separately
and checks the resulting bytes. Use `python3 bench/series.py --json` for
command samples summarized by pair, including ties, losses and intervals.

## Earlier hosted commands

On Linux x86-64, the [prior CLI run](results/previous-cli.json) had four
losses in eleven workloads. We changed two engines and ran the full suite
three times. Oil had the lower median wall time than Blood on all eleven
in each run. The native command won one comparison out of 33, GNU du on
allocated space in [run 2](results/previous-dec11-2.json).

These figures cover five Oil frontends with C engines and their dependencies.
They measure end-to-end commands on specific inputs. They cannot rank
the languages in general. We profiled our own code. Blood was a pinned
executable in each test, with no assumptions about its internal algorithms.

This investigation describes the earlier build. The [current measurements](README.md)
retain that build as a separate comparison.

## Measurements

Each cell is a median in milliseconds over 31 shuffled rounds on CPU 6
after two warmups. The last two columns use the same rounds as Oil run 3.
Every command had to match the expected output before timing. Listing
comparisons preserve duplicates and normalize order.

| Workload | Oil prior | Oil 1 | Oil 2 | Oil 3 | Blood 3 | Native 3 |
|---|---:|---:|---:|---:|---:|---:|
| CSV field 3 | 28.537 | 7.995 | 8.054 | 8.633 | 18.826 | 83.551 |
| TSV field 1 | 4.491 | 1.569 | 1.617 | 1.726 | 3.402 | 18.217 |
| All regular files | 2.405 | 1.429 | 1.382 | 1.467 | 1.819 | 5.962 |
| Rust files | 1.674 | 1.365 | 1.346 | 1.364 | 1.611 | 5.741 |

All three new runs used identical executable hashes, arguments and inputs.
The [graphs](https://nearbycoder.github.io/oil/#benchmarks) open on the last
complete run. Inspect [run 1](results/previous-dec11-1.json),
[run 2](results/previous-dec11-2.json) and [run 3](results/previous-dec11-3.json)
for individual samples and resource costs. No per-task selection or pooling
was used. The [paired report](results/history/dec11-gaps.md) compares run 3
with the previous build.

## What changed in oawk

The million-row CSV query entered the interpreter's rule dispatcher
1,000,004 times and called the field constructor 3,000,000 times.
[GoAWK's compiler design](https://benhoyt.com/writings/goawk-compiler-vm/)
shows how to resolve fixed field indices once. The delimiter masks in
[simdcsv](https://github.com/minio/simdcsv#design) suggested scanning
several rows at once.

The [oawk engine](../tools/oawk/engine.h) compiles eligible numeric updates
into a short list of operations. It interprets the first record of a block
and then uses the established scalar types and separators. The SSE2 path
uses masks for separators and record ends in 64-byte windows. A scalar
path handles long records, tails and other CPUs. Operations still run in
source order. The last record, counters and field spelling remain observable
in END. Pipes, patterns, unsuitable separators and unsupported actions keep
the normal interpreter. These tests use single-byte delimiters without
quoted CSV fields.

The new CSV run called the dispatcher 838 times and the field constructor
2,922 times. TSV went from 250,004 to 149 dispatches and 250,000 to 219
field constructions. Tests cover separator positions across a window, NaN
arithmetic, cancellation, missing fields, assignments across files and final
record changes. The fallback for general AWK programs remains important.

## What changed in ofd

The earlier implementation sorted each batch of 1,000 paths. Listing
16,384 regular files used 82,432 path comparisons. The extension filter
used 20,512. [fd 10.5's walker](https://github.com/sharkdp/fd/blob/v10.5.0/src/walk.rs#L114-L265)
buffers small listings for sorting and can switch to streaming by result
count or elapsed time. [ofd](../tools/ofd/discovery.h) now sorts through
1,000 results, then streams in discovery order for larger listings. It
omits fd's time cutoff, so slow small listings can differ in order.

Both large listings now use zero sort comparisons. Linux
[getdents64](https://man7.org/linux/man-pages/man2/getdents.2.html) reads
directory entries in batches. The walker retains a metadata lookup when the
entry type is unknown and skips building paths for rejected leaves when
possible. The Linux host needs a libc exposing getdents64. Tests compare
exact output at 999, 1,000 and 1,001 matches, plus links, multiple roots,
formatting and simulated unknown types.

## What still needs work

- **Disk accounting** is the least reliable lead. On allocated space, odu
  won 20 of 31 rounds against bdu in run 3. The 95% interval for the median
  paired difference spanned −1.189 to +0.146 ms. GNU du won run 2 by
  2.188 ms. Run 3 used 1,888 KiB peak RSS for odu and 1,604 KiB for du.
  An isolated trial delaying path construction improved neither disk
  workload consistently, so it was discarded. Next, separate directory
  enumeration from metadata costs on tmpfs and a disk-backed filesystem.
- **Monitor absolute regressions.** Allocated space, apparent bytes,
  numbered search and JSON names crossed the 5% threshold in run 3. Each
  Oil executable was byte-identical to the prior study. Other participants
  also slowed down. The cause is unresolved. Keep the alerts enabled.
- **Broaden the comparison.** Measure cold starts, pipelines, selective
  AWK programs and ignored trees. Verify on physical ARM64 before making
  claims about performance on another architecture.

## Reproduce the profiles

The optional [profiling script](profile_hosts.py) uses Clang, llvm-profdata,
llvm-cov and the test drivers to count function calls on the benchmark
inputs. It checks output before reporting counts. These instrumented drivers
bypass CLI parsing and stay out of the wall-time measurements. Call counts
can vary with the filesystem and build.

```sh
mkdir -p out
old=$(mktemp -d)
git archive e6f9d87 | tar -xf - -C "$old"
python3 bench/profile_hosts.py --tree "$old" >out/profile-old.json
python3 bench/profile_hosts.py >out/profile-new.json
python3 bench/run.py --cli --fetch-blood --core 6 --runs 31 >out/candidate.json
python3 bench/gaps.py out/candidate.json --details --markdown --require-wins
```

See [the lab method](README.md#track-performance-during-changes) for required
tools, interval assumptions, exit codes and comparison constraints.
