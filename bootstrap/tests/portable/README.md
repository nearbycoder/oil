# One Oil corpus across targets

From the repository root on Linux x64 or ARM64, run

```sh
bootstrap/tests/portable/verify.py
bootstrap/tests/portable/verify.py --mac my-mac
```

The Python 3.9+ runner uses the checked-in Oil seeds and builds the standalone
Wasm and Windows generators from Oil. Every backend checks the following
26 programs against fixed stdout bytes and a successful exit. The 120
shared negative cases must exit 2 with the expected diagnostic on stderr,
empty stdout and no output file.

* [generic-option.oil](generic-option.oil) specializes the same record
  with optional flags and byte strings. A missing flag differs from
  `false`, and clearing an updated record preserves the original.
  Rejections cover untyped absence, a slice payload and a conflicting
  update. The [cross-target matrix](../generic-cross/) also compares
  each generic program with a concrete record version.
* [numbers.oil](numbers.oil) exercises full-width unsigned arithmetic,
  forward calls, a nonzero divisor guard and range narrowing in both arms.
* [indexed.oil](indexed.oil) uses `array_get` to read an ID and then select
  a value from an updated copy. Its trace distinguishes a successful
  maximum `u64` from that same value as an invalid index. It checks the
  order of element, replacement and index effects and the early exit on
  `try`. Rejections cover invalid receiver and index types, constant reads
  outside the array and dynamic updates through `array_with`.
* [checked-update.oil](checked-update.oil) uses two `array_set` calls to
  change a seven-word value. The trace records the array, index and value
  arguments as `a`, `i` and `v`. A missed first update still evaluates
  the replacement and skips the second update. The original survives
  both updates. Five invalid programs check payload shape, replacement
  and index types, and the seven-word limit.
* [signed.oil](signed.oil) checks signed division and remainder, both
  endpoints of the signed range and a subtraction with negative output.
  Rejections cover possible overflow in six operations and zero divisors.
* [signed-guards.oil](signed-guards.oil) uses a record update and two
  sign tests to divide by a field only when it is nonzero. Zero and a
  second variant both take the final wildcard. Four invalid matches
  check wildcard order, reachability, duplication and guards.
* [flow.oil](flow.oil) checks that `try` calls its input once and skips
  the next effect on error.
* [wide.oil](wide.oil) sends the highest bit and the largest u64 through
  both result tags, calls, `try` and `match`. Use `--no-wide` to skip
  just this case on Windows and both Wasm modes.
* [narrow.oil](narrow.oil) combines `u8`, `u16` and `u32` fields to compute
  an end offset above the largest `u32`. A `u8[1..=255]` stride proves
  that division is safe. Eleven shared rejections cover out-of-range
  bindings, calls, returns and record updates, invalid literal and computed
  bounds and narrow result payloads.
* [signed-widths.oil](signed-widths.oil) subtracts two `i16` coordinates.
  The declared `i32[-65535..=65535]` return range lets the caller pass the
  difference to a function that clips it to `i8`. Two guards prove the
  middle branch fits. Adding the step at either `i32` endpoint checks that
  the sum can exceed that width. Eight rejections cover a binding, a call,
  negation of the minimum, a missing upper guard, invalid bounds, mixing
  signed and unsigned values and an option payload. Use `--no-narrow` to
  skip both width programs and their rejections on every target.
* [records.oil](records.oil) uses a fold to swap two readings in an
  immutable record while preserving the original. A bounded field proves
  the divisor is nonzero. The checker rejects an unknown field, an
  out-of-range constructor argument and a different record type with
  the same layout.
* [record-options.oil](record-options.oil) passes two eight-word records
  to one function. Three optional fields sit beside a bounded unsigned
  divisor and a signed offset. The trace checks override and base order,
  preservation of the original and the distinction between absence,
  zero, false and empty bytes.
* [record-option-limits.oil](record-option-limits.oil) carries a seven-word
  record through both result arms and an enum. A guard observes the updated
  option tag. The enum fills eight words, and retaining seven local copies
  alongside the parameter fills all 64 live slots.
* [labeled.oil](labeled.oil) builds a record in a different field order.
  The trace checks that arguments run once in written order, even during
  projection. Duplicate, missing and unknown labels must fail.
* [updates.oil](updates.oil) copies a point and replaces some or all of
  its fields while keeping the original intact. The trace checks that
  overrides run once in written order and the base runs once at the end,
  even when every field is replaced. Rejections cover a different record
  with the same layout, a field after the base and a positional override.
* [typed.oil](typed.oil) propagates a `bytes` error through `try` as the
  success type changes from `bool` to `slice` to `u64`.
  Successful views observe writes made after selection. Rejections cover
  a wrong payload, a mismatched error type at a call and incompatible
  error types across `try`.
* [band.oil](band.oil) passes a `Band` record and a `result<u64, bytes>`
  reading to one helper. It returns `result<bool, bytes>` for readings
  at each endpoint and just outside the band. A missing reading passes
  through `try` with its original error message.
* [guards.oil](guards.oil) traces a single evaluation of an enum subject,
  interleaved guards on record and bytes payloads, short-circuiting and
  fallback selection. Rejections cover a missing fallback, a guard after
  a fallback, a non-boolean predicate, an out-of-scope binding and
  inconsistent branch types.
* [guard-loop.oil](guard-loop.oil) uses a guarded arm to prove a divisor
  nonzero. Other arms skip the current iteration or end the loop. A
  negative case tries to reuse the divisor proof in a fallback.
