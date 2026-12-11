# Oil benchmark lab

**11 December 2026 · Linux x86-64 · AMD Ryzen AI Max+ 395 · one logical CPU**

The Oil entries are small programs compiled for fixed tasks. The other commands parse options or a query language at startup and support many additional behaviors. These timings compare the cost of running the commands on the specified inputs. They cannot isolate language performance or establish general CLI compatibility.

[Interactive comparison](results/comparison.html) · [Tool samples](results/linux-x86_64.json) · [Compiler samples](results/compiler.json)

## Wall time

Medians in milliseconds from [31 recorded samples per command](results/linux-x86_64.json). Lower is better. Each result passed its output check before timing. The last column is Blood's median divided by Oil's.

| Workload | Oil | Blood | Incumbent | Ratio |
|---|---:|---:|---:|---:|
| [Count matching lines](programs/count.oil), 1 in 17 | 2.160 | bgrep 2.818 | rg 3.334 | 1.30× |
| [Count matching lines](programs/count.oil), 1 in 2 | 4.032 | bgrep 5.191 | rg 6.683 | 1.29× |
| [List regular .rs files](programs/find.oil) | 1.428 | bfd 1.827 | fd 6.438 | 1.28× |
| [Sum allocated blocks](programs/usage.oil) | 7.195 | bdu 8.175 | du 7.943 | 1.14× |
| [Project user names](programs/names.oil) | 11.070 | bjq 13.635 | jq 165.973 | 1.23× |
| [Sum the third field](programs/sum.oil) | 10.895 | bawk 18.023 | gawk 79.161 | 1.65× |

Disk measurements were especially variable. The middle half of Oil’s disk-usage samples fell between 6.14 and 9.34 ms. Blood’s spanned 7.13 to 11.78 ms. Oil lost two of the 31 rounds for each filesystem workload. One Oil path-listing run took 10.28 ms. All outliers are retained. Peak RSS on disk usage was marginally higher for Oil than GNU du (1,608 vs 1,604 KiB). No significance test was applied.

## Method

[run.py](run.py) builds the Oil sources, generates data in a temporary directory and creates a read-only Bubblewrap environment. The optional [pinned releases](blood-linux-x86_64.json) are downloaded with curl and verified against their recorded size and SHA-256 before extraction. Pins came from the official [bgrep](https://blood-lang.org/releases/bgrep/latest.json), [bfd](https://blood-lang.org/releases/bfd/latest.json), [bdu](https://blood-lang.org/releases/bdu/latest.json), [bjq](https://blood-lang.org/releases/bjq/latest.json) and [bawk](https://blood-lang.org/releases/bawk/latest.json) manifests. Live manifests can advance.

Each tool's output is compared to an independent result from the generator. Path listings alone are sorted, retaining duplicates. The harness rejects failed commands and mismatches. It pins all commands to logical CPU 6, sets the C locale, warms each twice and shuffles execution order per round with seed 42. Timed commands use fresh processes, redirected file input or the same directory, and stdout redirected to the null device. The filesystem cache stays warm.

[meter.c](meter.c) starts the clock before fork and reads it after wait4. It records elapsed milliseconds, child user plus system CPU milliseconds, and Linux peak RSS in KiB. Inputs, versions, commands, executable sizes and hashes are in the result file. Executable sizes exclude shared libraries. No compile time, fixture creation, sorting, shell, Python startup or namespace startup is included in the tool timings.

- **Search** uses the fixed literal `fn ` on 500,000 LF-terminated text lines. Matching lines contain it twice. The 32.77 MB and 31.89 MB inputs test different hit rates. All have matches. The Oil example prints zero on no match and lacks grep's binary detection, exit conventions, regex and repository walker.
- **Discovery** uses 16,384 small files in 128 directories with 4,096 matching names. The reference flags disable hidden and ignore filtering. The Oil suffix predicate is case sensitive. No ignore or Unicode case-folding parity is claimed.
- **Disk usage** totals the same tree in KiB, counting every name, including the root. The independent result sums filesystem block counts. This does not test deduplication or sparse files.
- **Projection** parses 150,000 NDJSON records (21.61 MB) with string-valued names, including escapes. Oil links yyjson 0.13.0 and prints a fallback for non-string names. The [jq query](https://jqlang.org/manual/v1.8/) is fixed at compile time in Oil. Query compilation and library choices affect this result.
- **Sum** uses 1,000,000 unquoted comma-separated records, unsigned values 0 through 99, and a sum that fits exactly. The Oil program defaults invalid numbers to zero and explicitly saturates on overflow. It omits full AWK coercion, quoting, regex and arbitrary expressions.

The [119-row vendor ledger](targets.csv) is a research index. Its numbers come from the supplied site chart capture. These six custom cases use different fixtures. No vendor row has been certified as reproduced.

## Compiler latency

[compiler.py](compiler.py) measures a separate process for each check or build and one persistent process for edits, with two warmups. The edit timer covers writing the full request, parsing and checking, reading the summary and decoding JSON. Source generation is excluded. See [raw compiler results](results/compiler.json).

| Operation | Samples | Median |
|---|---:|---:|
| Fresh check of 1,000 independent definitions, 33,780 bytes | 31 | 2.224 ms |
| Alternate one constant, 999 checks reused | 51 | 1.047 ms |
| Build [flight](../examples/flight.oil) for native execution, including Clang | 11 | 45.536 ms |
| Build the same module for Wasm, including linking | 11 | 28.361 ms |

This intentionally simple edit has no dependent callers. A high fan-out API change would invalidate more checks. The builds compile a three-function example. These are early baselines for future Oil revisions.

## Reproduce

Use Linux x86-64 with Rust, Clang, wasm-ld, yyjson headers and library, pkg-config, Python 3.11+, Bubblewrap with user namespaces, ripgrep, fd, GNU du and GNU awk, jq, and curl for pinned downloads. Run from the repository root. Choose an available CPU or omit `--core` to use the first permitted one.

```sh
cargo build --release --locked
mkdir -p out
python3 bench/run.py --fetch-blood --core 6 --runs 31 > out/tools.json
python3 bench/compiler.py > out/compiler.json
python3 bench/chart.py out/tools.json > out/comparison.html
```

Omit `--fetch-blood` to compare only with local incumbents and avoid downloads. The harness leaves system tools and aliases unchanged.
