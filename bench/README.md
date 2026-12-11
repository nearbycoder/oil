# Oil benchmark lab

**11 December 2026 · Linux x86-64 · AMD Ryzen AI Max+ 395 · one logical CPU**

## General commands

[The five frontends](../tools) receive the exact arguments passed to the native
commands. Oil handles CLI logic, and C hosts provide the engines. ojq links
libjq. File discovery and search use PCRE2. Blood uses its own corresponding
flags. [All 305 compatibility scenarios](results/conformance.json) match stdout
and status in this environment, with unordered listings normalized where specified.
Only the eleven tasks below were timed. Lower wall times are better.

| Workload | Oil | Blood | Native | Blood / Oil |
|---|---:|---:|---:|---:|
| [Count, 1 in 17](../tools/ogrep/main.oil) | ogrep 2.404 | bgrep 2.719 | rg 3.280 | 1.13× |
| [Count, 1 in 2](../tools/ogrep/main.oil) | ogrep 4.177 | bgrep 5.023 | rg 6.702 | 1.20× |
| [Numbered lines](../tools/ogrep/main.oil) | ogrep 2.734 | bgrep 3.251 | rg 6.287 | 1.19× |
| [List regular files](../tools/ofd/main.oil) | ofd 2.405 | bfd 1.569 | fd 5.174 | 0.65× |
| [List .rs files](../tools/ofd/main.oil) | ofd 1.674 | bfd 1.485 | fd 5.307 | 0.89× |
| [Allocated KiB](../tools/odu/main.oil) | odu 5.916 | bdu 7.003 | du 6.548 | 1.18× |
| [Apparent bytes](../tools/odu/main.oil) | odu 6.718 | bdu 7.798 | du 7.763 | 1.16× |
| [JSON paths](../tools/ojq/main.oil) | ojq 12.115 | bjq 13.449 | jq 158.506 | 1.11× |
| [JSON names](../tools/ojq/main.oil) | ojq 11.727 | bjq 13.236 | jq 161.045 | 1.13× |
| [Sum TSV column 1](../tools/oawk/main.oil) | oawk 4.491 | bawk 3.176 | gawk 17.042 | 0.71× |
| [Sum CSV column 3](../tools/oawk/main.oil) | oawk 28.537 | bawk 18.060 | gawk 80.139 | 0.63× |

Oil had a lower median wall time than Blood on 7 of 11 workloads and a
lower median than the native reference on all 11. Each participant passed
the output check. See the [31 samples per entry](results/commands.json)
and the [paired gap and resource report](results/command-gaps.md).

Three workloads changed leaders since the [first CLI study](results/previous-commands.json).
Numbered search finished before Blood in 31 of 31 rounds. The raw JSON path
and name projections did so in 30 and 31 rounds respectively. The new
[projection scanner](../tools/ojq/projection.h) handles supported literal
paths over complete records. Other filters and uncertain input still use
libjq. These results do not measure arbitrary jq filters.

### Where Oil still trails Blood

| Query | Extra median wall time | Next experiment |
|---|---:|---|
| oawk CSV field 3 | 10.477 ms | Measure delimiter scanning separately from number conversion, then test a vectorized separator search. |
| oawk TSV field 1 | 1.315 ms | Profile per-record dispatch and field creation on a read-only scalar rule. |
| ofd all regular files | 0.836 ms | Measure time in path formatting and batch sorting after the reduction in metadata calls. |
| ofd .rs files | 0.189 ms | Test earlier extension rejection before constructing full paths, retaining the fallback for unknown entry types. |

Oil won only 1 of 31 rounds on the extension query and none on the other
three. Disk usage was faster, though GNU du used 1,604 KiB peak RSS
against 1,900–1,904 KiB for odu. Both tools and Blood also saw lower disk
times across studies, so that change cannot be attributed to Oil alone.

Reproduce with `python3 bench/run.py --cli --fetch-blood --runs 31 --core 6`
using an available logical CPU. Check source identities, arguments and medians
with `python3 bench/report.py --cli`. The historical gap report uses
`python3 bench/gaps.py --baseline bench/results/previous-commands.json --markdown --details`.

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
previous Oil build. It also pairs Oil with Blood **within each shuffled
round**. The median of those differences can differ from subtracting the two
medians in the main table. The interval uses the two-sided binomial sign
test for the median difference, with at least 95% coverage under independent
rounds and a common median. For 31 rounds it spans the 10th through 22nd
ordered differences. Fewer than six rounds cannot supply finite bounds.
Ties count separately. Shared machine load and serial correlation can affect
the interval. It is descriptive and does not change the regression rule.

The [open performance gaps](#where-oil-still-trails-blood) are based on
the latest general command study. Rerun the full correctness suite before
counting an improvement.
