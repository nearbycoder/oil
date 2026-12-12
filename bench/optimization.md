# Oil performance investigations

## Self-hosted commands

The [first Linux x64 run](results/history/freestanding-first.json) trailed
Blood on all eleven medians. The [latest three runs](README.md#self-hosted-tools-on-linux-x64)
led Blood on all 33 task medians and the native commands on 32. The
[site](https://nearbycoder.github.io/oil/#benchmarks) retains the earlier
measurements. Each result describes a particular workload and host.

**Allocated disk space remains close.** In [run 2](results/history/freestanding-parity200-2.json),
the wall median for odu was 0.0499 ms higher than GNU du. Subtracting the
two tools' times *within each round* instead gave a median difference of
−0.7402 ms and a 95% sign-test interval of −0.9937 to −0.4346 ms. GNU du
had the lower overall median. Oil won 28 of 31 paired rounds. Sorting each
tool independently can select different rounds as the two medians. Both
comparisons matter when the filesystem varies between rounds. Test more
filesystems before generalizing.

**Pipes need separate measurements.** [The GNU comparison](streams.md)
shows remaining gaps for line and byte counting and byte selection.
Digit deletion consistently used more CPU in otr, even with the lower
wall-time medians. Investigate the cost of packing surviving bytes and
compare pipe delivery against a resident input buffer before changing
the scanner. Keep output checks ahead of every timing pass.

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
