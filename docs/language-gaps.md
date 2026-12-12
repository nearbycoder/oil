# What Oil needs for general-purpose development

This is the gap list for [Oil v0.2.0](releases/v0.2.0.md). See the
[release ledger](oil-0.2.md) for checked cases and the [agent review](agent-review.md)
for measured source costs and failure cases. The release remains experimental.

The [sensor frame router](../bootstrap/examples/frame-router/) combines
generic records, named errors and guarded matches. The next milestone is
to preserve those checks through reusable containers, private module
names and incremental edits.

## Progress across seven phases

The [checker comparison](#two-compilers-different-contracts) exercises
checked constants, field guards, final enum wildcards, scalar options,
concrete option fields, loop exits, narrow unsigned integers and immutable
record updates in the Rust reference compiler and both Linux seeds.
The Linux seeds also accept checked `i64` arithmetic, an `i32` function
signature, generic records, typed results and borrowed slices.
Separate [fixed-array](../bootstrap/tests/native-arrays/) and
[slice parameter](../bootstrap/tests/borrow-conflicts/) suites cover
the native features added since the published `9ec3795f` snapshot.
For execution on other targets, see the
[portable fixtures](../bootstrap/tests/portable/)
and the [platform matrix](platform-bootstrap.md).

| Phase | Working now | Next acceptance test |
|---|---|---|
| 1. Common language | [Records and multi-file tests](../bootstrap/tests/records/), [forward calls](../bootstrap/tests/forward/), ranges and loops on Linux and the reference compiler | Keep nominal types intact across modules with private names and aliases. |
| 2. Types and failures | [Concrete](../bootstrap/tests/record-options/) and [generic option fields](../bootstrap/tests/generic-options/), [generic result payloads](../bootstrap/tests/parametric/), [record-carrying enums](../bootstrap/tests/variants/), exhaustive matches and [checked signed widths](../bootstrap/tests/signed-narrow/) | Pass a [generic record](../bootstrap/tests/generic-records/) with an optional field through a typed result. |
| 3. Memory | [Read-only slice borrows](../bootstrap/tests/borrows/) reject writes and escapes through a loan. [`--strict-borrows`](../bootstrap/tests/exclusive/) tracks known aliases through direct calls and folds, and [exact local workspace spans](../bootstrap/tests/strict-spans/). [Generational ownership](../bootstrap/lib/owned/) checks shared and exclusive loans at runtime. | Reject overlapping writes across helper calls and access after an arena reset. |
| 4. Effects | [Typed recovery](../bootstrap/tests/typed-effects/) and a [binary key/value server](../bootstrap/examples/kv/) with 16 concurrent local clients, deadlines and cancellation on Linux | Prove cleanup on cancellation and on error propagation. Support typed success values in plans. |
| 5. Platforms | Linux x64, Linux ARM64 and [Apple silicon](../bootstrap/targets/macos/) self-host. The [Wasm compiler module](../bootstrap/examples/wasm-compiler/) rebuilds under Node and the [Windows PE generator](../bootstrap/targets/windows/) on native Windows x64. | Execute the [Intel Mac samples](../bootstrap/targets/macos-x64/) on Intel hardware. |
| 6. Developer tools | [Locked projects and opt-in caching](../bootstrap/tools/oproject/), [scoped rename](../bootstrap/tools/oindex/), formatting, linting and API documentation for generic signatures | Compare incremental diagnostics with clean checks after editing a signature, a constant and an import. |
| 7. Performance | The [callback follow-up](../bench/agent/guard-followup/) reduced steady build time for one callback and 768 forward calls. Direct calls, dependency-ordered source and the compiler build slowed slightly. | Repeat on current seeds and physical ARM64. Keep direct calls and dependency order as controls. |

## Two compilers, different contracts

The [comparison runner](../scripts/compare-language.py) used a fresh
[Rust reference compiler](language.md) build and the Linux seeds from
`5b773234`. The reference and x64 seed ran on Linux x64.
The ARM64 seed ran under QEMU. These probes compare source
acceptance and first diagnostics from `check --json`. See the
[portable tests](../bootstrap/tests/portable/) for runtime comparisons.

Both Linux seeds agreed on all **123 probes**, including the first
diagnostic on every rejection. All three checkers accepted 31 programs
and rejected 69. Another 22 passed only on Linux. They exercise signed
integers, generics, typed results, typed recovery,
borrowed slices or records in enums. Only the reference accepted the
record with nine scalar fields.

The first 81 cases through **Exact zero divisor** enforce
shared behavior. For the 50 shared errors the runner checks the reference
diagnostic code and the Linux message. The next 41 cases enforce Linux
behavior and report the reference outcome. The final `f32` case allows
either outcome as long as both Linux seeds agree.

| Probe | Reference | x64 | arm64 |
|---|---|---|---|
| Enum | Accept | Accept | Accept |
| Ordered enum guards | Accept | Accept | Accept |
| Final wildcard | Accept | Accept | Accept |
| Guard failure and uncovered tag | Accept | Accept | Accept |
| Only wildcard | Accept | Accept | Accept |
| Duplicate wildcard | Reject | Reject | Reject |
| Guard binding in wildcard | Reject | Reject | Reject |
| Guarded wildcard | Reject | Reject | Reject |
| Wildcard payload | Reject | Reject | Reject |
| Misplaced wildcard | Reject | Reject | Reject |
| Unreachable wildcard | Reject | Reject | Reject |
| Wildcard on result | Reject | Reject | Reject |
| Wildcard on option | Reject | Reject | Reject |
| Missing fallback | Reject | Reject | Reject |
| Guard after fallback | Reject | Reject | Reject |
| Non-boolean guard | Reject | Reject | Reject |
| Unproved fallback divisor | Reject | Reject | Reject |
| Record | Accept | Accept | Accept |
| Labeled constructor | Accept | Accept | Accept |
| Duplicate field | Reject | Reject | Reject |
| Labeled update | Accept | Accept | Accept |
| Update base before field | Reject | Reject | Reject |
| Wrong update base type | Reject | Reject | Reject |
| Out-of-range field update | Reject | Reject | Reject |
| Sibling import | Accept | Accept | Accept |
| Forward call | Accept | Accept | Accept |
| Forward call from import | Accept | Accept | Accept |
| Forward narrow signature | Accept | Accept | Accept |
| Invalid forward argument | Reject | Reject | Reject |
| Direct recursion | Reject | Reject | Reject |
| Mutual recursion | Reject | Reject | Reject |
| Range parameter | Accept | Accept | Accept |
| Narrow unsigned | Accept | Accept | Accept |
| Possible u8 overflow | Reject | Reject | Reject |
| Out-of-range u16 | Reject | Reject | Reject |
| Oversized u32 bound | Reject | Reject | Reject |
| Guarded division | Accept | Accept | Accept |
| Unguarded division | Reject | Reject | Reject |
| Undeclared stdout | Reject | Reject | Reject |
| While loop | Accept | Accept | Accept |
| Loop exits | Accept | Accept | Accept |
| Break outside loop | Reject | Reject | Reject |
| Continue outside loop | Reject | Reject | Reject |
| Continue across fold | Reject | Reject | Reject |
| Break with pending value | Reject | Reject | Reject |
| Full-width success | Accept | Accept | Accept |
| Try binding | Accept | Accept | Accept |
| Scalar option | Accept | Accept | Accept |
| Missing none arm | Reject | Reject | Reject |
| Optional record field | Accept | Accept | Accept |
| Mixed optional fields | Accept | Accept | Accept |
| Optional field in fold | Accept | Accept | Accept |
| Wrong optional field type | Reject | Reject | Reject |
| Wrong optional field update | Reject | Reject | Reject |
| Wrong projected option type | Reject | Reject | Reject |
| Try on optional field | Reject | Reject | Reject |
| Missing none on field | Reject | Reject | Reject |
| Stale divisor after update | Reject | Reject | Reject |
| Narrow option payload | Reject | Reject | Reject |
| Nested option payload | Reject | Reject | Reject |
| Ninth record word | Reject | Reject | Reject |
| Full option record budgets | Accept | Accept | Accept |
| Seventeenth parameter word | Reject | Reject | Reject |
| Sixty-fifth live slot | Reject | Reject | Reject |
| Checked constants | Accept | Accept | Accept |
| Constant precedence | Accept | Accept | Accept |
| Imported constant in bounds | Accept | Accept | Accept |
| Constant and field label | Accept | Accept | Accept |
| Constant guard on field | Accept | Accept | Accept |
| Guard on different record | Reject | Reject | Reject |
| Forward constant | Reject | Reject | Reject |
| Shadowed constant | Reject | Reject | Reject |
| Call in initializer | Reject | Reject | Reject |
| Constant outside range | Reject | Reject | Reject |
| Oversized computed bound | Reject | Reject | Reject |
| Zero divisor in bound | Reject | Reject | Reject |
| Intermediate constant overflow | Reject | Reject | Reject |
| Exact remainder divisor | Accept | Accept | Accept |
| Singleton mask | Accept | Accept | Accept |
| Varying mask | Reject | Reject | Reject |
| Exact zero divisor | Reject | Reject | Reject |
| Record in enum | Reject | Accept | Accept |
| Typed result | Reject | Accept | Accept |
| Typed recovery | Reject | Accept | Accept |
| Borrowed slice | Reject | Accept | Accept |
| Borrow escape | Reject | Reject | Reject |
| Generic function | Reject | Accept | Accept |
| Generic mismatch | Reject | Reject | Reject |
| Generic result | Reject | Accept | Accept |
| Hidden error mismatch | Reject | Reject | Reject |
| Generic record | Reject | Accept | Accept |
| Generic record update | Reject | Accept | Accept |
| Optional field in generic record | Reject | Accept | Accept |
| Type parameter as option payload | Reject | Accept | Accept |
| Option as type argument | Reject | Reject | Reject |
| Option record in enum | Reject | Accept | Accept |
| Option record in typed result | Reject | Accept | Accept |
| Nine scalar fields | Accept | Reject | Reject |
| Conflicting generic fields | Reject | Reject | Reject |
| Changed type in full update | Reject | Reject | Reject |
| Reused local type parameter | Reject | Accept | Accept |
| Type parameter before record | Reject | Reject | Reject |
| Type parameter before enum | Reject | Reject | Reject |
| Type parameter before imported constant | Reject | Reject | Reject |
| Type parameter after imported constant | Reject | Reject | Reject |
| Full-width i64 | Reject | Accept | Accept |
| Checked i64 arithmetic | Reject | Accept | Accept |
| Negative i64 remainder | Reject | Accept | Accept |
| Guarded i64 increment | Reject | Accept | Accept |
| Guarded i64 division | Reject | Accept | Accept |
| Guarded i64 field and wildcard | Reject | Accept | Accept |
| Out-of-range i64 argument | Reject | Reject | Reject |
| Below i64 minimum | Reject | Reject | Reject |
| Possible i64 overflow | Reject | Reject | Reject |
| Minimum i64 divided by -1 | Reject | Reject | Reject |
| Minimum i64 modulo -1 | Reject | Reject | Reject |
| Disjoint i64 divisor range | Reject | Reject | Reject |
| Mixed i64 and u64 | Reject | Reject | Reject |
| Signed i32 | Reject | Accept | Accept |
| Widen signed difference | Reject | Accept | Accept |
| Negate signed subrange | Reject | Accept | Accept |
| Overflow signed i8 | Reject | Reject | Reject |
| Float f32 | Reject | Reject | Reject |

Reproduce from the root of a Linux checkout at `79e38139` with Cargo
dependencies cached locally. Put the absolute path to
`qemu-aarch64` in `QEMU_AARCH64` on x64, or use `QEMU_X86_64` on ARM64.
With no emulator configured, the runner omits the other CPU's column.

```sh
cargo build --locked --offline --release
(cd bootstrap && sha256sum -c SHA256SUMS)
python3 scripts/compare-language.py
bootstrap/tests/signed-narrow/verify.sh bootstrap/seeds
```

### What the checks distinguish

* **Declaration order.** An imported function can call a later function
  in its importer. All three checkers enforce the later parameter range.
  [Unsigned constants](../bootstrap/tests/const/) and unsigned range
  endpoints can use earlier constants, including imported ones. Every
  step must fit `u64`. Even `(18446744073709551615+1)-1` fails.
  A field label can share a constant's name. A parameter cannot.
* **Guard scope.** A direct comparison with a named constant can prove
  that `r.d` is a safe divisor. It gives no proof for `s.d`. A failed
  [enum guard](../bootstrap/tests/match-guards/) gives no proof for
  the next arm. A final
  [wildcard](../bootstrap/tests/wildcards/) covers unmentioned variants
  and failed guards. It binds no payload and takes no guard. Results and
  options still need both named arms.
* **Type parameter scope.** Linux allows unrelated generic declarations
  to reuse `T`. A global record, enum or constant named `T` conflicts
  with that parameter, even in a later declaration. Reversing the
  [sibling imports](../bootstrap/tests/imports/) gives the same rejection.
  The reference parser stops at the opening `<` of the generic declaration.
* **Option fields.** Both the [reference](../tests/record_options.rs) and
  [Linux seeds](../bootstrap/tests/record-options/) accept `option<u64>`,
  `option<bool>` and `option<bytes>` fields. The declaration gives `none`
  its type in constructors and updates. Selecting a field preserves that
  type. Copying a boolean option into a numeric option fails with
  `E020` in the reference and `record field type mismatch` on Linux.
  Linux, Apple silicon, Windows x64 and both Wasm modes also accept a
  [generic field](../bootstrap/tests/generic-cross/)
  such as `record Box<T>(item:option<T>);` when `T` resolves to `u64`,
  `bool` or `bytes`. See the [reading cache](../bootstrap/examples/reading-cache/).
  Passing an option as `T`, nesting options and using `option<T>` in
  a generic function signature remain unsupported.
* **Optional results.** Linux, Apple silicon, Windows x64 and Wasm
  accept [`result<option<bytes>, u64>`](../bootstrap/tests/result-option-cross/)
  and equivalents with `bool` or `u64` inside the option. A successful
  `try` leaves the option intact. An option in the error arm, a different
  error type or a type variable inside the option remains unsupported.
* **Field layout.** Each embedded option uses two words even when absent.
  Four options fill the eight-word record budget. Two such parameters
  fill 16 argument words and six more copies fill 64 live slots. Both
  checkers reject one extra word at each limit. For records with only
  scalar fields, the reference permits more than eight fields.
* **Signed bounds.** Linux proves that `(x*2+3)/4` fits `i64[-1..=3]`
  for `x` in `-5..=5`. Division truncates toward zero. Both division
  and remainder reject the minimum `i64` paired with `-1`. A guard
  `d>0` proves `42/d` safe. For an unrestricted signed divisor, `d!=0`
  would need two disjoint intervals and the checker tracks one. The
  reference reports unknown type `i64` before checking the arithmetic.
  The [native tests](../bootstrap/tests/signed-native/) compare both
  Linux backends with Python integer calculations.
* **Signed widths.** The `i32` probe checks only an identity function.
  Both Linux seeds accept `fn identity(x:i32)->i32{x}`. The reference
  reports `E002` for the unknown type `i32`. The separate
  [signed-width suite](../bootstrap/tests/signed-narrow/) checked
  `i8`, `i16` and `i32` against explicit `i64` intervals using the same
  seeds. On each host, 9,813 output values matched and 140 invalid
  builds per target failed as expected. For each target, both compilers
  produced identical executable bytes for the two forms.

[Loop exits](../bootstrap/tests/loop-control/) can target an enclosing
loop body, but cannot cross a fold or leave pending operands.

The **Full-width success** probe passes `18446744073709551615` to a function returning
`ok(x)`. The separate [portable runtime test](../bootstrap/tests/portable/wide.oil)
exercises both result tags through calls and propagation. For [Wasm host
calls](../bootstrap/targets/wasm/#result-abi), use `--wide-results` for
the full range. The default packed ABI traps on an exported payload above
the 63-bit limit.

### Array and loan checks outside the 123 probes

[Fixed arrays](../bootstrap/tests/native-arrays/) of type `[u64; N]`
hold one to eight words. Lengths and bracket indices accept unsigned
constant expressions including module constants. For a runtime index,
[`array_get`](../bootstrap/tests/array-get/) returns `ok(value)` or
`err(index)`. Each payload has the full `u64` range. [`array_with`](../bootstrap/tests/array-with/)
replaces one element at a constant index in a copy. Every element of
the original runs before the replacement, including the discarded slot.

| Target | Literals and constant reads | Constant updates |
|---|---|---|
| Linux x64 and emulated ARM64 | At `873b4686`, each compiler checked all 36 positions against records and rejected 70 invalid cases. | At `be93fe4b`, both checked all 36 updates and 54 rejections. |
| [Apple silicon](platform-bootstrap.md) | Ran [window.oil](../bootstrap/tests/native-arrays/window.oil) with `873b4686`. | Ran [copy.oil](../bootstrap/tests/array-with/copy.oil) with `be93fe4b`. |
| [Wasm standalone and runtime](../bootstrap/targets/wasm/#fixed-arrays) | At `5296a5c0`, 67 of 70 native rejection messages and offsets matched. | At `655d6765`, 52 of 54 matched. The test calls the example's callback directly. |
| [Windows x64 PE](../bootstrap/targets/windows/#fixed-arrays) | At `857cfe98`, the generators checked all 36 positions. | The third-stage compiler on Windows rebuilt 16 array programs, including ten updates, and checked 128 array rejections. |

The [cross-target suite](../bootstrap/tests/array-cross/) runs 12
programs and checks 94 rejections on both Linux targets and both Wasm
modes. The two compiler hosts produced identical bytes for each of the
48 images. These checks exclude the Rust reference compiler.

The [runtime index fixture](../bootstrap/tests/portable/indexed.oil) at
`69977683` also passed on Apple silicon and Windows x64 hardware, both
Linux targets and both Wasm modes. ARM64 Linux ran under QEMU. A failed
first lookup skips the second lookup and all of its effects.
The [update fixture](../bootstrap/tests/portable/checked-update.oil)
at `95032c38` also passed on these hosts. Both arguments and the
replacement run once in order even when an index is out of bounds.
One return word holds the result tag, so the updated array must fit
in seven words. Constant updates support all eight.

[Arrays of optional values](../bootstrap/tests/option-arrays/) accept
one through four `option<u64>`, `option<bool>` or `option<bytes>` elements.
A checked read distinguishes an invalid slot from an absent value or
a present zero. A checked update needs an extra result word and accepts
up to three elements. The [same programs](../bootstrap/tests/option-array-cross/)
run on Linux, Darwin, PE and both Wasm modes.

If a function borrows one ordinary slice parameter while it may write
through another, [strict checking](../bootstrap/tests/borrow-conflicts/)
requires distinct origins at the call. Wrappers propagate this constraint.
Passing one slice twice is valid if the function only reads both.
Each Linux compiler checked all 120 pairs of 16 parameters. The
[view suite](../bootstrap/tests/loan-views/) has 19 strict-only rejections
and two in both modes. Disjoint subslices can share an origin.
When both byte ranges are known, strict checks also reject overlapping
writes through independent slices and direct workspace operations.
All 2,588 mutations in the [literal interval suite](../bootstrap/tests/loan-intervals/)
are now rejected. The [record suite](../bootstrap/tests/loan-records/)
also rejects 82 formerly accepted mutations and passes all 90 stable
controls. This includes replacing a borrowed field with a disjoint slice.
The compiler preserves [selected payloads](../bootstrap/tests/field-spans/)
through `match` and `try`, and follows [literal lengths](../bootstrap/tests/loan-literals/)
through copies and branches with equal lengths. The checker follows
[up to two straight-line stores](../bootstrap/tests/helper-stores/)
or a [bounded copy](../bootstrap/tests/helper-copies/) through direct calls.

At `ee4b705d`, the [ownership suite](../bootstrap/tests/ownership-probes/)
rejects all 46 mutations and four tracked aliases while allowing all 37
stable controls. The last seven cases cover local stdout commits, a
deferred handler, a record position, an enum wrapper, a guard and a
result carrying a second descriptor. These checks run on Linux x64,
Linux ARM64 under QEMU and Apple silicon.

At `08aa53d3` all three hosts also rejected the last two overlapping
[helper chains](../bootstrap/tests/helper-chains/) and twelve more
[capture cases](../bootstrap/tests/capture-edge/). All 41 helper controls
and 55 capture controls still pass. The checker can lose information
after a third store, a write through an unknown destination, a
nonuniform loop or a later commit by the same helper. For example,
the [literal suite](../bootstrap/tests/loan-literals/) still observes
changed bytes with a destination or capacity supplied as a parameter.
Run [oloan](../bootstrap/tools/oloan/) and review unknown destinations.
A borrow cannot freeze bytes or keep an allocation alive through a reset.

Both Apple silicon seeds rejected
[an aliased call](../bootstrap/tests/loan-views/fail/aliased_params.oil)
in strict mode. The Windows and Wasm array checks do not test this rule.

## What to borrow

| Reference | Useful model for Oil | Design decision for Oil |
|---|---|---|
| Rust | [Ownership and borrowing](https://doc.rust-lang.org/book/ch04-00-understanding-ownership.html), [generics and traits](https://doc.rust-lang.org/book/ch10-00-generics.html), [Cargo](https://doc.rust-lang.org/cargo/) | Give values and resources clear owners. Start with scoped borrows and explicit transfers. Provide one reproducible project command. |
| Gleam | [Custom types](https://tour.gleam.run/data-types/custom-types/), [generic data](https://tour.gleam.run/data-types/generic-custom-types/), [exhaustive matching](https://tour.gleam.run/flow-control/case-expressions/) and [integrated tooling](https://gleam.run/) | Make states and errors easy to model. Report missing cases to people and agents. Gleam's Erlang runtime is a separate deployment choice. |
| Zig | [Explicit allocation, low-level control and compile-time evaluation](https://ziglang.org/learn/overview/), [build graph and caching](https://ziglang.org/learn/build-system/) | Keep allocations visible, make target layout testable and let projects cross-compile offline. Extend checked constant expressions with explicit work limits. |

Oil already checks effects and proves some integer bounds. Preserve those
checks through generics, inlining and every backend. Reproducing all three
languages' runtimes or syntax would pull those goals in different directions.

## Language and library gaps

The rows are ordered by their dependencies. Each last column is a proposed
release test. The examples name observable behavior, independent of syntax.

| Area | What works now | Missing capability and a test for it |
|---|---|---|
| One language | Linux shares a parser and checker between CPUs. Wasm and Windows have separate subsets. | Define one grammar, typed representation and capability table. Run the same success and rejection corpus across targets, with an explicit diagnostic for unavailable OS features. |
| Modules | [File-local functions](../bootstrap/tests/private-functions/) allow two modules to use the same private name. Ordinary functions remain shared. [ovis](../bootstrap/tools/ovis/) can require direct imports on locked projects. | Extend privacy to types and constants. Add module aliases and stable interfaces for independent compilation. |
| Records and variants | Both checkers support [labeled constructors](../bootstrap/tests/labeled/), [immutable updates](../bootstrap/tests/updates/) and guarded enum arms. Linux also accepts [record payloads](../bootstrap/tests/variants/). | Add nested records, tuples and destructuring. Adding a variant should identify every incomplete handler. |
| Generics and errors | The self-hosted [decoder](../bootstrap/tests/typed/pass/decoder.oil) returns a record or a named error with a byte offset. `try` propagates a matching error type. Linux infers up to four type parameters for generic records and functions, including through `result<T,E>`. Both checkers support concrete option fields. Linux also infers `option<T>` in generic records. | Carry generic records through results, allow `option<T>` in generic function signatures and define constraints on type parameters. |
| Numbers and binary layout | Both checkers treat [`u8`, `u16` and `u32`](../bootstrap/tests/narrow/) as bounds on a machine word. Linux also checks [`i64` intervals](../bootstrap/tests/signed-native/) and [signed widths](../bootstrap/tests/signed-narrow/). Libraries provide [fixed point](../bootstrap/lib/fixed/), [signed conversions](../bootstrap/lib/decimal-signed/) and [software binary32](../bootstrap/lib/float32/). | Add native floats, checked casts and explicit storage layout. Decode a signed image offset and reject a narrowing conversion that loses data. Define NaN and rounding behavior separately. |
| Arrays | [Native arrays](../bootstrap/tests/native-arrays/) cross internal calls, branches and folds. [Checked reads](../bootstrap/tests/array-get/) return the value or the missed index. [Checked updates](../bootstrap/tests/array-set/) return a copy or the missed index for up to seven unsigned words. [Optional elements](../bootstrap/tests/option-arrays/) distinguish a missing value from an invalid index. [oarray](../bootstrap/tools/oarray/) lowers nongeneric record elements. | Support array fields, nested arrays and generic elements. |
| Functions and control flow | Direct calls, immutable bindings, [loop exits](../bootstrap/tests/loop-control/), folds and static effect handlers work. Linux also accepts named [pure callbacks](../bootstrap/tests/callbacks/) as parameters. Recursive cycles are rejected. | Allow stored and returned functions, safe captures, controlled local updates, early function return and an explicit recursion policy. Pass a callback through a widget without losing its effect requirements or capturing expired memory. |
| Memory and lifetimes | [Scoped read-only views](../bootstrap/tests/borrows/), [bounded arenas](../bootstrap/lib/arena/), packed storage and [collections](../bootstrap/lib/collections/) work. Callers coordinate workspace offsets. | Introduce typed slices, unique mutable access, owned buffers, explicit allocators, safe arena reset and cleanup on every exit. Reject mutation through overlapping descriptors while a loan is live and reads after reset. Test allocation failure without aborting the caller. |
| Effects and resources | [Deferred plans](../bootstrap/lib/effect/) resolve statically, run synchronously and use one or two positional services with [typed failures](../bootstrap/tests/typed-effects/) and a numeric success value. | Allow typed service sets, typed successes, scoped acquisition and release, cancellation and deadlines. Reject an omitted service at compile time and release a file exactly once on success, failure or cancellation. |
| Parallelism | Cooperative tasks and channels join local streams, clocks and [deterministic models](../bootstrap/models/). | Define a memory model and synchronization across OS threads. Prove exclusive writes or require synchronization. Replay a cancelled request and test backpressure without leaking tasks. |
| Core library | [Oil libraries](../bootstrap/lib/) cover UTF-8, JSON, CSV, compression, paths, dates, graphics, games and HTTP. | Standardize text versus arbitrary bytes, generic lists and maps, iteration, sorting, formatting, math and allocation errors. Replace manual cell layouts in one real command while tracking memory and elapsed time. |
| Network and OS | [Persistent Notes](../bootstrap/examples/notes/) stores data on disk and serves loopback HTTP. A [Linux client](../bootstrap/examples/http-client/) revalidates a binary download over a local connection. | Add outbound TCP, DNS, secure transport and portable process and file APIs. Test partial writes, disconnects and restart recovery. Treat production TLS as a separate security review. |
| Interoperability | The reference compiler has native extensions. Linux builds can use Oil alone. Wasm exports can call into a host. | Define stable calling conventions, layout checks, exported libraries and explicit foreign-call permissions. Make an optional ABI adapter pass a buffer both ways without adding a dependency to an ordinary Oil executable. |
| Compile-time facilities | Linux and the [reference compiler](../tests/reference_const.rs) check `u64` constants and arithmetic in unsigned range bounds. Every intermediate must fit. The reference tool can evaluate pure functions. | Add type layout queries and constrained compile-time generation with work limits. Build a checked protocol table at compile time and diagnose an excessive evaluation budget. |

## What still makes shipping difficult

| Area | Baseline | Next acceptance test |
|---|---|---|
| Targets | [Shared tests](../bootstrap/tests/portable/) compare Linux, Apple silicon, Windows x64 on hardware and under Wine, and two Wasm modes. [Crude](../bootstrap/targets/wasm/) uses the runtime mode for interactive scenes. | Check installation and networking on each OS. Reproduce the Linux ARM64 compiler on native hardware. |
| Project workflow | [oproject](../bootstrap/tools/oproject/) runs locked builds and pure tests on Linux and Apple silicon. It reuses verified helpers and eligible runners. Tests always execute. The [Linux replay](../bootstrap/tests/project-cache-replay/) covers interrupted writes, stricter policies and moved tests. | Reuse unchanged declarations across packages. [First cached builds](../bench/agent/project-edits-next/) after valid edits still cost 4.17–4.81 ms more than clean builds on two Linux x64 projects. Support one native entry point without a shell driver. |
| Agent and editor support | [oagent](../bootstrap/tools/oagent/) provides locked impact queries and tested rename and record-label patches. [Detailed call errors](../bootstrap/tests/call-diagnostics/), [ofmt](../bootstrap/tools/ofmt/), [oindex](../bootstrap/tools/oindex/), [olint](../bootstrap/tools/olint/) and [odoc](../bootstrap/tools/odoc/) exist. The seeds offer [multiple diagnostics](../bootstrap/tests/multi/). Linux [olsp](../bootstrap/tools/olsp/) supports single-file hover, go-to-definition and optional diagnostics through [ocheck](../bootstrap/tools/ocheck/). The reference tool has incremental `serve`. | Add cross-file navigation, type queries, repairs, effect explanations, rename and completion to the language server. Recheck only affected declarations after an edit. |
| Testing and debugging | Reference tests, seed model replay, assertions, native comparisons and [Linux address maps](../bootstrap/tools/oaddr/) exist. | A single seed command should discover tests, reproduce a failure, print source locations and support coverage. Extend address maps to other targets and add debug symbols and useful stack traces. Test a release and a debug build from the same package. |
| Optimization and scale | Fast direct emission, specialized vector routines and command benchmarks. The seed accepts 4 MiB of combined source, a 16 MiB image and 64 live slots per function. | Measure compile latency, memory, image size and steady-state throughput on large packages. Compare optimization passes against the checked baseline, including ARM64 hardware and Wasm. Verify that observable effects retain their order. |
| Distribution and stability | Versioned source, seeds, checksums and reproducible self-builds. | Publish supported targets, versioned language and library contracts, signed releases, upgrade guidance, compatibility tests and a clear deprecation policy. Rebuild an old package using the next toolchain. |

## Recommended sequence

1. **Agree on one program.** Check visibility and private module names in
   the compiler. Keep [guarded variants](../bootstrap/tests/portable/guards.oil)
   in the shared execution corpus alongside negative tests for cycles,
   field types, arithmetic and effects. Preserve
   byte-identical self-rebuilds on both Linux targets.
2. **Make invalid application states hard to express.** Carry a generic
   container with an `option<T>` field through a typed result. Convert one
   Notes operation from numeric codes to a typed response.
3. **Make storage and callbacks safe.** Extend arrays to typed event
   records and dynamic pixel access. Add exclusive borrowing and scoped cleanup.
   Reproduce the same native and Wasm frames and accessibility trees.
4. **Make projects portable.** Extend the project command with
   incremental builds, project-wide language server support and debugging
   information. Run a CLI, a game loop and a persistent service through it
   on supported hosts.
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
