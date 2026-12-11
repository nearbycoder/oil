# Oil benchmark lab

**11 December 2026 · Linux x86-64 · AMD Ryzen AI Max+ 395 · one logical CPU**

Each [Oil command](programs/README.md) now accepts runtime arguments. The harness reuses one executable per command across all its workloads. The other commands parse options or a query language at startup and support many additional behaviors. These timings compare the cost of running the commands on the specified inputs. They cannot isolate language performance or establish general CLI compatibility.

[Interactive graphs](https://nearbycoder.github.io/oil/#benchmarks) · [Standalone HTML](results/comparison.html) · [Tool samples](results/linux-x86_64.json) · [Compiler samples](results/compiler.json)

## Wall time

Medians in milliseconds from [31 recorded samples per command](results/linux-x86_64.json). Lower is better. Each result passed its output check before timing. The last column is Blood's median divided by Oil's.

| Workload | Oil | Blood | Native | Blood / Oil |
|---|---:|---:|---:|---:|
| [Count, 1 in 17](programs/ogrep.oil) | ogrep 2.100 | bgrep 2.699 | rg 3.239 | 1.29× |
| [Count, 1 in 2](programs/ogrep.oil) | ogrep 4.065 | bgrep 5.003 | rg 6.525 | 1.23× |
| [Numbered lines](programs/ogrep.oil) | ogrep 6.981 | bgrep 3.362 | rg 6.403 | 0.48× |
| [List regular files](programs/ofd.oil) | ofd 1.249 | bfd 1.629 | fd 5.372 | 1.30× |
| [List .rs files](programs/ofd.oil) | ofd 1.206 | bfd 1.524 | fd 5.540 | 1.26× |
| [Allocated KiB](programs/odu.oil) | odu 10.040 | bdu 11.717 | du 10.667 | 1.17× |
| [Apparent bytes](programs/odu.oil) | odu 10.334 | bdu 11.545 | du 10.930 | 1.12× |
| [JSON paths](programs/ojq.oil) | ojq 11.473 | bjq 13.274 | jq 155.436 | 1.16× |
| [JSON names](programs/ojq.oil) | ojq 11.452 | bjq 13.344 | jq 161.679 | 1.17× |
| [Sum TSV column 1](programs/oawk.oil) | oawk 2.005 | bawk 3.163 | gawk 16.968 | 1.58× |
| [Sum CSV column 3](programs/oawk.oil) | oawk 16.488 | bawk 18.027 | gawk 79.368 | 1.09× |

Numbered matches are a loss. The first CLI version of ogrep scans every line in this mode. It took 6.981 ms against 3.362 for bgrep and 6.403 for rg. File system timings vary between runs. All outliers are retained and no significance test was applied.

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
| Fresh check of 1,000 independent functions | 31 | 2.875 ms |
| One edit, 999 checks reused | 51 | 1.104 ms |
| Native flight example, including Clang | 11 | 42.329 ms |
| Wasm flight example, including linking | 11 | 29.794 ms |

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
