# What the Blood evidence supports

Research snapshot, 11 December 2026. The supplied archive includes a dated summary, X posts, source excerpts, release metadata, a copy of the site and chart data extracted from JavaScript. I checked the [live guide](https://blood-lang.org/llms-full.txt), the [release log](https://blood-lang.org/changelog.md) and the five Linux release manifests separately. The guide still describes the compiler and docs as forthcoming. The release archives contained runnable tools. The available evidence cannot establish Blood's complete type rules, memory model or compiler performance.

## Which ideas transfer to Oil?

[Kit Langton’s announcement](https://x.com/kitlangton/status/2119137520529375499) and [follow-up](https://x.com/kitlangton/status/2119140466725880248) name **Unison, Haskell, Scala, Rust, Zig, TypeScript, Koka, Elm, Swift and Lean**. The attached timeline contains those posts. [Independent coverage](https://news.sulat.com/2026/12/11/blood-language/) corroborates the list. This establishes influence. It does not establish that Blood forks a particular language or compiler.

| Evidence | Oil decision | What remains open |
|---|---|---|
| [Unison](https://www.unison-lang.org/docs/the-big-idea/) identifies code by its contents. Blood advertises a typed store. | Git files remain authoritative. The checker hashes tokens and dependency hashes, ignoring whitespace and comments. | Renames change keys. No shared database, semantic merge or cross-machine cache yet. |
| [Koka](https://koka-lang.github.io/koka/doc/book.html) makes effects part of function types. Blood excerpts show required services and typed failures. | Function headers give agents a finite list of capabilities. Calls cannot silently acquire more. | Explicit failure types, handlers and provider substitution are future work. |
| [Flux](https://flux-rs.github.io/flux/tutorial/01-refinements.html) demonstrates how indexed types can express bounds beyond ordinary machine types. Blood shows arithmetic and indexing examples. | Start with predictable interval checks, simple path conditions and index facts. Refuse a dangerous operation if the checker cannot prove it safe. | More precise relations between variables, proof diagnostics and an independently verified checker. |
| Rust, Zig and Swift provide familiar systems syntax. The archived Blood snippets use explicit functions, arguments and local bindings. | A small expression grammar, scalar values, borrowed byte views and explicit fold state give every loop a single result type. | Records, tagged unions, owned buffers, modules, signed and floating-point types, and resource ownership. |
| [LLVM’s Wasm linker](https://lld.llvm.org/WebAssembly.html) supports modules without a process entry point. | Rust checks one syntax tree. Clang lowers GNU C for Linux or freestanding Wasm. An independent evaluator checks pure examples quickly. | Direct lowering, incremental object reuse and a stable host ABI should earn their complexity in measurements. |

The X summary also mentions Haskell, Scala, TypeScript, Elm and Lean. Assigning individual Blood features to those languages would be speculation. The immediate agent interface in Oil is a machine-readable vocabulary, exact error positions, an evaluator and a reusable checker.

The name stays **Oil**. The project [formerly called Oil Shell](https://www.oilshell.org/) is now Oils. Use `oil-lang` for the package and invoke the local compiler by path when both are installed. The unrelated [jkindrix/blood](https://github.com/jkindrix/blood) is outside this comparison.

## What the graphs measure

[The target ledger](../bench/targets.csv) contains **119 data rows** from the archive’s chart tables. It keeps raw numbers, units, machine notes, versions and the favorable direction. Multiple rows describe different measurements of the same task. The graph snapshot and the release binaries can differ in version.

| Family | Rows | Evidence and next fair comparison |
|---|---:|---|
| [bgrep](https://blood-lang.org/bgrep.md) | 36 | Search, PCRE, compression, agent replay, memory and builds. Use [ripgrep](https://github.com/BurntSushi/ripgrep) as an oracle. Extend the current literal counter to binary handling, path traversal, ignore rules, nonmatches and regex. |
| [bfd](https://blood-lang.org/bfd.md) | 22 | Warm parallel and serial trees, CPU and RSS. Match [fd](https://github.com/sharkdp/fd) on hidden files, ignore semantics, file types and path bytes before increasing thread count. |
| [bdu](https://blood-lang.org/bdu.md) | 10 | Linux and macOS totals. Match [du](https://man7.org/linux/man-pages/man1/du.1.html) on allocations, sparse files, hard links and rounding. The current case counts every link. |
| [bjq](https://blood-lang.org/bjq.md) | 18 | NDJSON, transformations, RSS and binary footprint. The first query uses [yyjson](https://github.com/ibireme/yyjson). Add mixed values, duplicate keys, nested projections, malformed input and [jq](https://jqlang.org/manual/v1.8/) exit codes. |
| [bawk](https://blood-lang.org/bawk.md) | 33 | Field processing, aggregations, regex, compute, memory and size. First match exact integer sums, then add mixed numeric coercion, other separators and the [One True AWK](https://github.com/onetrueawk/awk) test suite. |

### Corrections and limitations

- The guide’s bgrep file-list timings give 35.19 / 19.63 ≈ **1.79×**. An accompanying label says 1.99×. The older independent [Linux kernel comparison](https://news.sulat.com/2026/12/11/blood-language/) flags the discrepancy and includes a case where ripgrep wins.
- For bjq’s first throughput row, 1,121.3 / 84.1 ≈ **13.33×**. The chart extraction reported the reciprocal. Preserve higher-is-better for MB/s. Wall time, memory and binary size go the opposite way.
- Blood's advertised 32 ms edit and its older 140 ms bgrep check have different contexts. Without a shared source project and both compilers, neither is a valid denominator for Oil’s check time.
- The archive describes memory and binary-size losses as well as wins. A standalone executable size hides dynamic libraries. Oil's native build currently depends on libc and the JSON workload also links yyjson.
- The local synthetic comparisons in the [lab report](../bench/README.md) measure specialized implementations versus general executables. They do not reproduce the vendor's hardware, datasets or full CLI behavior. Keep the two data sets separate.

## Development priorities

1. **Extend the safety boundary.** Add tagged unions and exhaustive matching, then require handling I/O and decoding failures at the caller. Test error propagation before exposing arbitrary file or network handles.
2. **Grow useful programs.** Add records, modules and ownership of contiguous buffers. Use the same game-state update, HTTP policy and browser module to check layout and ABI choices. Follow with signed integers, floats and SIMD operations with bounds proofs.
3. **Compete on real tools.** Start with one general literal-search CLI. Support dynamic patterns, exit codes and repository traversal. Validate output and errors against both peers on held-out repositories. Measure the other families with equally explicit feature matrices.
4. **Scale the edit loop.** Measure fan-out, multi-file changes, cold builds and full agent response sizes. Persist successful checks only with compiler, ABI, dependencies and target in the key. Keep Git interoperability and make cache corruption recoverable.
