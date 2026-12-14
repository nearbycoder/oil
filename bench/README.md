# Oil benchmark lab

The [Mac app timings](agent/mac-app/) separate checked Oil compilation,
AppKit linking, signing and disk packaging. They also record hidden
window launch, CPU and memory for a plain starter and a Crude variant.

Start with the [Oil v0.3.0 command comparisons](agent/commands-passes/v0.3.0/)
for the five strictly checked self-hosted commands, verified outputs and
disk launch-order results. See also the [Apple silicon pairs](agent/apple-tools/v0.3.0/),
[additional disk](agent/disk-03/) and [stream cases](agent/streams-03/).
Compare [one-shot builds and editor feedback](agent/edit-latency/) with
[running build sessions](agent/build-native03/). The latter measured a 1.25×
speedup for ordered inputs on the large graph. Fresh lock capture erased the gain.

The historical studies below use the compilers,
command implementations and inputs identified in each report.

**12 December 2026 · Linux x86-64 · AMD Ryzen AI Max+ 395 · one logical CPU**

## General commands

[The five frontends](../tools) receive the exact arguments passed to the native
commands. Oil handles CLI logic, and C hosts provide the engines. ojq links
libjq. File discovery and search use PCRE2. Blood uses its own corresponding
flags. [All 735 compatibility scenarios](results/conformance.json) match stdout
and status in this environment, with unordered listings normalized where specified.
Only the eleven tasks below were timed. Lower wall times are better.

| Workload | Oil | Blood | Native | Blood / Oil |
|---|---:|---:|---:|---:|
| [Count, 1 in 17](../tools/ogrep/main.oil) | ogrep 4.361 | bgrep 5.051 | rg 5.468 | 1.16× |
| [Count, 1 in 2](../tools/ogrep/main.oil) | ogrep 4.398 | bgrep 7.790 | rg 9.330 | 1.77× |
| [Numbered lines](../tools/ogrep/main.oil) | ogrep 5.287 | bgrep 5.988 | rg 9.636 | 1.13× |
| [List regular files](../tools/ofd/main.oil) | ofd 4.166 | bfd 4.841 | fd 10.204 | 1.16× |
| [List .rs files](../tools/ofd/main.oil) | ofd 5.312 | bfd 5.793 | fd 11.891 | 1.09× |
| [Allocated KiB](../tools/odu/main.oil) | odu 10.631 | bdu 10.719 | du 10.627 | 1.01× |
| [Apparent bytes](../tools/odu/main.oil) | odu 9.703 | bdu 10.344 | du 10.850 | 1.07× |
| [JSON paths](../tools/ojq/main.oil) | ojq 14.744 | bjq 17.167 | jq 189.065 | 1.16× |
| [JSON names](../tools/ojq/main.oil) | ojq 15.213 | bjq 17.841 | jq 201.213 | 1.17× |
| [Sum TSV column 1](../tools/oawk/main.oil) | oawk 2.331 | bawk 4.360 | gawk 21.041 | 1.87× |
| [Sum CSV column 3](../tools/oawk/main.oil) | oawk 11.168 | bawk 23.455 | gawk 95.077 | 2.10× |

