# What Oil needs for general-purpose development

See the [0.2 development ledger](oil-0.2.md) for current acceptance tests and the [agent review](agent-review.md) for measured source costs and failure cases.

The most useful next milestone is to let a developer write a small multi-file
application with typed state, handle every error by name, and build it from
a clean checkout using only an Oil seed. The compiler should tell an agent
which types, fields, effects and branches are missing.

## Progress across seven phases

The [original assessment](https://github.com/nearbycoder/oil/tree/7f9f3da90a5c30565fbdd03814a6da274a0c41b7)
found seven disagreements in thirteen small checker probes. The current
compilers agree on those thirteen, enums and rejecting an escaped loan.
The self-hosted seeds also accept borrowed slice parameters, typed
results, generic functions, enum payload records, loop exits and typed
recovery. The reference checker rejects these forms. The [portable
tests](../bootstrap/tests/portable/) check actual outputs as well as
acceptance and rejection.

| Phase | Working now | Next acceptance test |
|---|---|---|
| 1. Common language | [Records and multi-file tests](../bootstrap/tests/records/), [forward calls](../bootstrap/tests/forward/), ranges and loops on Linux and the reference compiler | Keep nominal types intact across modules with private names and aliases. |
| 2. Types and failures | [Generic result payloads](../bootstrap/tests/parametric/), [record-carrying enums](../bootstrap/tests/variants/), exhaustive matches and [checked signed arithmetic](../bootstrap/lib/int/) | Preserve semantics when reordering same-typed record fields. Infer nominal type arguments in a reusable container. |
| 3. Memory | [Read-only slice borrows](../bootstrap/tests/borrows/) reject writes and escapes. [Generational ownership](../bootstrap/lib/owned/) checks shared and exclusive loans at runtime. | Reject writes through other aliases and access after an arena reset. |
| 4. Effects | [Typed recovery](../bootstrap/tests/typed-effects/) and a [binary key/value server](../bootstrap/examples/kv/) with 16 concurrent local clients, deadlines and cancellation on Linux | Prove cleanup on cancellation and on error propagation. Support typed success values in plans. |
| 5. Platforms | Linux x64, Linux ARM64 and [Apple silicon](../bootstrap/targets/macos/) self-host. [Wasm](../bootstrap/targets/wasm/) and [Windows x64](../bootstrap/targets/windows/) support scalar records and 16 scalar result pairs. | Add borrows and enums to both generators. Rebuild the compiler on Windows. |
| 6. Developer tools | [Locked projects and opt-in caching](../bootstrap/tools/oproject/), [scoped rename](../bootstrap/tools/oindex/), formatting, linting and API documentation for generic signatures | Recheck only affected declarations and support editor queries with the same type checker. |
| 7. Performance | [Faster forward calls](../bench/order-followup/) and [deep and five-file directory walks](../bench/walk-followup/). The combined seed had lower medians on all 16 build inputs. | Retain direct-order speed across machines and reduce directory-walk losses in individual paired rounds. |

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
| Enum | Accept | Accept | Accept |
| Record | Accept | Accept | Accept |
| Record in enum | Reject | Accept | Accept |
| Sibling import | Accept | Accept | Accept |
| Forward call | Accept | Accept | Accept |
| Direct recursion | Reject | Reject | Reject |
| Range parameter | Accept | Accept | Accept |
| Guarded division | Accept | Accept | Accept |
| Unguarded division | Reject | Reject | Reject |
| Undeclared stdout | Reject | Reject | Reject |
| While loop | Accept | Accept | Accept |
| Loop exits | Reject | Accept | Accept |
| Break outside loop | Reject | Reject | Reject |
| Full-width success | Accept | Accept | Accept |
| Try binding | Accept | Accept | Accept |
| Typed result | Reject | Accept | Accept |
| Typed recovery | Reject | Accept | Accept |
| Borrowed slice | Reject | Accept | Accept |
| Borrow escape | Reject | Reject | Reject |
| Generic function | Reject | Accept | Accept |
| Generic mismatch | Reject | Reject | Reject |
| Generic result | Reject | Accept | Accept |
| Hidden error mismatch | Reject | Reject | Reject |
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

Both Linux seeds use a separate tag and preserve all 64 bits of
`18446744073709551615`, including through fallible bindings, folds and
handlers. The Windows generator and both standalone Wasm modes now
retain full-width payloads internally. For [Wasm host calls](../bootstrap/targets/wasm/#result-abi),
use `--wide-results` for the full range. The default packed ABI rejects
an exported payload above the 63-bit limit.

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
| Records and variants | The seed supports immutable scalar records and [exhaustive matches on record-carrying enums](../bootstrap/tests/variants/). | Add named field construction, nested records, tuples and destructuring. Adding a variant should identify every incomplete handler. |
| Generics and errors | The self-hosted [decoder](../bootstrap/tests/typed/pass/decoder.oil) returns a record or a named error with a byte offset. `try` propagates a matching error type. Functions infer up to four independent type arguments from scalars, ordinary slices and either side of a result. | Support nested results, optional values, generic containers and constrained functions. Preserve types inside `result<T, E>`. |
| Numbers and binary layout | The seed names `u64`, `bool`, `unit`, `bytes`, `slice` and `result`. Libraries provide [fixed point](../bootstrap/lib/fixed/) and [signed operations](../bootstrap/lib/int/). | Add fixed-width signed and unsigned integers, floats, checked casts, arrays, alignment, endianness and explicit overflow policy. Decode a signed image offset and reject a narrowing conversion that loses data. Define NaN and rounding behavior separately. |
| Functions and control flow | Direct calls, immutable bindings, [loop exits](../bootstrap/tests/loop-control/), folds and static effect handlers work. Recursive cycles are rejected. | Add typed function values, safe captures, controlled local updates, early function return and an explicit recursion policy. Pass a callback through a widget without losing its effect requirements or capturing expired memory. |
| Memory and lifetimes | [Scoped read-only views](../bootstrap/tests/borrows/), [bounded arenas](../bootstrap/lib/arena/), packed storage and [collections](../bootstrap/lib/collections/) work. Callers coordinate workspace offsets. | Introduce typed slices, unique mutable access, owned buffers, explicit allocators, safe arena reset and cleanup on every exit. Reject mutation through a different alias while a loan is live and reads after reset. Test allocation failure without aborting the caller. |
| Effects and resources | [Deferred plans](../bootstrap/lib/effect/) resolve statically, run synchronously and use one or two positional services with [typed failures](../bootstrap/tests/typed-effects/) and a numeric success value. | Allow typed service sets, typed successes, scoped acquisition and release, cancellation and deadlines. Reject an omitted service at compile time and release a file exactly once on success, failure or cancellation. |
| Parallelism | Cooperative tasks and channels join local streams, clocks and [deterministic models](../bootstrap/models/). | Define a memory model and synchronization across OS threads. Prove exclusive writes or require synchronization. Replay a cancelled request and test backpressure without leaking tasks. |
| Core library | [Oil libraries](../bootstrap/lib/) cover UTF-8, JSON, CSV, compression, paths, dates, graphics, games and HTTP. | Standardize text versus arbitrary bytes, generic lists and maps, iteration, sorting, formatting, math and allocation errors. Replace manual cell layouts in one real command while tracking memory and elapsed time. |
| Network and OS | [Persistent Notes](../bootstrap/examples/notes/) stores data on disk and serves loopback HTTP. Linux programs have direct syscall helpers. | General network clients and listeners, DNS, secure transport, processes, environment, timers and portable file APIs. Test multiple clients, partial writes, disconnects and restart recovery. Treat production TLS as a separate security review. |
| Interoperability | The reference compiler has native extensions. Linux builds can use Oil alone. Wasm exports can call into a host. | Define stable calling conventions, layout checks, exported libraries and explicit foreign-call permissions. Make an optional ABI adapter pass a buffer both ways without adding a dependency to an ordinary Oil executable. |
| Compile-time facilities | The checker evaluates bounds and the reference tool can evaluate pure functions. | Add constant expressions for dimensions, type layout queries and constrained compile-time generation with work limits. Build a checked protocol table at compile time and diagnose an excessive evaluation budget. |

## What still makes shipping difficult

| Area | Baseline | Next acceptance test |
|---|---|---|
| Targets | [Shared tests](../bootstrap/tests/portable/) compare Linux, Apple silicon, Windows x64 under Wine and two Wasm modes. [Crude](../bootstrap/targets/wasm/) uses the runtime mode for interactive scenes. | Check installation and networking on each OS. Support Windows self-builds and reproduce the Linux ARM64 compiler on native hardware. |
| Project workflow | [oproject](../bootstrap/tools/oproject/) runs locked builds and pure tests on Linux and Apple silicon, with a Bash driver and Oil helpers. Its optional whole-project cache always reruns tests. | Cache unchanged declarations, report invalidation across packages and support a single native entry point without a shell driver. |
| Agent and editor support | [oagent](../bootstrap/tools/oagent/) provides locked impact queries and tested rename and record-label patches. [Detailed call errors](../bootstrap/tests/call-diagnostics/), [ofmt](../bootstrap/tools/ofmt/), [oindex](../bootstrap/tools/oindex/), [olint](../bootstrap/tools/olint/) and [odoc](../bootstrap/tools/odoc/) exist. The reference tool has incremental `serve`. | Give both agents and editors type queries, multiple precise diagnostics, suggested edits, effect explanations, rename, completion and go-to-definition through the same checker and a language server. Recheck only affected declarations after an edit. |
| Testing and debugging | Reference tests, seed model replay, assertions and native comparison suites exist. | A single seed command should discover tests, reproduce a failure, print source locations and support coverage. Emit source maps, native debug symbols and useful stack traces. Test a release and a debug build from the same package. |
| Optimization and scale | Fast direct emission, specialized vector routines and command benchmarks. The seed accepts 4 MiB of combined source, a 16 MiB image and 64 live slots per function. | Measure compile latency, memory, image size and steady-state throughput on large packages. Compare optimization passes against the checked baseline, including ARM64 hardware and Wasm. Verify that observable effects retain their order. |
| Distribution and stability | Versioned source, seeds, checksums and reproducible self-builds. | Publish supported targets, versioned language and library contracts, signed releases, upgrade guidance, compatibility tests and a clear deprecation policy. Rebuild an old package using the next toolchain. |

## Recommended sequence

1. **Agree on one program.** Collect declarations before checking bodies.
   Port enums to the standalone Wasm generator and support private module names. Keep
   negative tests for cycles, field types, arithmetic and effects. Preserve
   byte-identical self-rebuilds on both Linux targets.
2. **Make invalid application states hard to express.** Add generic containers,
   optionals and typed record updates. [Labeled constructors](../bootstrap/tests/labeled/) already support field reordering.
   Convert one Notes operation from numeric codes to a typed response.
3. **Make storage and callbacks safe.** Add the numeric widths, typed arrays,
   exclusive borrowing and scoped cleanup needed for a typed event and pixel buffer.
   Reproduce the same native and Wasm frames and accessibility trees.
4. **Make projects portable.** Extend the project command with
   incremental builds, language server support and debugging information. Run a CLI,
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