* [options.oil](options.oil) distinguishes absent values from a present
  zero, false or empty string and preserves the largest u64. Rejections
  cover ambiguous `none`, an incomplete match and a wrong payload type.
* [nested-options.oil](nested-options.oil) nests `none` arms in both
  statements and expressions. Neither arm adds a local. A third match
  dispatches on an enum before execution resumes in the enclosing arms.
  Rejections check outer arm coverage, duplicate arms, payload rules,
  binding scope and possible zero divisors in a payload or merged result.
* [nested-guards.oil](nested-guards.oil) traces calls returning enums
  as the subjects of an outer match and its guard predicates. A false
  guard must preserve the original payload for later arms. The checker
  rejects non-boolean guards and a divisor proof about another payload.
  Both nested fixtures reuse names in sibling arms. Three negative cases
  shadow active bindings and check the diagnostic for each compiler.
* [constants.oil](constants.oil) computes field and return bounds from
  earlier constants. Rejections cover forward references, duplicate or
  shadowed names, calls, out-of-range declarations and overflow or zero
  divisors in intermediate calculations.
* [field-guards.oil](field-guards.oil) narrows an immutable count in a
  match guard and checks the updated record separately. Rejections cover
  a replaced field, a different binding and an inclusive upper bound
  that still permits an invalid increment.
* [constant-guards.oil](constant-guards.oil) uses all five operator
  precedence levels, the full unsigned range and named constants on both
  sides of field comparisons. A reversed strict comparison proves an
  increment safe. An equality test protects division in the other branch.
  Rejections check that a proof cannot carry over to a different field,
  a computed expression, a fallback or code after the branch.
* The runner generates a chain of 2,048 constants and uses the last
  value inside 512 pairs of parentheses in a parameter bound. It compares
  the entire executable with a separately compiled literal control and
  expects `2048` on stdout. Separate rejections add one declaration or
  one pair of parentheses. The literal control is built only and is
  excluded from program counts.

## Optional field limits

The two option-field programs share eleven rejections covering payloads,
field types and bounds, incomplete matches, misuse of `try`, record width,
enum and result payload width and live slots. Each checks the complete
diagnostic message. For an invalid field bound, Wasm reports
`argument outside declared range` and native targets report
`field outside declared range`. All targets report
`too many local slots (limit 64)` for a 65th local word.

[record-option-arguments.oil](record-option-arguments.oil) passes two
eight-word records and a final boolean. Calling the same function with
both boolean values checks that the seventeenth word selects the right
record and preserves every tag and payload.

* Linux, macOS and Windows reject both the isolated signature and the
  full program with `too many argument slots`. Their limit is 16 words.
* Both Wasm modes execute the full program. They reject 17 source
  parameters with `too many parameters` and nine parameters occupying
  65 words with `too many local slots (limit 64)`.

## Seed-specific cases

The Linux and Apple silicon seeds also reject a narrow enum payload and
run four additional programs. Each has three related rejection checks.

* [readings.oil](readings.oil) recovers a cached reading from a record
  inside an error variant. A generic function forwards the result. Missing
  readings skip an iteration and end-of-stream stops the loop. Rejections
  cover jumps outside a loop, an unknown error type and a recovery handler
  taking the wrong record.
* [generics.oil](generics.oil) infers types across nested calls with
  booleans, bytes, full-width integers and slices. Rejections cover
  conflicting arguments for one type parameter, a borrowed slice as a
  type argument and an unused type parameter.
* [packet.oil](packet.oil) decodes a read-only borrowed slice into a typed
  `result<Header, DecodeError>` and exercises both a truncated input and
  an invalid kind. The checker rejects returning a loan inside a result,
  writing through a borrowed subslice and propagating a numeric error
  into a bytes error.
* [callbacks.oil](callbacks.oil) composes two named functions in both
  orders, invoking one directly through its parameter and forwarding
  the other. Rejections cover effects, a wrong result type and a
  restricted parameter.

## Runners and totals

Linux uses QEMU for the other CPU when available. Set `QEMU_AARCH64`
or `QEMU_X86_64` to an emulator path if it is outside PATH. Node runs
both Wasm modes. Wine runs Windows x64 images in a temporary prefix.
Set `WINE` to the Wine executable if needed. Without a runner, that
target still builds and checks rejections, and prints `SKIP execution`.
Wine results do not establish compatibility on Windows hardware.

Linux also runs the Apple silicon seed and its output in the
[ARM64 harness](../../targets/macos/verify_shared.py), using QEMU on
x64. It validates each Mach-O signature, moves the instruction stream
to a different base and adapts Darwin system calls to Linux. This
exercises the PC-relative callback addresses in relocated code offline.
Without ARM64 execution the runner builds the Linux cross-compiler and
checks builds and rejections only.

`--mac HOST` sends only the Apple silicon seed, the runner and the Oil
fixtures to a trusted Mac over noninteractive SSH. The Mac compiles and
runs the tests in a temporary directory with Python 3. Running the same
command locally on an Apple silicon Mac tests only the native Mac target.

Each Linux or Apple silicon run checks 30 programs and 135 rejections.
Windows runs 26 programs, and each Wasm mode runs 27. All three check
122 rejections each. With QEMU, Node and Wine available the default Linux
run totals 170 executions and 771 rejections, including the Linux-hosted
ARM64 harness. Adding `--mac` verifies another 30 programs and 135
rejections on macOS.