The table shows the last run. [Run 1](results/previous-run1.json),
[run 2](results/previous-run2.json) and [run 3](results/commands.json)
used the same executable hashes, arguments and inputs from
[d3b55c5](https://github.com/nearbycoder/oil/tree/d3b55c5/tools).
Oil recorded the lower median wall time in all 33 comparisons with Blood
and 32 of 33 with native tools. The exception was allocated disk space
in run 3. GNU du took 10.6273 ms and Oil took 10.6308 ms. The paired 95%
interval for Oil minus du spanned −1.0139 to +0.4194 ms.

### Results to watch

These hosted runs used one logical CPU on a busy shared Linux machine.
The one-minute system load was 6.10, 6.02 and 115.98 at the starts of
the three runs and 68.74 after the last. The [last run](results/command-gaps.md)
crossed the 5% slowdown threshold on nine workloads against the
[previous study](results/previous-41df415-3.json). Listing Rust files
took 5.31 ms, up from 1.45 ms. Both comparison tools slowed as well.
The directory walker changed, but these commands still use `-j 1`.
This study cannot isolate the cost of parallel traversal. Compare within
each shuffled round and read the [earlier intervals](results/history/41df415-gaps.md)
before attributing changes to code.

The hosted command measurements used the version banners in
[these sources](https://github.com/nearbycoder/oil/tree/f03ddf779dbc9fdb7da9a382167ee15a8ef98e73/tools).
For ogrep, ofd, odu and ojq, the report verifies the original SHA-256
after restoring that one line in memory. Other changes still fail the
source check. The [self-hosted release runs](agent/commands-passes/v0.2.0/)
verify the actual 0.2.0 binaries separately.

Collect a fresh comparison with `python3 bench/run.py --cli --fetch-blood --runs 31 --core 6`
using an available logical CPU. Check source identities, arguments and medians
with `python3 bench/report.py --cli`. Recreate the comparison with
`python3 bench/gaps.py --baseline bench/results/previous-41df415-3.json --markdown --details`.
Its status is 1 while regression warnings remain active.

## Freestanding Oil

[The self-hosted command build](https://github.com/nearbycoder/oil/tree/7d582fcc47c9f3654b26102ba0b86a703953107e/bootstrap/tools)
uses Oil and direct Linux system calls. The [first measurement](results/history/freestanding-first.json)
is from [5982d60](https://github.com/nearbycoder/oil/tree/5982d60), and
[the packed-byte measurement](results/history/freestanding-packed.json)
is from [0eac3ec](https://github.com/nearbycoder/oil/tree/0eac3ec).
The [integrated run](results/history/freestanding-integrated.json) includes
recursive search, regex matching, AWK interpretation and jq evaluation at
[c46c575](https://github.com/nearbycoder/oil/tree/c46c575). The
[first run with all 735 cases passing](results/history/freestanding-parity.json)
used [869e4fa](https://github.com/nearbycoder/oil/tree/869e4fa). The first
four builds led Blood on 0, 5, 8 and 8 of 11 tasks.

After the packed search, directory and field scanning changes,
[41df415](https://github.com/nearbycoder/oil/tree/41df415) led Blood on
10 of 11 tasks in each of [run 1](results/history/freestanding-tuned1.json),
[run 2](results/history/freestanding-tuned2.json) and
[run 3](results/history/freestanding-tuned3.json). Numbered search trailed
bgrep in every batch.

### Self-hosted tools on Linux x64

[Oil at caa5c363](https://github.com/nearbycoder/oil/tree/caa5c3639a8efce0195747da5e53b15411227d4c/bootstrap/tools)
ran on CPU 6 on 12 December. [Run 1](results/history/freestanding-arrays-1.json),
[run 2](results/history/freestanding-arrays-2.json) and [run 3](results/freestanding.json)
used identical binary hashes and arguments. Each run matched the hosted
study's input and output hashes, including the Blood and native programs.
After checking the outputs, the harness discarded two warmups and recorded 31
shuffled rounds. The table shows run 3 median wall time in milliseconds.

| Workload | Pure Oil | Blood | Native |
|---|---:|---:|---:|
| Count, 1 in 17 | ogrep 4.225 | bgrep 5.648 | rg 6.010 |
| Count, 1 in 2 | ogrep 4.524 | bgrep 7.987 | rg 9.458 |
| Numbered lines | ogrep 5.215 | bgrep 6.239 | rg 9.981 |
| List regular files | ofd 6.333 | bfd 7.059 | fd 13.017 |
| List .rs files | ofd 6.116 | bfd 7.140 | fd 13.289 |
| Allocated KiB | odu 15.322 | bdu 17.583 | du 16.519 |
| Apparent bytes | odu 14.768 | bdu 15.484 | du 15.614 |
| JSON paths | ojq 11.509 | bjq 18.206 | jq 197.328 |
| JSON names | ojq 11.570 | bjq 18.560 | jq 210.140 |
| Sum TSV column 1 | oawk 3.806 | bawk 8.754 | gawk 43.133 |
| Sum CSV column 3 | oawk 12.763 | bawk 25.124 | gawk 100.620 |

Oil had lower medians for wall time, CPU time and peak RSS in all 33
comparisons per peer. It finished first in **942 of 1,023** pairs against
Blood and **979 of 1,023** against native commands. The paired wall-time
intervals favored Oil in 65 of 66 comparisons. Run 3 of apparent disk
usage against GNU du was inconclusive (−1.398 to +0.105 ms). The ojq
binary was 365,356 bytes versus 30,800 for jq, excluding shared libraries.

These were warm inputs on a shared host. The system's one-minute load
was 57.34, 34.51 and 39.56 at the start of each run. All eleven Oil
wall medians in run 3 rose relative to the earlier run below, including
the Rust file listing from 1.237 to 6.116 ms. Both peers also took longer
on that workload. This comparison cannot attribute a change to one
implementation. Use `python3 -B bench/series.py --json` to see every
paired interval or [switch between runs](https://nearbycoder.github.io/oil/?suite=pure#benchmarks).

### Before native fixed arrays

[Oil at e305475](https://github.com/nearbycoder/oil/tree/e3054759d8b0ba52b401adb38fde8b24b86e8359/bootstrap/tools)
ran on logical CPU 6 of an AMD Ryzen AI Max+ 395. [Run 1](results/history/freestanding-recovery-1.json),
[run 2](results/history/freestanding-recovery-2.json) and
[run 3](results/history/freestanding-recovery-3.json) used the same inputs, commands and
executable hashes. Each run checked output, discarded two warmups and
recorded 31 shuffled rounds. The table shows run 3 medians in milliseconds.

| Workload | Pure Oil | Blood | Native |
|---|---:|---:|---:|
| Count, 1 in 17 | ogrep 3.190 | bgrep 4.391 | rg 4.811 |
| Count, 1 in 2 | ogrep 3.943 | bgrep 6.472 | rg 7.885 |
| Numbered lines | ogrep 4.281 | bgrep 5.183 | rg 8.346 |
| List regular files | ofd 2.363 | bfd 2.926 | fd 7.315 |
| List .rs files | ofd 1.237 | bfd 1.606 | fd 5.727 |
| Allocated KiB | odu 5.120 | bdu 6.423 | du 5.983 |
| Apparent bytes | odu 5.819 | bdu 6.671 | du 6.202 |
| JSON paths | ojq 9.328 | bjq 14.549 | jq 162.606 |
| JSON names | ojq 9.490 | bjq 14.615 | jq 169.544 |
| Sum TSV column 1 | oawk 1.850 | bawk 3.420 | gawk 18.047 |
| Sum CSV column 3 | oawk 11.064 | bawk 21.299 | gawk 86.691 |

Oil recorded lower median wall time, CPU time and peak RSS than both
peers in all 33 workload and run combinations. Individual timings varied.
Oil finished sooner in 989 of 1,023 pairs against Blood and 996 against
native commands. The narrowest median lead was 6.17% over GNU du for
apparent size in run 3. The 334,186-byte ojq binary remains larger than
jq's 30,800-byte executable. Sizes exclude shared libraries.

Use `python3 bench/series.py` to audit the paired samples. The [directory
walk study](walk-followup/) isolates the code change on deep trees and
five-file runs. For compile times, see the [application builds](compile-apps/)
and the [forward order comparison](order-followup/).

### Before typed recovery

[Oil at 9ca126d](https://github.com/nearbycoder/oil/tree/9ca126df3940f48675dc3bd4aa0db324a538d126/bootstrap/tools)
ran on logical CPU 6 of an AMD Ryzen AI Max+ 395. [Run 1](results/history/freestanding-generics-1.json),
[run 2](results/history/freestanding-generics-2.json) and
[run 3](results/history/freestanding-generics-3.json) used the same inputs, commands and
executable hashes. Each run checked output, discarded two warmups and
recorded 31 shuffled rounds. The table shows run 3 medians in milliseconds.

| Workload | Pure Oil | Blood | Native |
|---|---:|---:|---:|
| Count, 1 in 17 | ogrep 3.076 | bgrep 4.223 | rg 4.619 |
| Count, 1 in 2 | ogrep 3.862 | bgrep 6.376 | rg 7.819 |
| Numbered lines | ogrep 3.849 | bgrep 4.714 | rg 7.632 |
| List regular files | ofd 1.396 | bfd 1.808 | fd 5.790 |
| List .rs files | ofd 1.204 | bfd 1.537 | fd 5.371 |
| Allocated KiB | odu 4.104 | bdu 5.325 | du 4.817 |
| Apparent bytes | odu 4.202 | bdu 5.197 | du 4.818 |
| JSON paths | ojq 9.146 | bjq 14.254 | jq 159.273 |
| JSON names | ojq 9.233 | bjq 14.384 | jq 165.960 |
| Sum TSV column 1 | oawk 1.710 | bawk 3.252 | gawk 17.332 |
| Sum CSV column 3 | oawk 9.730 | bawk 19.392 | gawk 81.391 |

Oil had lower wall-time, CPU-time and peak RSS medians than both peers
in all 33 workload and run combinations. It finished sooner in 1,014
of 1,023 pairs against Blood and 1,012 against native commands. The raw samples remain available above.
The 334,186-byte ojq executable was larger than jq's 30,800-byte file.
Executable sizes exclude shared libraries.

The [mixed directory study](du-next/) found small regressions on two
tree shapes outside this suite. [Application builds](compile-apps/)
measure compile time separately, including a high-load run and its repeat.

### Before generic functions

[Oil at 7d582fc](https://github.com/nearbycoder/oil/tree/7d582fcc47c9f3654b26102ba0b86a703953107e/bootstrap/tools)
ran on logical CPU 6 of an AMD Ryzen AI Max+ 395. [Run 1](results/history/freestanding-values-1.json),
[run 2](results/history/freestanding-values-2.json) and
[run 3](results/history/freestanding-values-3.json) used identical inputs, executables and
commands. Each run included two warmups and 31 shuffled rounds per task.
The table shows run 3 median wall time in milliseconds.

| Workload | Pure Oil | Blood | Native |
|---|---:|---:|---:|
| Count, 1 in 17 | ogrep 3.082 | bgrep 4.235 | rg 4.621 |
| Count, 1 in 2 | ogrep 3.854 | bgrep 6.445 | rg 7.856 |
| Numbered lines | ogrep 3.849 | bgrep 4.769 | rg 7.686 |
| List regular files | ofd 2.130 | bfd 2.946 | fd 6.721 |
| List .rs files | ofd 1.276 | bfd 1.641 | fd 5.471 |
| Allocated KiB | odu 4.211 | bdu 5.445 | du 4.922 |
| Apparent bytes | odu 4.200 | bdu 5.169 | du 4.902 |
| JSON paths | ojq 9.257 | bjq 14.206 | jq 160.007 |
| JSON names | ojq 9.370 | bjq 14.581 | jq 167.065 |
| Sum TSV column 1 | oawk 1.926 | bawk 3.694 | gawk 18.476 |
| Sum CSV column 3 | oawk 9.988 | bawk 19.602 | gawk 82.010 |

Oil led Blood on 32 of 33 wall medians and the native commands on 32 of 33.
The corresponding counts for CPU time were 32 and 32, and for peak RSS they
were 33 and 33. Oil finished sooner in 994 of 1,023 paired rounds against
Blood and 995 against native tools. The ojq executable went from 336,018 to
333,778 bytes. Native jq was 30,800 bytes excluding shared libraries.

The exception was [apparent disk usage in run 1](https://nearbycoder.github.io/oil/?suite=pure-run-1#benchmarks).
Oil took 7.378 ms, Blood 7.066 ms and GNU du 6.836 ms. Oil led on
this task in runs 2 and 3. The [performance log](optimization.md)
compares individual rounds from the same filesystems.
The [compiler scaling study](language/) isolates build latency. The
[pipe study](streams.md) covers seven other commands.

### Before records and enums

[Oil at 0a601d1](https://github.com/nearbycoder/oil/tree/0a601d12e49d5dbe08aec7f9464b38ed13d37e15/bootstrap/tools)
ran on logical CPU 6 of an AMD Ryzen AI Max+ 395. [Run 1](results/history/freestanding-language-1.json),
[run 2](results/history/freestanding-language-2.json) and
[run 3](results/history/freestanding-language-3.json) used identical inputs, executables and
commands. Each run included two warmups and 31 shuffled rounds per task.
The table shows run 3 median wall time in milliseconds.

| Workload | Pure Oil | Blood | Native |
|---|---:|---:|---:|
| Count, 1 in 17 | ogrep 3.075 | bgrep 4.254 | rg 4.654 |
| Count, 1 in 2 | ogrep 3.861 | bgrep 6.406 | rg 7.762 |
| Numbered lines | ogrep 3.896 | bgrep 4.799 | rg 7.688 |
| List regular files | ofd 1.186 | bfd 1.607 | fd 5.334 |
| List .rs files | ofd 1.111 | bfd 1.493 | fd 5.362 |
| Allocated KiB | odu 4.000 | bdu 5.155 | du 4.691 |
| Apparent bytes | odu 4.107 | bdu 5.030 | du 4.780 |
| JSON paths | ojq 9.099 | bjq 14.205 | jq 158.907 |
| JSON names | ojq 9.357 | bjq 14.389 | jq 166.469 |
| Sum TSV column 1 | oawk 1.679 | bawk 3.279 | gawk 17.267 |
| Sum CSV column 3 | oawk 9.941 | bawk 19.474 | gawk 81.573 |

Oil led Blood on 33 of 33 wall medians and the native commands on 33 of 33.
The corresponding counts for CPU time were 33 and 33, and for peak RSS they
were 33 and 33. Oil finished sooner in 1,015 of 1,023 paired rounds against
Blood and 1,012 against native tools. The ojq binary went from 412,367 to
336,018 bytes. Native jq was 30,800 bytes excluding shared libraries.
The [compiler scaling study](language/) isolates build latency. The
[pipe study](streams.md) covers seven other commands.

### Before the language changes

[Oil at 7f9f3da](https://github.com/nearbycoder/oil/tree/7f9f3da90a5c30565fbdd03814a6da274a0c41b7/bootstrap/tools)
ran on logical CPU 6 of an AMD Ryzen AI Max+ 395. [Run 1](results/history/freestanding-seek-1.json),
[run 2](results/history/freestanding-seek-2.json) and
[run 3](results/history/freestanding-seek-3.json) used identical inputs, executables and
commands. Each run included two warmups and 31 shuffled rounds per task.
The table shows run 3 median wall time in milliseconds.

| Workload | Pure Oil | Blood | Native |
|---|---:|---:|---:|
| Count, 1 in 17 | ogrep 3.260 | bgrep 4.449 | rg 4.812 |
| Count, 1 in 2 | ogrep 4.174 | bgrep 6.773 | rg 8.207 |
| Numbered lines | ogrep 4.235 | bgrep 5.077 | rg 8.088 |
| List regular files | ofd 1.331 | bfd 1.723 | fd 5.529 |
| List .rs files | ofd 2.643 | bfd 3.272 | fd 7.935 |
| Allocated KiB | odu 7.609 | bdu 9.547 | du 9.362 |
| Apparent bytes | odu 5.389 | bdu 6.681 | du 6.742 |
| JSON paths | ojq 10.350 | bjq 14.187 | jq 158.356 |
| JSON names | ojq 10.595 | bjq 14.414 | jq 168.484 |
| Sum TSV column 1 | oawk 1.810 | bawk 3.228 | gawk 17.197 |
| Sum CSV column 3 | oawk 11.773 | bawk 19.948 | gawk 81.885 |

Oil had the lower median wall time, CPU time and peak RSS on all 11 tasks
against each peer in each run. It finished sooner in 996 of 1,023 paired
rounds against Blood and 995 against the native tools. Four Oil binaries
were smaller than both peers. The exception was ojq at 412,367 bytes
against jq at 30,800 bytes excluding its shared libraries. These results
apply to the listed workloads. A [separate experiment](optimization.md#input-delivery)
shows the sensitivity of disk accounting to the filesystem and the
[pipe study](streams.md) covers seven other commands.

The intermediate build at [dd9bb74](https://github.com/nearbycoder/oil/tree/dd9bb74)
includes the bulk reader, compaction and shorter directory metadata. Its
[run 1](results/history/freestanding-flow-1.json),
[run 2](results/history/freestanding-flow-2.json) and
[run 3](results/history/freestanding-flow-3.json) also had lower wall
medians for Oil on all tasks. The compiler then gained stdin seeking.
The new runtime changed the ELF images, so the two series remain separate.

### Before bulk input

The [expanded commands at 5d8c98d](https://github.com/nearbycoder/oil/tree/5d8c98d086977d9f2349556fb0a69e75e5cae04b/bootstrap/tools)
ran three times on logical CPU 6 of an AMD Ryzen AI Max+ 395.
[Run 1](results/history/freestanding-parity200-1.json),
[run 2](results/history/freestanding-parity200-2.json) and
[run 3](results/history/freestanding-parity200-3.json) used identical inputs, executable hashes
and commands. Each run included two warmups and 31 shuffled rounds per task.
Here are the third run's median wall times in milliseconds.

| Workload | Pure Oil | Blood | Native |
|---|---:|---:|---:|
| Count, 1 in 17 | ogrep 2.255 | bgrep 3.287 | rg 3.793 |
| Count, 1 in 2 | ogrep 3.285 | bgrep 5.988 | rg 7.514 |
| Numbered lines | ogrep 3.267 | bgrep 3.894 | rg 7.220 |
| List regular files | ofd 1.839 | bfd 3.013 | fd 7.972 |
| List .rs files | ofd 1.973 | bfd 2.471 | fd 8.040 |
| Allocated KiB | odu 13.735 | bdu 15.317 | du 14.733 |
| Apparent bytes | odu 12.417 | bdu 13.395 | du 12.968 |
| JSON paths | ojq 9.494 | bjq 13.353 | jq 161.395 |
| JSON names | ojq 10.018 | bjq 13.910 | jq 173.201 |
| Sum TSV column 1 | oawk 2.028 | bawk 3.525 | gawk 18.530 |
| Sum CSV column 3 | oawk 11.687 | bawk 19.090 | gawk 85.448 |

Oil finished sooner in 960 of 1,023 paired rounds against Blood and 986
against the native commands. The Oil median was lower in all 33 comparisons
with Blood and 32 of 33 comparisons with native commands. For allocated
space in run 2, GNU du took 8.6329 ms against 8.6828 ms for odu. Oil won
28 of the 31 paired rounds on that task. See the [paired analysis](optimization.md)
for why the two statistics can differ.

Oil's median CPU time and peak RSS were lower than both peers on all 11
tasks in each run. The third run repeatedly reported 524 KiB of RSS for
Oil, close to the meter's own floor. Four of the five Oil programs were
smaller than both peers. The exception was ojq at 411,303 bytes against
jq at 30,800 bytes, excluding shared libraries. Use `python3 bench/series.py`
to inspect all results. The [pipe study](streams.md) covers seven additional
commands against GNU coreutils with a separate workload and timing protocol.

### Earlier disk batching study

[09eb330](https://github.com/nearbycoder/oil/tree/09eb330) batches disk
accounting for sibling entries using the same open directory. The five Oil
tools had lower median wall times than both Blood and the native tools on
all 11 tasks in [run 1](results/history/freestanding-batched1.json),
[run 2](results/history/freestanding-batched2.json) and
[run 3](results/history/freestanding-batched3.json). Each run used the same binaries, two
warmups and 31 shuffled rounds per task. Here are run 3 medians in ms.

| Workload | Pure Oil | Blood | Native |
|---|---:|---:|---:|
| Count, 1 in 17 | ogrep 2.109 | bgrep 3.223 | rg 3.774 |
| Count, 1 in 2 | ogrep 3.054 | bgrep 5.644 | rg 7.298 |
| Numbered lines | ogrep 3.921 | bgrep 4.368 | rg 8.714 |
| List regular files | ofd 2.358 | bfd 3.075 | fd 8.948 |
| List .rs files | ofd 2.177 | bfd 2.780 | fd 8.957 |
| Allocated KiB | odu 11.473 | bdu 13.146 | du 12.558 |
| Apparent bytes | odu 13.715 | bdu 14.427 | du 14.148 |
| JSON paths | ojq 11.344 | bjq 16.372 | jq 184.341 |
| JSON names | ojq 11.037 | bjq 15.136 | jq 184.142 |
| Sum TSV column 1 | oawk 2.207 | bawk 3.753 | gawk 19.343 |
| Sum CSV column 3 | oawk 12.050 | bawk 19.620 | gawk 84.497 |

Across the three runs, Oil finished first in 939 of 1,023 paired rounds
against Blood and 978 of 1,023 against native commands. The narrowest median
leads were on apparent bytes, 4.28% against bdu and 3.06% against GNU du.
Expect variation on other machines. Run 2 was unusually slow for all three
implementations, especially for numbered search. We kept all the measurements.
Compare within each batch using the
[interactive charts](https://nearbycoder.github.io/oil/#benchmarks).

Oil also recorded lower median CPU time and peak RSS than either peer on
all 11 tasks in each run. Peak RSS is a process high-water mark from
`wait4`. Oil repeatedly registered 524 KiB in run 3. The measurement
includes the forked child before execution. A separate check of an empty
Oil main with the same meter returned 512–528 KiB in 31 launches. Treat
small differences near that level as inconclusive. Peak RSS does not
measure total virtual address space.

Four of five Oil executables were smaller than both peers. The exception
was ojq at 404,275 bytes versus jq at 30,800 bytes. The latter loads libjq
and libonig dynamically. The size chart counts only each executable, with
shared libraries excluded for every participant. The [optimization notes](optimization.md)
identify which time comparisons still have appreciable uncertainty.

[3f00865](https://github.com/nearbycoder/oil/tree/3f00865) combined wider
byte searches, directory-relative lookups, packed JSON projections and a
sparse workspace. It led Blood on all 11 tasks in
[run 1](results/history/freestanding-series1.json),
[run 2](results/history/freestanding-series2.json) and
[run 3](results/history/freestanding-series3.json). It led native tools in
32 of 33 comparisons. GNU du finished 0.057 ms sooner on apparent bytes in
the third run.

An earlier batch stopped when the filesystem reported 65,028 KiB during
fixture creation and 65,024 KiB at validation. We reproduced that change
with independent metadata walks. GNU du, odu and bdu all returned the latter
value. We restarted the series after making the generator require consecutive
matching block counts before timing and a fresh check afterward.

The [x64](results/standalone-x64.json) and
[emulated ARM64](results/standalone-arm64.json) builds each matched all 735
native comparisons, including 109 nonzero statuses. No cases were skipped.
Only stdout and status count. Stderr is diagnostic. Passing these fixtures
does not establish complete command compatibility.
The raw files include tool, source and case hashes. Use the exact revision
to verify historical hashes. On a newer revision use the baseline option
to report changes.

```sh
python3 bench/freestanding.py --fetch-blood --core 6 --runs 31
python3 bench/standalone_parity.py --gaps --baseline bench/results/standalone-x64.json
python3 bench/standalone_parity.py --target linux-arm64 --gaps --baseline bench/results/standalone-arm64.json
```

## Levenshtein distance

The [race](https://nearbycoder.github.io/oil/#levenshtein) uses a separate
[reproducible study](levenshtein/README.md). The full program and the
distance calculation use different input files. Raw observations, builds,
source hashes and exclusions are in the [process](levenshtein/results.json)
and [kernel](levenshtein/modern.json) reports. The illustrative Blood + Oil view overlays Oil’s process median on the 15
times from the supplied graphic. The host and input for that graphic are
unknown. The reported times never enter either measured ranking.

## Focused programs

Each [Oil command](programs/README.md) now accepts runtime arguments. The harness reuses one executable per command across all its workloads. The other commands parse options or a query language at startup and support many additional behaviors. These timings compare the cost of running the commands on the specified inputs. They cannot isolate language performance or establish general CLI compatibility.

[Interactive graphs](https://nearbycoder.github.io/oil/#benchmarks) · [Standalone HTML](results/comparison.html) · [Tool samples](results/linux-x86_64.json) · [Compiler samples](results/compiler.json)

### Wall time

Medians in milliseconds from [31 recorded samples per command](results/linux-x86_64.json). Lower is better. Each result passed its output check before timing. The last column is Blood's median divided by Oil's.

| Workload | Oil | Blood | Native | Blood / Oil |
|---|---:|---:|---:|---:|
| [Count, 1 in 17](programs/ogrep.oil) | ogrep 2.139 | bgrep 2.757 | rg 3.279 | 1.29× |
| [Count, 1 in 2](programs/ogrep.oil) | ogrep 4.090 | bgrep 5.070 | rg 6.699 | 1.24× |
| [Numbered lines](programs/ogrep.oil) | ogrep 2.892 | bgrep 3.298 | rg 6.309 | 1.14× |
| [List regular files](programs/ofd.oil) | ofd 1.303 | bfd 1.678 | fd 5.478 | 1.29× |
| [List .rs files](programs/ofd.oil) | ofd 1.247 | bfd 1.555 | fd 5.557 | 1.25× |
| [Allocated KiB](programs/odu.oil) | odu 9.922 | bdu 11.107 | du 10.882 | 1.12× |
| [Apparent bytes](programs/odu.oil) | odu 9.919 | bdu 11.741 | du 10.448 | 1.18× |
| [JSON paths](programs/ojq.oil) | ojq 11.365 | bjq 13.247 | jq 154.964 | 1.17× |
| [JSON names](programs/ojq.oil) | ojq 11.473 | bjq 13.455 | jq 161.812 | 1.17× |
| [Sum TSV column 1](programs/oawk.oil) | oawk 2.155 | bawk 3.192 | gawk 17.102 | 1.48× |
| [Sum CSV column 3](programs/oawk.oil) | oawk 17.339 | bawk 18.860 | gawk 82.564 | 1.09× |

The [previous round](results/previous-tools.json) exposes a loss on numbered matches. ogrep took 6.981 ms against 3.362 for bgrep and 6.403 for rg. With the new line counter and decimal writer, ogrep took 2.892 ms on the same input and returned the same bytes. In this round it finished before bgrep in 29 of 31 trials. Both sets of samples remain in the graphs. [Previous compiler timings](results/previous-compiler.json) are also available.

Oil had the lowest median wall time for all 11 of these tasks. The smallest margin over Blood was 8% on CSV summation. Performance varies across rounds, especially on filesystem workloads. For apparent bytes, odu finished before GNU du in 23 of 31 rounds. On both disk cases odu used 1,608 KiB median peak RSS and GNU du used 1,604 KiB. All outliers are retained and no significance test was applied.

## Method

[run.py](run.py) builds the Oil sources, generates data in a temporary directory and creates a read-only Bubblewrap environment. The optional [pinned releases](blood-linux-x86_64.json) are downloaded with curl and verified against their recorded size and SHA-256 before extraction. Pins came from the official [bgrep](https://blood-lang.org/releases/bgrep/latest.json), [bfd](https://blood-lang.org/releases/bfd/latest.json), [bdu](https://blood-lang.org/releases/bdu/latest.json), [bjq](https://blood-lang.org/releases/bjq/latest.json) and [bawk](https://blood-lang.org/releases/bawk/latest.json) manifests. Live manifests can advance.

Each tool's output is compared to an independent result from the generator. Path listings alone are sorted, retaining duplicates. The harness rejects failed commands and mismatches. It pins all commands to logical CPU 6, sets the C locale, warms each twice and shuffles execution order per round with seed 42. Timed commands use fresh processes, redirected file input or the same directory, and stdout redirected to the null device. The filesystem cache stays warm.

[meter.c](meter.c) starts the clock before fork and reads it after wait4. It records elapsed milliseconds, child user plus system CPU milliseconds, and Linux peak RSS in KiB. Inputs, versions, commands, executable sizes and hashes are in the result file. Executable sizes exclude shared libraries. No compile time, fixture creation, sorting, shell, Python startup or namespace startup is included in the tool timings.

- **Search** uses the fixed literal `fn ` on 500,000 LF-terminated text lines. Matching lines contain it twice. The 32.77 MB and 31.89 MB inputs test different hit rates. All have matches. We also emit numbered matches on the sparse input. The independent tests cover no-match status. Binary detection, regex and directory search remain outside this subset.
- **Discovery** uses 16,384 small files in 128 directories with 4,096 matching .rs names and a separate all-files query. The reference flags disable hidden and ignore filtering. The Oil suffix predicate is case sensitive. No ignore or Unicode case-folding parity is claimed.
- **Disk usage** totals the same tree in KiB, counting every name, including the root. The second case sums apparent bytes for non-directory entries, as observed on GNU du 9.12 and bdu 0.1.1. The fixtures contain regular files and directories only. Other versions of du can include directory sizes.
- **Projection** parses 150,000 NDJSON records (21.61 MB) with string-valued names, including escapes. Oil links yyjson 0.13.0 and prints a fallback for non-string names. The queries select either the top-level path or the nested name. Oil takes one or two literal keys. Query compilation and library choices affect this result.
- **Sum** uses 1,000,000 unquoted comma-separated records, unsigned values 0 through 99, and a sum that fits exactly. A second case sums the first field of 250,000 tab-separated records. The Oil program defaults invalid numbers to zero and explicitly saturates on overflow. It omits full AWK coercion, quoting, regex and arbitrary expressions.

The [119-row vendor ledger](targets.csv) is a research index. Its numbers come from the supplied site chart capture. These eleven custom cases use different fixtures. No vendor row has been certified as reproduced.

The [first six measurements](results/initial-tools.json) and [initial compiler samples](results/initial-compiler.json) remain available under First build in the graphs. Those programs used fixed queries. Run `python3 bench/report.py` to validate the latest samples and print both tables.

## Compiler latency

[compiler.py](compiler.py) measures a separate process for each check or build and one persistent process for edits, with two warmups. The edit timer covers writing the full request, parsing and checking, reading the summary and decoding JSON. Source generation is excluded. See [raw compiler results](results/compiler.json).

| Operation | Samples | Median |
|---|---:|---:|
| Fresh check of 1,000 independent functions | 31 | 2.706 ms |
| One edit, 999 checks reused | 51 | 1.148 ms |
| Native flight example, including Clang | 11 | 51.553 ms |
| Wasm flight example, including linking | 11 | 31.144 ms |

This intentionally simple edit has no dependent callers. A high fan-out API change would invalidate more checks. The builds compile a three-function example. These are early baselines for future Oil revisions.

## Reproduce

Use Linux x86-64 with Rust, Clang, wasm-ld, yyjson headers and library, pkg-config, Python 3.11+, Bubblewrap with user namespaces, ripgrep, fd, GNU du and GNU awk, jq, and curl for pinned downloads. Run from the repository root. Choose an available CPU or omit `--core` to use the first permitted one.

```sh
cargo build --release --locked
mkdir -p out
python3 bench/parity.py
python3 bench/run.py --fetch-blood --core 6 --runs 31 > out/tools.json
python3 bench/compiler.py > out/compiler.json
python3 bench/chart.py out/tools.json > out/comparison.html
```

Omit `--fetch-blood` to compare only with local incumbents and avoid downloads. The harness leaves system tools and aliases unchanged.
## Track performance during changes

Run `python3 bench/series.py` for the latest three self-hosted reports.
Use `--json` for the paired counts, 95% intervals and unrounded median
savings per run. Add `--require-wins` to fail on any tie or slower median
against either peer. The command checks environment, inputs, outputs,
commands, executable hashes and recorded medians before comparing. It
rejects duplicate reports. A historical loss remains visible when a new
build improves the same task.

Use `--require` once per metric for independent checks. The wall time,
CPU time and peak RSS checks use medians in every batch. The size check
counts each distinct command once after matching its executable hash and
length across every workload. The current `--require executable_bytes`
check exits 1 for ojq. The default report lists all ties and losses.

```sh
python3 bench/series.py --json
python3 bench/series.py --require wall_ms --require cpu_ms --require peak_rss_KiB
python3 bench/series.py --require-wins bench/results/previous-run1.json bench/results/previous-run2.json bench/results/commands.json
```

Keep the last accepted general run intact while testing a change.
The [original CLI samples](results/previous-commands.json) include the hashes
of the [implementations in that run](https://github.com/nearbycoder/oil/tree/04c2886b801c80b3d5663218f284dad97fe6b955/tools).

```sh
python3 bench/run.py --cli --fetch-blood --core 6 --runs 31 >out/candidate.json
python3 bench/gaps.py out/candidate.json >out/gaps.json
python3 bench/gaps.py out/candidate.json --markdown --details
```

The report lists every workload, sorted by Oil's excess milliseconds over Blood.
The check fails if a lead is lost or the Oil median grows by more than 5%
(configurable with `--margin`). Repeat noisy measurements before diagnosing
a regression. Use `--require-wins` for the stricter goal of beating Blood
on every workload. For each accepted change retain its results, output
verification and the reason for any new losses.

`--details` adds CPU and peak memory medians for all participants and the
previous Oil build. It pairs Oil with Blood and the native tool **within each shuffled
round** and flags slowdowns with matching Oil executable hashes. The median of those differences can differ from subtracting the two
medians in the main table. The interval uses the two-sided binomial sign
test for the median difference, with at least 95% coverage under independent
rounds and a common median. For 31 rounds it spans the 10th through 22nd
ordered differences. Fewer than six rounds cannot supply finite bounds.
Ties count separately. Shared machine load and serial correlation can affect
the interval. It is descriptive and does not change the regression rule.

The [results to watch](#results-to-watch) are based on
the latest general command study. Rerun the full correctness suite before
counting an improvement.
