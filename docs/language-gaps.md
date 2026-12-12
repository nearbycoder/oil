# What Oil needs for general-purpose development

The most useful next milestone is to let a developer write a small multi-file
application with typed state, handle every error by name, and build it from
a clean checkout using only an Oil seed. The compiler should tell an agent
which types, fields, effects and branches are missing.

## Progress across seven phases

The [original assessment](https://github.com/nearbycoder/oil/tree/7f9f3da90a5c30565fbdd03814a6da274a0c41b7)
found seven disagreements in thirteen small checker probes. The current
compilers disagree on two. Agreement includes five joint rejections, so
the count measures consistency alone.

| Phase | Working now | Next acceptance test |
|---|---|---|
| 1. Common language | [Sibling imports](../bootstrap/tests/imports/), [forward calls](../bootstrap/tests/forward/), [integer ranges](../bootstrap/tests/ranges/) and `while` across the reference and Linux compilers | Run the same record constructor and field access on all three. |
| 2. Types and failures | [Fallible bindings](../bootstrap/tests/try/) and a [port validator](../bootstrap/examples/checked-config/) that reports the failing byte | Return the maximum unsigned value in a result, then support typed variants and exhaustive matches. |
| 3. Memory | [Scoped loans](../bootstrap/lib/regions/), [aligned arenas](../bootstrap/lib/arena/) and [packed vectors](../bootstrap/lib/collections/) | Detect an escaped loan statically. Today region checks run at runtime and vector handles must be discarded before arena reuse. |
| 4. Effects | [Two services](../bootstrap/tests/services/), [first-success races](../bootstrap/lib/effect/) and [cooperative workers](../bootstrap/examples/workers/) | Cancel a blocked operation without stopping unrelated tasks. Blocking I/O can still stall the scheduler. |
| 5. Platforms | [Wasm](../bootstrap/targets/wasm/) resolves forward calls, [Windows](../bootstrap/targets/windows/) reuses local slots and [macOS](../bootstrap/targets/macos/) supports more byte I/O | Run the same CLI on physical Windows and macOS hosts. Wine and Mach-O validation cover different parts of that test. |
| 6. Developer tools | [Locked offline packages](../bootstrap/tools/opack/), [rename plans](../bootstrap/tools/oindex/), formatting, linting and API documentation | Feed the same resolved project to the checker and editor, with cached incremental updates. |
| 7. Performance | [Compiler scaling](../bench/language/), [scalar code generation](../bootstrap/tests/optim/) and [tool comparisons](../bench/README.md) | Reduce the [19.5% to 24.7% time cost](../bench/language/#declaration-order) of putting callers first and measure real-world rebuilds. |

## Two compilers, different contracts

The Linux compiler is written in Oil. It builds itself, emits native ELF
images for x64 and ARM64 and requires only a seed and Linux. The
[reference compiler](language.md) is written in Rust and uses Clang for
native builds. Some language features and agent tools are exclusive to the
reference path. Its documentation even allows programs the Linux seed
rejects. There are differences in the other direction too.

These are actual checker results for the same source in each compiler.
ARM64 ran under QEMU. Each probe isolates one construct. An accepted
program here passed checking only.

| Probe | Reference | x64 | arm64 |
|---|---|---|---|
| Record | Accept | Reject | Reject |
| Sibling import | Accept | Accept | Accept |
| Forward call | Accept | Accept | Accept |
| Direct recursion | Reject | Reject | Reject |
| Range parameter | Accept | Accept | Accept |
| Guarded division | Accept | Accept | Accept |
| Unguarded division | Reject | Reject | Reject |
| Undeclared stdout | Reject | Reject | Reject |
| While loop | Accept | Accept | Accept |
| Full-width success | Accept | Reject | Reject |
| Try binding | Accept | Accept | Accept |
| Signed integer | Reject | Reject | Reject |
| Float | Reject | Reject | Reject |

Reproduce with `cargo build --locked --release` and
`python3 scripts/compare-language.py` on Linux. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to include the other seed. The
[probe sources](../scripts/compare-language.py) are deliberately small.
For example, this is the full-width success probe.

```oil
fn identity(x: u64) -> result { ok(x) }
fn main() -> unit {}
```

The seed needs proof that the value fits 63 bits because the other bit
stores the result tag. Masking the value silently changes the answer.
A separate tag plus a full-width payload should preserve all values,
including `18446744073709551615`. Keep the existing compact representation
when a smaller range is proven and the layout is private.

## What to borrow

| Reference | Useful model for Oil | Design decision for Oil |
|---|---|---|
| Rust | [Ownership and borrowing](https://doc.rust-lang.org/book/ch04-00-understanding-ownership.html), [generics and traits](https://doc.rust-lang.org/book/ch10-00-generics.html), [Cargo](https://doc.rust-lang.org/cargo/) | Give values and resources clear owners. Start with scoped borrows and explicit transfers. Provide one reproducible project command. |
| Gleam | [Custom types](https://tour.gleam.run/data-types/custom-types/), [generic data](https://tour.gleam.run/data-types/generic-custom-types/), [exhaustive matching](https://tour.gleam.run/flow-control/case-expressions/) and [integrated tooling](https://gleam.run/) | Make states and errors easy to model. Report missing cases to people and agents. Gleam's Erlang runtime is a separate deployment choice. |
| Zig | [Explicit allocation, low-level control and compile-time evaluation](https://ziglang.org/learn/overview/), [build graph and caching](https://ziglang.org/learn/build-system/) | Keep allocations visible, make target layout testable and let projects cross-compile offline. Start with bounded constant evaluation. |

Oil already checks effects and proves some integer bounds. Preserve those
checks through generics, inlining and every backend. Reproducing all three
languages' runtimes or syntax would pull those goals in different directions.

## Language and library gaps

The rows are ordered by their dependencies. Each last column is a proposed
release test. The examples name observable behavior, independent of syntax.

| Area | What works now | Missing capability and a test for it |
|---|---|---|
| One language | Linux shares a parser and checker between CPUs. Wasm and Windows have separate subsets. | Define one grammar, typed representation and capability table. Run the same success and rejection corpus across targets, with an explicit diagnostic for unavailable OS features. |
| Modules | Both compilers resolve sibling imports and forward calls in one shared namespace. | Add visibility and module aliases. Allow two modules to each define a private `parse` and compile identically when input order changes. |
| Records and variants | The reference compiler has immutable numeric and boolean records. The seed has a built-in two-arm result match. | Add named fields, nested records, tuples, tagged unions, destructuring and exhaustive matching. Add an event variant and report every incomplete handler. |
| Generics and errors | Successes and errors carry numbers. Both compilers have `try`. | Support type parameters, optional values, typed success and error payloads, propagation and constrained generic functions. A decoder should return a record or a named error with a byte offset. |
| Numbers and binary layout | The seed names `u64`, `bool`, `unit`, `bytes`, `slice` and `result`. There is a [fixed-point library](../bootstrap/lib/fixed/). | Add fixed-width signed and unsigned integers, floats, checked casts, arrays, alignment, endianness and explicit overflow policy. Decode a signed image offset and reject a narrowing conversion that loses data. Define NaN and rounding behavior separately. |
| Functions and control flow | Direct calls, immutable bindings, loops, folds and static effect handlers work. Recursive cycles are rejected. | Add typed function values, safe captures, controlled local updates, early exit and an explicit recursion policy. Pass a callback through a widget without losing its effect requirements or capturing expired memory. |
| Memory and lifetimes | Checked byte views, [bounded arenas](../bootstrap/lib/arena/), packed storage and [collections](../bootstrap/lib/collections/) work. Callers coordinate workspace offsets. | Introduce typed slices, unique mutable access, owned buffers, explicit allocators, safe arena reset and cleanup on every exit. Reject a return of a borrowed local and access after reset. Test allocation failure without aborting the caller. |
| Effects and resources | [Deferred plans](../bootstrap/lib/effect/) resolve statically, run synchronously and use one or two positional services and a numeric result. | Allow typed service sets, typed failures, scoped acquisition and release, cancellation and deadlines. Reject an omitted service at compile time and release a file exactly once on success, failure or cancellation. |
| Parallelism | Cooperative tasks and channels join local streams, clocks and [deterministic models](../bootstrap/models/). | Define a memory model and synchronization across OS threads. Prove exclusive writes or require synchronization. Replay a cancelled request and test backpressure without leaking tasks. |
| Core library | [Oil libraries](../bootstrap/lib/) cover UTF-8, JSON, CSV, compression, paths, dates, graphics, games and HTTP. | Standardize text versus arbitrary bytes, generic lists and maps, iteration, sorting, formatting, math and allocation errors. Replace manual cell layouts in one real command while tracking memory and elapsed time. |
| Network and OS | [Persistent Notes](../bootstrap/examples/notes/) stores data on disk and serves loopback HTTP. Linux programs have direct syscall helpers. | General network clients and listeners, DNS, secure transport, processes, environment, timers and portable file APIs. Test multiple clients, partial writes, disconnects and restart recovery. Treat production TLS as a separate security review. |
| Interoperability | The reference compiler has native extensions. Linux builds can use Oil alone. Wasm exports can call into a host. | Define stable calling conventions, layout checks, exported libraries and explicit foreign-call permissions. Make an optional ABI adapter pass a buffer both ways without adding a dependency to an ordinary Oil executable. |
| Compile-time facilities | The checker evaluates bounds and the reference tool can evaluate pure functions. | Add constant expressions for dimensions, type layout queries and constrained compile-time generation with work limits. Build a checked protocol table at compile time and diagnose an excessive evaluation budget. |

## What still makes shipping difficult

| Area | Baseline | Next acceptance test |
|---|---|---|
| Targets | Linux x64 and ARM64 self-host. [Wasm](../bootstrap/targets/wasm/) supports interactive scenes. [Windows x64](../bootstrap/targets/windows/) and [macOS ARM64](../bootstrap/targets/macos/) are experimental cross-generators. | Share language semantics. Test native installation, file I/O, errors, networking, self-build and reproducibility on real Windows, macOS and ARM64 hardware. Validate Wasm against the same portable programs. Wine and binary inspection cover only part of that work. |
| Project workflow | [opack](../bootstrap/tools/opack/) resolves vendored sources and checks lock hashes offline. | Integrate building, testing and incremental caching into the project command. Build and test two dependent packages from an empty cache with vendored sources. Defer a public registry until this works. |
| Agent and editor support | JSON checks, [ofmt](../bootstrap/tools/ofmt/), [oindex](../bootstrap/tools/oindex/), [olint](../bootstrap/tools/olint/) and [odoc](../bootstrap/tools/odoc/) exist. The reference tool has incremental `serve`. | Give both agents and editors type queries, multiple precise diagnostics, suggested edits, effect explanations, rename, completion and go-to-definition through the same checker and a language server. Recheck only affected declarations after an edit. |
| Testing and debugging | Reference tests, seed model replay, assertions and native comparison suites exist. | A single seed command should discover tests, reproduce a failure, print source locations and support coverage. Emit source maps, native debug symbols and useful stack traces. Test a release and a debug build from the same package. |
| Optimization and scale | Fast direct emission, specialized vector routines and command benchmarks. The seed accepts 4 MiB of combined source, a 16 MiB image and 64 live slots per function. | Measure compile latency, memory, image size and steady-state throughput on large packages. Compare optimization passes against the checked baseline, including ARM64 hardware and Wasm. Verify that observable effects retain their order. |
| Distribution and stability | Versioned source, seeds, checksums and reproducible self-builds. | Publish supported targets, versioned language and library contracts, signed releases, upgrade guidance, compatibility tests and a clear deprecation policy. Rebuild an old package using the next toolchain. |

## Recommended sequence

1. **Agree on one program.** Collect declarations before checking bodies.
   Port records into the seed and support private module names. Keep
   negative tests for cycles, field types, arithmetic and effects. Preserve
   byte-identical self-rebuilds on both Linux targets.
2. **Make invalid application states hard to express.** Add tagged variants,
   exhaustive matching, generic results, optionals and full-width payloads.
   Convert one Notes operation from numeric codes to a typed response.
3. **Make storage and callbacks safe.** Add the numeric widths, typed arrays,
   borrowing and scoped cleanup needed for a typed event and pixel buffer.
   Reproduce the same native and Wasm frames and accessibility trees.
4. **Make projects portable.** Ship the module-aware project command,
   language server, package tests and debugging information. Run a CLI,
   a game loop and a persistent service through it on supported hosts.
5. **Make concurrent services dependable.** Extend cancellation and
   backpressure to portable network operations. Test resource cleanup and replay
   before optimizing multicore throughput.

Keep the language core independent of mandatory external libraries.
Use third-party compilers, emulators and native tools as optional test
oracles. Track [performance](../bench/optimization.md) alongside correctness.
A lower median on a command benchmark says little about the cost of a frame,
a long-running server request or an incremental build.

The safety target should be explicit. A compiler can reject mismatched
types, missing effects, incomplete matches and arithmetic it cannot prove
safe. An OS can still fail a write, memory can run out and a peer can
disconnect. Return those failures as values and require callers to handle
them. Unchecked native capabilities, traps, infinite loops and incorrect
business logic need separate controls and tests.
