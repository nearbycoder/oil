# Freestanding Oil 0.4.2-dev

Check [the seed hashes](SHA256SUMS) before running a compiler. The
[experimental 0.4.1 release notes](../docs/releases/v0.4.1.md) include
the Windows compiler and all project drivers. The [release checks](../docs/oil-0.4.md)
and [platform matrix](../docs/platform-bootstrap.md) describe the evidence
for each target. This guide uses the Linux driver. Check the
[driver profile](agent/profile/) before reusing its flags elsewhere.

The [route example](#arrays-in-records-and-results) passes a nine-word
generic record through both arms of a result. For code that borrows
workspace bytes, Linux and Apple silicon also offer
[`--checked`](#checking-results-and-borrows). All three safety flags
remain opt-in.

On **Apple silicon**, use [the macOS seed and rebuild instructions](targets/macos/).
The Mac compiler shares this frontend and emits signed ARM64 Mach-O files.
It can also [reproduce both Linux seeds](targets/macos/#rebuild-the-linux-compilers-on-a-mac)
without running Linux binaries. For a [native AppKit window](../docs/mac-apps.md),
use the checkout's [omac](tools/omac/) to emit a relocatable object and
link it with the macOS SDK. The portable model keeps its own lock and tests.

## Linux bootstrap

[oil.oil](oil.oil) compiles itself and other programs directly
to ELF64. The checked-in Linux seeds contain only machine code and literals.
They have no interpreter, linker, C runtime or dynamic library dependency.
Pick the seed for the CPU running the compiler. Builds default to that
CPU, including when piping source to stdin. Use `--target linux-x64` or
`--target linux-arm64` to cross-compile. For example, on Linux x64 run

```sh
set -eu
cd bootstrap
sha256sum -c SHA256SUMS
work=$(mktemp -d)
./seeds/oil-linux-x64 build oil.oil -o "$work/oil"
"$work/oil" build oil.oil -o "$work/second"
cmp "$work/oil" "$work/second"
"$work/second" check --json --all --checked smoke.oil
"$work/second" build --checked smoke.oil -o "$work/demo"
"$work/demo" test
```

The demo prints `42` and `Oil` on separate lines. In the examples below,
replace `./oil` with the path to the verified compiler. Pass one or more
source files, for example `./oil build ui.oil counter.oil -o counter`.
The compiler inserts a newline between inputs. Ordinary functions
share a namespace. Declare a [`private fn`](tests/private-functions/)
to keep a helper local to its file. Functions may call later declarations.
The checker rejects direct and indirect recursion. A leading
[`use math;`](tests/imports/) resolves a sibling file named `math.oil` once
in file mode. Imports require trusted directories, paths up to 4,095 bytes
and at most 2,048 source files. Standard input takes a single bundled program.
Locations include byte offsets in the combined input. The output file
must be new. Command-line builds use exclusive creation,
mode 0755 subject to umask. With no arguments the compiler reads stdin and
writes a binary to stdout. Invalid programs exit 2 before output creation.
An I/O error while writing can leave a partial file.

For a Linux source map, run
`./oil build --map demo.map smoke.oil -o mapped-demo`. Use
[oaddr](tools/oaddr/) to resolve addresses to functions and statements.
Both paths must be new and distinct. The ELF bytes stay the same. Each
distinct statement start uses one spare token slot. The compiler writes
the executable first, so a map error can leave it in place.

### Diagnostics for agents

`./oil check --json library.oil app.oil` writes one `oil.check.v1` object
to stdout. The flag can also follow the last path. Success returns zero,
the number of user functions in `count`, and an empty `diagnostics`
array. The self-hosted compiler checks the full input each time, so
`reused` is zero. An input or checking error exits 2 with the first
diagnostic. Plain `check` retains the terse stderr format.

A successful check reports the following integer counts for the active target.
Use them to budget a multi-file build before creating an executable.

| Field | What it counts |
| --- | --- |
| `sourceBytes` | Combined input bytes, including one separator between files |
| `tokens` | User tokens, excluding whitespace, comments, builtins and EOF |
| `tokenSlots` | Total slots occupied, including builtin names and EOF |
| `imageBytes` | Exact size of the executable a normal build would emit for the host target |

The diagnostic includes the original `file`, zero-based file-local
`byte`, zero-based `combinedByte`, and one-based `line` and `column`.
Columns count UTF-8 bytes. A newline inserted between input files counts
only in the combined offset. A diagnostic has a `message` and a `code`
of `io`, `name`, `effect`, `range`, `discarded-result` or `check`. Input
errors include a Linux `errno`. Non-UTF-8 bytes in a filename become replacement characters
in JSON. See the [contract tests](tests/diagnostics.py).

Use `./oil check --json --detail library.oil app.oil` for
[call diagnostics](tests/call-diagnostics/). An ordinary call can report
`call.missing`, `call.excess` or `call.type`, the argument index and an
exclusive `endByte`. Use `combinedEndByte` instead when the expression
crosses files. Declaration locations and parameter names are available
for source functions. The checker still stops at the first failure.

For [independent diagnostics](tests/multi/), use
`./oil check --json --all app.oil` without `--detail`. The checker can
report up to 32 errors, one per function. It skips callers that reach
a failed dependency. Some errors stop the check and many imports can
lower the limit. For repeated single-file checks see [ocheck](tools/ocheck/).
Look up builtin signatures and effects with [profile](agent/profile/).

[Query a locked project](tools/oagent/) to get callers, signatures,
effects, affected tests and the root declaration. The resulting snapshot
can authorize a rename or a migration to labeled record constructors.
For other edits, [compare test membership](tools/oproject/) with
`oproject test PROJECT --baseline before.json`. The standalone Linux
[odriver](tools/odriver/) checks, builds, tests, formats and documents
locked, vendored projects offline. It uses `--must-use --strict-borrows`.

### Checking results and borrows

Use the same safety flags for `check` and `build` on Linux and Apple
silicon. The Windows and Wasm drivers lack these flags.

| Flag | What the compiler checks |
| --- | --- |
| [`--must-use`](tests/must-use/) | Requires a read of a result on each modeled exit path. Match it, propagate it with `try` or return it. A local named `_discard_reason` records an intentional discard. |
| [`--strict-borrows`](tests/borrow-conflicts/) | Rejects conflicting tracked origins at calls and overlapping writes it can establish. Unresolved writes can still pass. |
| [`--checked`](tests/helper-lifetimes/) | Enables both flags above. Also refuses tracked writes when the compiler cannot establish that they are disjoint from the loan. A disjoint execution can be rejected. |

For example, `borrow view = packed_slice(14, 4);` covers bytes 14–17.
If `n` is in 0–7, `packed_copy(12, 32, n)` can reach byte 14. The
[dynamic write checks](tests/dynamic-writes/) allow it with
`--strict-borrows` and refuse it with `--checked`. A guard `if n <= 2`
proves disjointness for that copy. Moving the write after the loan
ends also removes the conflict.

The checker follows [sequences of stores and copies](tests/helper-lifetimes/),
[forwarded addresses and subslices](tests/alias-flow/) and
[repeated stdout captures](tests/output-loans/). Each byte committed
by `capture_end()` replaces one eight-byte cell. For deferred work,
ordinary helper checks cover the first unconditional handler at `run`.
The [region checks](tests/region-loans/) also follow keys through helpers
to resets and writes in the recognized [regions library](lib/regions/).
Changing the library implementation can disable this special handling.

These checks have finite storage. For example, the shared pool for long
helper summaries fits at most 199 entries, fewer with nested slice bounds.
Checked mode can refuse a call with an incomplete summary. Later plan
steps, indirect callbacks and arbitrary native operations can still
escape analysis. A loan reads the current bytes. Use a
[snapshot](lib/snapshot/) to keep a copy and [scoped regions](lib/scoped-regions/)
for runtime generation and range checks. Review unresolved writes with
[oloan](tools/oloan/) and see the [ownership cases](tests/ownership-model/)
for the scope of the tests.

## Deterministic simulation and model-based testing

`oil model` compiles a [model declaration](models/README.md) into a standalone
test executable. It generates actor schedules, advances a virtual clock, and
checks each transition against an invariant and a reference implementation.
Failures include a shortened replay token and a JSON trace.

From the bootstrap directory on Linux x64, try a counter with a lost update.

```sh
./seeds/oil-linux-x64 model models/bug.oil models/counter.oil -o ./counter-test
./counter-test --seed 42
```

That example deliberately exits 1. The [walkthrough](models/README.md)
replays the four actions against the repair and shows how to test a lease
deadline with a simulated clock.

## Verification and provenance

[verify.sh](verify.sh) checks checksums, ELF segments, three generations,
both target images, invalid programs and a source mutation. From this
directory, `python3 tests/limits.py` also generates and executes full-size
bundles and checks rejection just beyond each limit. To execute
the ARM64 tests on x64 set `QEMU_AARCH64` to the absolute path of the
user-mode emulator. These verification utilities are optional.

The initial binary is a trust decision. A checksum identifies an artifact.
Reproducing it with an independent implementation adds a stronger check.
The [reference bridge](reference/) is for this separate path only.
With the older Rust/Clang Oil toolchain already built, run from the repo root.

```sh
bootstrap/reference/rebuild.sh
out/reference build bootstrap/oil.oil -o out/compare
cmp out/compare bootstrap/seeds/oil-linux-x64
```

The bridge supplies I/O and workspace primitives to the reference compiler. All lexing,
checking, layout, instruction selection, branching and executable generation
live in Oil. Each generated compiler emits its own syscall routines.
The self-build requires only a seed, Oil source and a Linux kernel.

## Implementation boundaries

* Supports forward calls, immutable bindings, signed and unsigned integers, booleans,
  NUL-free byte strings, checked binary slices, if/else, while and range loops, folds, capabilities and a
  parameterless unit main. Calls are checked for arity, types and effects.
  [`break` and `continue`](tests/loop-control/) target the nearest
  `while` or `for` loop. The development Linux and Apple silicon compilers
  support [collection loops](tests/native-iteration/). Write `for item in xs`
  or `for index, item in xs` for fixed arrays, arrays of options, byte
  strings and slices. A slice stays borrowed for the body. A transfer
  cannot cross a fold or pending operands.
  [Integer bounds](bounds.oil) propagate through immutable locals, both
  arms of `if` and `match`, and the exclusive limit of a range. A fold's
  changing accumulator has no implied bound from its initial value. Use
  explicit wrap or saturating operations where range proofs are unavailable.
* [Typed results](tests/typed/) such as `result<Point, ParseError>` let a
  parser return a record or a named error. A `try` binding propagates the
  exact error type within its block. Either arm can hold a
  [record with array fields](#arrays-in-records-and-results) of up to
  15 words. Other payloads fit seven words. Wrap narrow or signed
  integers in a record to preserve their bounds. Bare `result` means
  `result<u64, u64>`.
* [Options](tests/option/) carry a `u64`, `bool` or `bytes` value. Use
  `some(value)` or bare `none` and match both cases once. Give `none`
  an expected type, as in `let index: option<u64> = none;`. A
  [record field](tests/record-options/) supplies that type in a constructor
  or an update. In [generic records](tests/generic-options/) a field
  can use `option<T>` when `T` resolves to one of these three types.
  See the [four-station cache](examples/reading-cache/) for a container
  that distinguishes a missing reading from zero, false and empty bytes.
  The [telemetry window](examples/telemetry-window/) uses the same
  three-second window for load and throttling. Either measurement can
  be missing independently of the other.
* Use [optional successes](tests/result-options/) for an operation that can
  fail or find nothing. In `result<option<bytes>, u64>`, `ok(some(""))`
  holds an empty string, `ok(none)` holds no string and `err(i)` reports
  a failure. The option may also hold `u64` or `bool`. The error must
  be plain `u64`. See the [gauge log](examples/gauge-log/) for a parser
  that uses `try` to propagate the first bad byte.
* [Generic functions](tests/generics/) and [generic records](tests/generic-records/)
  take up to four type parameters. Calls infer these from inputs, including
  record fields and the payloads of [`result<T, E>`](tests/parametric/).
  Each concrete type argument is `u64`, `bool`, `bytes` or an ordinary
  `slice`, subject to the option and result restrictions below.
  Annotate a local result if a constructor leaves one side unknown.
  For constrained functions, [oprotocol](tools/oprotocol/) can lower
  explicitly typed calls to direct Oil calls with `--specialize`.
  Check the generated Oil separately.
* [Fixed arrays](tests/native-arrays/) hold one through eight `u64` words.
  For a zero-based constant `K` in bounds, `a[K]` reads a word and
  [`array_with(a, K, x)`](tests/array-with/) replaces it on a copy.
  [`array_get(a, i)`](tests/array-get/) accepts any `u64` index and returns
  `ok(value)` or `err(i)` with all 64 bits intact.
  [`array_set(a, i, x)`](tests/array-set/) returns `ok(copy)` or `err(i)`
  for one to seven elements. Its type is `result<[u64; N], u64>`.
  Arguments run once each, left to right, including the replacement on
  a miss. See the [seat map](examples/seat-map/) for a batch that rolls
  back on error.
* [Arrays of options](tests/option-arrays/) hold one through four values of
  `option<u64>`, `option<bool>` or `option<bytes>`. A checked read distinguishes
  `ok(none)` from `ok(some(0))` and `err(i)`. A checked update returns a
  tagged array and fits up to three slots. For four slots with a known
  index use `array_with`. The [charge board](examples/charge-board/) shows
  how to clear a reading. Both kinds of fixed array can be record fields.
  Use [oarray](tools/oarray/) for the reverse case, arrays of records.
* [Read-only borrows](tests/borrows/) use `borrow data = buffer;` or
  `fn size(borrow data: slice) -> u64 { slice_len(data) }`. The checker
  follows aliases and subslices and rejects writes or escapes through
  the loan. For writes through other descriptors or addresses, see
  [checking results and borrows](#checking-results-and-borrows).
* Declare up to 2,048 [unsigned constants](tests/const/) after imports
  and before functions. They use `u64` with optional bounds. Initializers
  and range endpoints accept checked arithmetic on literals and earlier constants.
* [Narrow widths](tests/narrow/) `u8`, `u16` and `u32` occupy one word
  and require a compile-time proof that the value fits. Arithmetic uses
  `u64`. [Inclusive ranges](tests/ranges/) such as `u8[1..=100]` further
  restrict parameters, returns, fields and locals. Up to 8,192 restricted
  parameters and returns share one table. Fields and locals use no entries.
* [Signed widths](tests/signed-narrow/) `i8`, `i16` and `i32` use one
  word and the same checks as an explicit `i64` interval. For example,
  `fn delta(x:i8,y:i8)->i16{x-y}` proves the difference fits in `i16`.
  Division truncates toward zero. Both division and remainder require
  the checker to exclude zero divisors and the minimum `i64` paired
  with `-1`. Signed and unsigned bindings never convert implicitly.
* [Binary32](lib/float32/) uses IEEE 754 bit patterns in `u32` words.
  Include `float32.oil`, then [native.oil](lib/float32/native.oil) for
  `f32_native_add`, `f32_native_sub`, `f32_native_mul` and `f32_native_div`.
  The Linux compiler recognizes the checked implementations and can
  emit scalar x64 or ARM64 arithmetic. A NaN result goes through the
  software operation to preserve the library's NaN rules. Native
  arithmetic assumes the default rounding mode (nearest, ties to even),
  gradual underflow and masked exceptions. Windows and Wasm execute
  the integer implementation. Include [exact.oil](lib/float32/exact.oil)
  for lossless integer conversions. For example,
  `f32_exact_from_u64(16777217)` returns `err(F32_INEXACT)` (3).
  There is no `f32` type or floating-point literal syntax.
  See the [portable numeric tests](tests/numeric-core/).
* [While loops](while.oil) re-evaluate a boolean before each iteration.
  `while cell(0) == 0 { handle_event() };` continues until the handler
  changes the flag. The condition and body both require their declared
  effects. The body must return unit and can run zero times. Like a range
  loop, use a semicolon if another statement follows. Each iteration jumps
  back without growing the stack. Termination is up to the program.
* [Guarded division](divisors.oil) works with a direct unsigned comparison
  such as `if step != 0 { value / step } else { 0 }`. The same proof
  applies to `%`, to `step > 0`, and to the else arm of `step == 0` or
  `step <= 0`. Reversed operands work too. The proof belongs to the
  binding inside that branch. Compound conditions are conservative.
* The checker bounds unsigned quotients from both operands. For example,
  `n / 2 + 1` fits a `u64` for every unsigned input. A remainder never
  exceeds its dividend. Bitwise OR and XOR keep the highest possible bit of either
  input. Multiplication is allowed when the largest product fits a `u64`,
  even when an operand is wider than 32 bits.
* Each build accepts up to **4 MiB** (4,194,304 bytes) of combined source,
  including a newline between files. The compiler can hold **1,048,576 tokens**
  including builtins and EOF, 16,384 functions including builtins, and a
  **16 MiB** executable including ELF headers, runtime and literals. Generated
  model code shares the token, function and image budgets. Each limit is
  checked independently before creating the destination.
* Functions accept up to 16 parameter words and 64 live slots. See
  [record and result layouts](#arrays-in-records-and-results) for the
  cost of each field. An enum reserves its widest payload plus a tag.
  A top-level option or result parameter counts its widest payload
  against the argument budget. Its separate tag adds one live slot.
  For example, 32 simultaneous numeric results fill a function's
  local storage. A 33rd result
  reports `too many local slots (limit 64)` at its name. Reusing a live
  name reports `shadowed binding` with JSON code `name`.
  The parser has 512 frames. The zeroed workspace remains 4,194,304 words. The compiler
  packs eight source or image bytes per word. A token uses a single word
  for its byte position, 23-bit length and kind. Invalid workspace accesses terminate.
  Capability checks are not an OS sandbox. Keep native effects in trusted code.
* The compiler uses a separate read/execute segment and a read/write workspace.
  At startup it asks Linux for ordinary pages in the workspace and snapshot
  area with `MADV_NOHUGEPAGE`. This keeps sparse writes cheap on systems
  that allocate huge pages by default. The hint is optional and leaves the
  address range, zero initialization and bounds unchanged.
  Both backends share the parser, checker and code layout. They use distinct
  calling conventions, branch encodings and Linux syscall numbers. See the
  [platform checks](../docs/platform-bootstrap.md) for Windows x64, both
  macOS architectures and Wasm, including which rebuilds ran under emulation.
* This is the self-hosting subset of Oil. The original toolchain still
  supplies native extensions, a web playground, evaluator, agent server
  and an additional Wasm target. The general CLI
  programs under [tools](../tools) still depend on C and third-party libraries.

## Records and tagged values

Declare records and enums before functions in each module. A record has
one to eight fields. Integers, booleans and plain type parameters take
one word each. An option takes two words even when absent. An array
counts as one field and takes the sum of its elements' widths. A
[variant](tests/variants/) carries one `u64`, `bool`, `bytes`, ordinary
`slice` or earlier nongeneric record of up to seven **words**.

```oil
const WIDTH: u64 = 40 * 20;
record Point(x: u16[0..=WIDTH], visible: bool);
enum Event { Move(Point), Toggle(bool) }

fn position(point: Point, event: Event) -> u16 {
    match event {
        Event.Move(next) if next.visible { next.x }
        Event.Move(next) { point.x }
        Event.Toggle(on) { if on { point.x } else { 0 } }
    }
}

fn main() -> unit needs { stdout } {
    let start = Point(visible: true, x: 0);
    print(position(start, Event.Move(Point(x: 36, ..start))))
}
```

This prints `36`. [Labeled constructors](tests/labeled/) take every field
once in any order. [Updates](tests/updates/) evaluate the overrides in
written order and then the final base once. Here `visible` comes from
`start`, which stays unchanged. Label positional calls such as
`Point(36, true)` before reordering fields. Mixing forms fails.

[Match guards](tests/match-guards/) run in order for the selected variant
until one succeeds. Cover every remaining case with an unguarded arm
for that variant or a final [wildcard](tests/wildcards/) `_ { ... }`.
The payload is visible in both the guard and the body. The wildcard
takes neither a payload nor a guard. Only enum arms accept guards.

### Arrays in records and results

Linux, Apple silicon, Windows x64 and both Wasm modes share these
[layout limits](tests/route-cross/) for internal calls. Fields follow
declaration order and elements follow index order. The table gives
maximum sizes in words. These limits describe Oil values inside a
program. Use an explicit encoding for files and host interfaces.

| Value | On its own | As a result success | As a result error |
| --- | ---: | ---: | ---: |
| Record with at least one array field | 16 | 15 | 15 |
| Record without array fields | 8 | 7 | 7 |
| `[u64; N]` | 8 | 7 | Unsupported |
| `[option<T>; N]` | 8 (4 elements) | 6 (3 elements) | Unsupported |

A direct array or option success requires a plain `u64` error. A record
can instead contain those fields on either side. Every type argument of
a generic record inside a result must be a concrete `u64`, `bool` or
`bytes`. At a call the checker compares the declaration and ordered
type arguments of each arm with the expected pair, even for the
inactive arm. With `try`, the enclosing result can have a different
success type but must have the same error type.

```oil
record Route<T>(id: u64, stops: [option<T>; 4]);

fn route(open: bool) -> result<Route<u64>, Route<bytes>> {
    if open {
        ok(Route(7, [none, some(42), none, some(0)]))
    } else {
        err(Route(7, [none, some("closed"), none, none]))
    }
}

fn show(open: bool) -> unit needs { stdout } {
    match route(open) {
        ok(r) { match r.stops[1] { some(n) { print(n) } none { print("missing") } } }
        err(e) { match e.stops[1] { some(s) { print(s) } none { print("unknown") } } }
    }
}

fn main() -> unit needs { stdout } {
    show(true);
    show(false)
}
```

This prints `42` and `closed`. The ID and four options use nine words in
each arm. Passing that result on Linux costs nine argument words and
ten live slots, including the result tag. The
[Wasm capacity guide](targets/wasm/capacity.md) explains how Wasm
counts slots and temporaries.

In a generic record field a later `some` can supply the type of a leading
`none`. If every element is absent, use an expected record type, another
field sharing `T` or an update base. A standalone array literal starting
with `none` still needs context. A field can use `[option<T>; N]` but
cannot use `[T; N]`, nested arrays or nested records. See the
[profile examples](agent/profile/#records-with-array-fields-and-typed-results).

[Records](examples/records/) and [enums](../examples/variants.oil)
can cross internal calls, return from a branch or accumulate in a fold.
The Linux seeds support 256 nominal types combined, eight variants
per enum and a shared limit of 8,192 indexed parameters. These include
signed integers, nominal types, arrays, specialized results, options,
callbacks and type variables.
Names of types and variants start with an uppercase letter. Exported
signatures cannot expose nominal types. A variant cannot directly contain
another enum or a result. Whole-value equality remains unsupported.

## Deferred effects

[The executable example](effects.oil) separates a description of work from
the point that supplies its services. The shape draws on the success, error
and requirement channels in [Effect](https://effect.website/docs/v3/getting-started/the-effect-type).
No JavaScript runtime or Effect library is involved.

* `defer(handler, input)` captures a u64 input. A handler accepts that input
  and [one or two services](tests/services/) (bool, bytes or u64), returns a result and declares its
  capabilities. Evaluating the input itself is eager.
* `and_then(plan, next)` passes the exact success value to another handler.
  `recover(plan, fallback)` passes the exact error to a recovery handler.
  Other outcomes pass through. Every handler keeps the same
  `result<S, E>` and service types. On Linux and Apple silicon, `S` can
  be `u64` or a concrete record such as `Route<u64>`. Each continuation and its
  services share the 16-word argument limit. A 15-word record leaves
  room for one service. Plans are immutable, local, statically resolved
  sequences of up to 32 steps.
* `run(plan, service)` or `run(plan, first, second)` evaluates the services
  once each, left to right. The caller needs the union of all handler
  capabilities, including those on skipped paths. Execution is synchronous.
  Match both `ok(value)` and `err(code)` with equal branch types. Both
  arms preserve every payload word. The compiler places the tag in its
  own register or slot, including across calls, recovery and early exits.
* A [fold](result-fold.oil) can accumulate a result, option, record, enum,
  fixed array, integer, `bool`, ordinary `slice` or generic value. For example,
  `fold i in range(2) with state = ok(0) { state }`
  returns `ok(0)`. A zero-length fold returns its initializer. The body
  must produce the same type on every iteration. To preserve the first
  error, handle the success path and return `err(code)` in the error arm.
* [`let value = try operation();`](tests/try/) propagates the exact error
  type out of the innermost result-valued block. The [configuration example](examples/checked-config/)
  combines early returns with two services and checked port numbers.

The [Linux route plan](tests/route-effects/) selects a stop, handles a
named error and checks cancellation before publishing. Cancellation is
cooperative. Blocking I/O stops the whole group. Use
[task groups](lib/tasks/), [bounded channels](lib/channel/) and
[races](lib/effect/) for scheduling. [Nested task scopes](lib/scope/)
release children first on explicit exits. Pass the entire body result
to `scope_finish` so a failed `try` cannot bypass cleanup.

The [15-word continuation](tests/route-effects/widths.oil) also builds
for Apple silicon. The Linux cancellation example depends on
`monotonic_ms()` in [scope.oil](lib/effect/scope.oil), which the
[Darwin runtime](targets/macos/) lacks.
Both [Wasm modes](targets/wasm/#deferred-effects) require a numeric
success for deferred plans. The [Windows compiler](targets/windows/)
and Rust playground lack deferred services.

## Byte I/O

`read_byte()` returns values 0 through 255 or 256 at EOF. `emit_byte(n)`
writes the low byte of a number. `cell(i)` reads slot i and `put_cell(i,n)`
writes a value and returns it. `write_cells(start,count)` packs the low
bytes from at most 4096 consecutive slots into one output buffer and
handles short writes. It requires both native and stdout. These primitives
are synchronous. Invalid ranges or I/O failures exit with status 2.
The compiler writes executable files with [`packed_write`](#packed-workspace-bytes).

### Signed workspace cells

From 0.4.1, use `cell_i64(i) -> i64` and `put_cell_i64(i, value) -> i64`
for positions, velocities and other signed quantities. Both require
`needs { native }`. The index remains a `u64` from 0 through 4,194,303.
The store takes an `i64` and returns the value it wrote. It accepts a
signed expression such as `1 - 3`, or a narrower signed binding.

```oil
fn flip_y() -> bool needs { native } {
    let y = cell_i64(1);
    if y == -9223372036854775808 {
        false
    } else {
        let flipped = put_cell_i64(1, -y);
        true
    }
}
```

The signed and unsigned calls share the same eight little-endian bytes per
slot. Storing `-1` makes `cell(i)` read `18446744073709551615`. There is
no tag or conversion. The checker preserves the store expression's range
and gives each new read the full `i64` range. Keep a local and guard it
before arithmetic, as in the [quarter turn](tests/signed-native/coordinates.oil).
Under strict borrow checks a write covers all eight bytes of the slot.
See [Wasm workspace checks](targets/wasm/#checked-workspace) for browser
index proofs and host access.

### Capturing stdout

`capture_begin(start, capacity) -> result` and `capture_end() -> result`
require `needs { native, stdout }`. Begin validates a destination span of
up to 4,194,304 cells and returns `ok(0)`. While active, `write`, `print`,
`emit_byte`, `write_cells` and `packed_write` append to a bounded private
mapping. Newlines and zero bytes are preserved. Stderr remains separate.

End resumes normal output and copies the complete capture into one byte
per destination cell. It returns `ok(length)`, or `err(27)` after overflow
with the destination unchanged. Output beyond capacity is discarded.
An invalid range gives `err(22)`, nested begin gives `err(16)`, and end
without a capture gives `err(9)`. The runtime never redirects descriptor 1.
An explicit file redirect still changes the destination for later normal
output. Finish before reusing the destination cells.
See [the scene writer and tests](tests/capture/main.oil).

### Packed workspace bytes

The same 4,194,304 cells have a little-endian view of 33,554,432 bytes.
Byte offset 8 is the low byte of cell 1. The two views alias immediately,
so keep bookkeeping cells outside the range being read. All arguments
below are unsigned 64-bit integers. All operations require `native`.
Only the first two require additional effects and return a `result`.

| Operation | Behavior |
| --- | --- |
| `packed_read(start, count)` | Also needs `stdin`. Read once, retrying interruptions. Returns `ok(n)` for 1–count bytes or `ok(0)` at EOF. Requires a positive count. |
| `packed_write(start, count)` | Also needs `stdout`. Retry short writes. Return `ok(count)` on completion. A failed write may have emitted a prefix. |
| `packed_get(i)`, `packed_set(i, value)` | Load a byte or store and return a byte in 0–255. |
| `packed_word(i)` | Read exactly eight bytes at any alignment, starting at i. |
| `packed_put_word(i, value)` | Store and return a full little-endian word at any byte offset from 0 through 33,554,424. The entire eight-byte span is checked before writing. |
| `packed_copy(dest, start, count)` | Copy count bytes, including overlapping spans. Return count. |
| `packed_remove(start, count, table)` | Keep input bytes whose entry in the 256-byte table is zero. Compact them in order starting at `start` and return their count. The unused suffix is unspecified. The table uses a packed byte offset and must be disjoint from the input. |
| `packed_count(start, count, byte)` | Count matching bytes across any valid span. |
| `packed_find(start, count, byte)` | Return the first absolute matching offset or start + count. |
| `packed_find2(start, count, pair)` | Match either byte of the 16-bit pair. |
| `packed_find_special(start, count, pair)` | As above, also stop at bytes below 32 or at least 128. |
| `packed_find_pair(start, count, pair)` | Find the first adjacent pair among count candidate positions, low byte first, or return start + count. Nonempty searches require count + 1 available bytes. |
| `packed_pair_mask(start, count, pair)` | Match the low byte immediately followed by the high byte. Up to 64 candidate starts. A nonempty search needs count + 1 available bytes. |
| `packed_mask(start, count, byte)` | Return a bit per matching byte. Bit 0 corresponds to start. Count must be at most 64. |

All spans must fit entirely. Empty spans may start one past the last
byte. Invalid I/O ranges return `err(22)` before touching the stream.
Other I/O errors return `err(errno)`. Invalid memory operations exit 2.
The pure functions `count_ones(n)`, `leading_zeros(n)` and
`trailing_zeros(n)` return 0, 64 and 64 respectively for zero.
See [byte and stream checks](tests/packed/bytes.oil).

Linux x64 checks CPU features and OS support for saving vector state at
startup. On supported systems `packed_find`, `packed_find2`,
`packed_find_pair` and `packed_mask` use AVX2 for full 64-byte blocks.
`packed_count` counts 128 bytes per AVX2 step. Other x64 systems
use SSE2. Both paths check the complete range before reading. Set
`QEMU_X86_64` to the emulator path when running
`python3 bootstrap/tests/packed/verify.py` to compare the same executable
with AVX2 enabled and disabled.

### Recoverable input and process status

The following Linux input functions return `ok(value)` or `err(errno)`.
All positions and lengths are `u64` cell counts. Each input byte replaces
one cell with a value in 0–255, including embedded zeroes. Invalid ranges
return `err(22)` before accessing the file or consuming input.

| Call | Effects | Successful result |
| --- | --- | --- |
| `file_read(path: bytes, start: u64, capacity: u64)` | `native, fs` | Complete file length, including zero for an empty file |
| `read_cells(start: u64, count: u64)` | `native, stdin` | Number of bytes read, possibly short, or zero at EOF |
| `redirect_input(path: bytes)` | `native, fs` | Zero after replacing stdin |

`file_read` leaves stdin and stdout alone. It accepts up to
`4194304 - start` cells, with `start <= 4194304`. An exact fit succeeds.
One byte more returns `err(27)` (EFBIG). Zero capacity is valid for an
empty file. On error discard the destination range, which may contain
partial input. The function closes its descriptor on every read path.
Use a regular file for assets. Special files such as pipes may block.

`read_cells` requires 1–4096 cells within the workspace. It retries
interrupted reads and leaves the unused cells untouched. It shares the
current stdin position with `read_byte()`. A failed `redirect_input`
preserves the previous stream, including its position. A missing path
returns `err(2)` (ENOENT).

`stdin_seek(offset: u64, origin: u64) -> result needs { native, stdin, fs }`
returns the new absolute position on readable, seekable stdin. Origin 0
starts at the beginning, 1 at the current position and 2 at EOF. Use
`stdin_seek(0, 1)` to query the current position. Offsets above
2^63 − 1 and invalid origins give `err(22)`. Pipes return `err(29)`.
Descriptors for the same open file share the new position, including
copies made with `stdin_save`.

`fault_status(message: bytes, offset: u64, code: u64) -> u64 needs { native }`
prints the message, a space, the unsigned offset and a newline to stderr,
then exits with the low eight bits of code. Like `fault`, it never returns.
A diagnostic write failure exits with status 2.

`yield_cpu() -> unit needs { native }` offers the current CPU to other
runnable work with Linux `sched_yield`. It may return immediately. It makes
no guarantee that another task ran or that an input is ready. Use blocking
I/O or a readiness wait when progress depends on another task.

`process_exit(status: u64) -> unit needs { native }` terminates immediately
with the low eight bits of the status. Normal return from main exits with
zero. See the [runnable input checks](tests/input/file.oil) and run
`python3 tests/input/verify.py` to exercise the file and stream boundaries.

### Exclusive file output

`file_write_new(path: bytes, start: u64, count: u64) -> result needs { native, fs }`
writes the low byte of each specified cell to a newly created file. All
4,194,304 cells are available. A zero-length write creates an empty file.
The runtime checks the complete range before opening the path. Invalid
spans give `err(22)`. Existing files and final symlinks, including dangling
ones, give `err(17)` without replacement. Use a trusted parent directory.
The mode is 0600 subject to the process umask. Short writes and interrupted
calls are retried. A successful write and close returns `ok(count)`. A
write or close failure may leave a partial new file. The function never
redirects stdin or stdout. This lets a program use `capture_end()` to
generate a binary snapshot and save it while replying on a live stream.

### Saving stdin across redirects

`stdin_save()` and `stdin_restore()` both require
`needs { native, fs, stdin }`. A successful call returns `ok(0)`. The
single saved descriptor shares the original input position. Save, use
`redirect_input(path)`, process the file, then restore to continue the
original pipe. A second save fails with `err(16)`. Restoring an empty
slot returns `err(9)`. Failed opens preserve both streams. A successful
restore consumes and closes the saved descriptor.

### Environment

`env(name: bytes) -> bytes` and `has_env(name: bytes) -> bool` require
`needs { env }`. Only a nonempty, case-sensitive name without an equals
sign can match. Missing and invalid keys return the empty byte string
and false. An explicitly empty value returns the empty byte string and
true. The lookup reads the initial process environment without allocating
workspace cells. An `args` grant alone cannot read the environment.
See [the executable example](tests/input/environment.oil).

### Directories and metadata

The following variants all require `native, fs` and return a `result`.
`packed_dir_read(path, start, capacity)` uses the same directory records
as `dir_read` in the packed byte view. Its start, capacity and successful
length count bytes. A too-small buffer yields `err(27)` and may hold
a partial record. Check the result before reading any entries.

`file_info_at(path_start, output, follow)` and
`dir_read_at(path_start, output, capacity)` use the same output format
and units as `file_info` and `dir_read`. Supply the path as one byte per
cell, terminated by a zero cell. The runtime copies at most 4095 bytes
before writing outputs, so the path can overlap the output. It consumes
no string arena space. A missing terminator at the end of the workspace
or a cell above 255 returns `err(22)`. An overlong path returns `err(36)`.
`packed_dir_read_at(path_start, start, capacity)` combines this cell path
with the packed byte output and byte counts of `packed_dir_read`.

`packed_file_info_at(path_byte, output_cell, follow)` reads a NUL-terminated
path directly from packed bytes and writes the same 16 cells as `file_info`.
It returns `err(36)` when the first 4096 bytes have no NUL and `err(22)`
if the workspace ends sooner. The path may overlap the output cells.

To query many children, call `packed_dir_select(path_byte)` with a
NUL-terminated packed path. It opens one directory for metadata queries,
returning `ok(0)` or a Linux error. A second selection returns `err(16)`.
`packed_file_info_in(name_byte, output_cell, follow)` returns the same
16 fields relative to the pinned directory. On success it returns
`ok(name_length)` in bytes, excluding the NUL. It takes one NUL-terminated
name and rejects empty names, slashes, `.` and `..` with `err(22)`.
Following a symbolic link can still reach outside that directory.
Neither call changes the working directory. Always finish a successful
selection with `dir_release() -> result needs { fs }`. A lookup or
release with no active directory returns `err(9)`. Release invalidates
the selection, even on close failure. No raw descriptor is exposed.

`packed_usage_in(name_byte, output_cell, follow) -> result needs { native, fs }`
uses the same component checks and returns the same byte length. It uses
Linux `newfstatat` to fill just the first six cells of the metadata layout
on success. These hold mode, size, allocated 512-byte blocks, device,
inode and link count. Errors leave the destination untouched.

`packed_dir_scan(path_byte, start, capacity) -> result needs { native, fs }`
lists and selects the same directory in one open. The path is a packed,
NUL-terminated string. Output uses the same records and byte limits as
`packed_dir_read`. The path may overlap the output. After `ok(n)`, including
`ok(0)`, use `packed_file_info_in` to inspect entries and call `dir_release()`
once. A failed scan retains no new handle. An existing selection gives
`err(16)` and stays usable. Ignore any partial records on error.

`cwd(start, capacity)` and `read_link(path, start, capacity)` return a
`result` and require `needs { native, fs }`. They copy the working directory
or the literal target of a symbolic link to one byte per cell. The
`ok(length)` excludes any terminating NUL. A relative or dangling target
is returned unchanged. A span outside the cell workspace gives `err(22)`.
Insufficient capacity or a path over 4095 bytes gives `err(34)`.
Failures leave the destination untouched.

`dir_read(path: bytes, start: u64, capacity: u64) -> result needs { native, fs }`
reads a directory into workspace cells in kernel order. Each record contains
one [Linux directory type](https://man7.org/linux/man-pages/man2/getdents.2.html),
its filename bytes and a terminating zero. The directory types include
0 for unknown, 4 for a directory, 8 for a regular file and 10 for a
symbolic link. The reader skips `.` and `..` and preserves other dotfiles.
Use `file_info` for unknown types. Success returns the total cells consumed.
As with `file_read`, discard partial output on error. Out-of-range spans
return errno 22, and exceeding a valid capacity returns errno 27.

`file_info(path: bytes, start: u64, follow: bool) -> result needs { native, fs }`
uses [statx](https://man7.org/linux/man-pages/man2/statx.2.html) to read a
path, following the final symlink only when requested. It returns `ok(0)`
after filling 16 cells, or `err(errno)` without writing. Check the mask for
field availability. Device identifiers combine the major number in the
upper 32 bits and minor number in the lower 32 bits.

| Offset | Value |
| --- | --- |
| 0–4 | Mode including type, byte size, allocated 512-byte blocks, device, inode |
| 5–7 | Hard link count, owner ID, group ID |
| 8–13 | Modification, access and status change times, each in seconds then nanoseconds. Negative seconds use two's complement. |
| 14–15 | Preferred block size and returned field mask |

`write_error(text: bytes) -> result needs { stderr }` writes a diagnostic
without inserting a newline. It returns the byte count or a Linux errno.
The [directory tests](tests/directory/verify.py) exercise names, links,
large sparse files, multiple batches and the independent stderr effect.

### Creating files

`redirect(path: bytes, mode: u64) -> u64 needs { native, fs }` replaces
stdin with an existing file in mode 0. For stdout, mode 1 creates an
executable (0755) and mode 2 creates a [data file](tests/targets/output.oil)
(0666). The process umask can further restrict these permissions. Both
output modes require a new pathname and reject existing files and symlinks.
Success returns 0. Invalid modes and I/O errors exit with status 2. Writing
still requires the stdout effect.

### Checked slices

The [packet example](slices.oil) passes an opaque `slice` between functions.
It views the packed workspace without copying. Writes to a child change the
same bytes seen by its parent. Creating or narrowing a slice has no effects.
Only reading and writing its bytes require `native`.

| Operation | Result |
| --- | --- |
| `packed_slice(start, length)` | A slice within the 33,554,432-byte workspace. Both coordinates count bytes. |
| `subslice(parent, offset, length)` | A view relative to the parent. The entire span must fit. |
| `slice_valid(view)` | True for valid views, including empty views at the end. |
| `slice_len(view)` | The visible byte count, zero for an invalid view. |
| `slice_get(view, index)` | `ok(byte)` for a readable byte. |
| `slice_put(view, index, byte)` | `ok(byte)` after a successful write. |

The checker rejects a workspace range it can prove impossible. For a
dynamic range, an invalid constructor returns an invalid slice. Its
children remain invalid. Access returns `err(22)` for an invalid slice
or `err(34)` for an out-of-bounds index or a byte greater than 255.
No memory is accessed on failure. The offsets cannot wrap around.
Slices can be bound, passed, returned or folded, and cannot be forged
from integer values. They do not reserve memory or grant exclusive access.
Run `python3 bootstrap/tests/slices.py` from the repository root.

### Packed pixels

`pixel_capacity() -> u64` is pure and returns 16,777,216. A program
that loads or stores pixels gets a separate, initially zeroed 64 MiB
array in its ELF memory mapping. This adds no pixel data to the file.
The compiler seeds, a capacity query alone, and programs without pixel
access keep the original mapping. Workspace and snapshot limits stay
the same. A pixel is an unsigned 32-bit word. Channel order is up to
the application.

* `pixel_store(index: u64, rgb: u64) -> u64 needs { native }` stores and
  returns the same value. Values above 4,294,967,295 exit with status 2.
* `pixel_load(index: u64) -> u64 needs { native }` reads a pixel without
  sign extension. Both calls exit with status 2 when the index is at least
  the capacity. Check externally supplied dimensions before indexing.

The [pixel example](tests/targets/pixels.oil) exercises adjacent writes,
all indices and isolation from the other memory regions. Run
`python3 tests/targets/test_pixels.py` to check both ELF layouts.

### Stable strings from input

`bytes_to_cells(text: bytes, start: u64, capacity: u64) -> result needs { native }`
copies text into the workspace in linear time. It stores one unsigned byte
per cell and omits the terminating zero. It returns `ok(length)` on success,
`err(22)` for an invalid cell range or `err(27)` when the text exceeds
capacity. On either error the destination is unchanged.

`bytes_from_cells(start: u64, length: u64) -> bytes needs { native }`
copies consecutive cells to an immutable, NUL-terminated string. Each cell
must contain a byte in 1–255. The [snapshot example](snapshots.oil) reads
a key from stdin and reuses its cells without changing the old key. The
same conversion works on text received through `local_read`. Keep arbitrary
binary data in cells.

The start must be at most 4,194,304 and length must be at most
`4194304 - start`. An empty range at the end is valid. Every call uses
length + 1 bytes, including the terminator, from a private 8 MiB arena
outside the workspace. Strings live until process exit. Cache stable keys
instead of allocating one per frame. `bytes_remaining() -> u64 needs { native }`
reports the unused capacity, initially 8,388,608. Check `length < bytes_remaining()`
before copying. An invalid range, zero byte, value above 255 or exhausted
arena stops the program with status 2. Validate untrusted input first.

### Private data files

On the Linux development seeds, `dir_lock() -> result needs { fs }`
requests an exclusive, nonblocking advisory lock on the working directory
with `flock`. It returns `ok(0)`, `err(11)` when another owner holds a
conflicting lock, `err(16)` if this process already holds one, or the
underlying Linux error. The lock covers all filenames in the directory.
Every writer must cooperate. Use a private local filesystem with directory
locking support. A lock does not prevent changes by unrelated programs.

Release with `dir_unlock() -> result needs { fs }`. It returns `ok(0)` or
`err(9)` if no lock is held. A close error invalidates the slot too.
Process exit releases the descriptor. Directory selection, `dir_release`
and network listeners use separate slots. The [Oil store](lib/store/)
holds this lock from open through close.

`file_read_at(name, start, capacity)`, `file_write_new_at(name, start, count)`,
`file_replace_at(name, start, count)` and `file_remove_at(name)` accept a
single filename component stored at cell `name` (1–255 bytes and a zero cell).
All require `native, fs` and return a result with a byte count, zero for
deletion, or the positive Linux errno. Each data byte uses one cell.
Use a private working directory under a single writer’s control. Creation
is exclusive, with mode 0600 subject to umask. Replacement writes a fresh
temporary file before a rename. The regular-file check and the subsequent
operation are separate system calls. This API does not guarantee persistence
through a power loss. See the [notes store](examples/notes/storage.oil).

With the Linux directory lock held, use
[`file_replace_sync_at(name, start, count)`](tests/durable/) to request
a file sync before rename and a directory sync after it. The parameter
layout follows `file_replace_at`. Its result distinguishes failure before
publication (`err(errno)`), synchronized success (`ok(0)`), and a visible
replacement whose directory sync failed (`ok(errno)`).

## Local streams and time

Both Linux targets support one blocking stream, up to 16 nonblocking
streams and one listener per process. Choose a Unix-domain socket or an IPv4
loopback connection. These functions return `result`.
Match `ok(value)` or `err(errno)` with positive Linux error numbers. The
pathname has type `bytes` and the other arguments and payloads are `u64`.

| Call | Required effects | Successful result |
| --- | --- | --- |
| `loopback_listen(port)` | `network, local` | Listen on 127.0.0.1. Port 0 lets the kernel choose. Ports above 65535 return `err(22)`. |
| `loopback_port(listener)` | `network, local` | Assigned TCP port, in host order |
| `loopback_try_connect(port)` | `network, local` | Nonblocking TCP stream to 127.0.0.1, port 1–65535 |
| `local_listen(path)` | `local` | New listener handle for a private pathname of 1–107 bytes |
| `local_accept(listener)` | `local` | Block for a connection and return its stream handle |
| `local_try_accept(listener)` | `local` | Return a nonblocking stream handle or `err(11)` when no connection is queued |
| `local_connect(path)` | `local` | Fresh nonzero handle for a pathname of 1–107 bytes |
| `local_try_connect(path)` | `local` | Nonblocking Unix stream for a private pathname of 1–107 bytes |
| `local_read(handle, start, count)` | `local, native` | Bytes read, or zero at EOF. Each received byte replaces one cell. |
| `local_write(handle, start, count)` | `local, native` | Bytes sent from the low byte of each cell, including zeros |
| `local_wait(handle, timeout_ms)` | `local` | 1 on input, hangup or socket error, 0 on timeout |
| `local_poll(start, count, timeout_ms)` | `native, local` | Number of ready entries in a [table of 1–18 handle and event triples](lib/reactor/#linux-stream-primitives) |
| `local_close(handle)` | `local` | 0. The handle is invalidated even if the kernel reports a close error. |
| `unix_ms()` | `clock` | Whole milliseconds since the Unix epoch, subject to wall-clock adjustments |
| `monotonic_ms()` | `clock` | Whole milliseconds from the monotonic clock for measuring intervals |
| `monotonic_ns()` | `clock` | Nanoseconds on the same clock. Actual precision depends on the operating system. |

Read and write accept 1–4096 cells wholly inside the workspace. Both may
transfer fewer bytes than requested. Advance by the returned count before
retrying. A short read leaves the rest of the range untouched. Writes use
[`MSG_NOSIGNAL`](https://man7.org/linux/man-pages/man2/send.2.html) so
a disconnected peer can return `err(32)` without terminating the process.
Use [polling](https://man7.org/linux/man-pages/man2/poll.2.html) with a timeout
of 0–60,000 ms, then read to distinguish input, EOF and errors. The timeout
applies only to the wait. Invalid ranges or timeouts return `err(22)`.
Stale handles return `err(9)` even after reconnecting. The client supplies
any protocol and authentication.

[`local_try_connect`](tests/try-connect/) shares 16 stream slots with
`local_try_accept` on the development Linux compiler. A full table gives
`err(16)`. When the listener queue fills, the runtime closes the attempt
and returns `err(11)`. Retry later with a fresh call. The
[SQL pool](lib/web/async/) uses this operation.

`local_connect` and `local_accept` share the blocking slot. Use
`local_try_accept(listener: u64) -> result needs { local }` to accept clients
while a display connection is open. If all 16 slots are busy it returns
`err(16)` and leaves the next client queued. See the [eight-client echo
server](examples/multiplex/) for round-robin scheduling and backpressure. Each call sets the private listener's mode before
[accepting](https://man7.org/linux/man-pages/man2/accept.2.html).
The accepted streams keep their own modes. Closing a listener leaves
the streams usable. For the nonblocking handle, `local_read` and
`local_write` return `err(11)` when they would block. Keep the unsent
suffix and retry on a later event loop turn. `ok(0)` on a read means EOF.
`local_wait` tests readability, including EOF, even on a nonblocking stream.

Both listener types use the same `local_wait`, both accept calls, stream I/O and
`local_close` operations. Only one listener can be active at a time. A TCP
listener accepts requests from other processes on the local machine.
It never creates or removes a socket file.

`loopback_try_connect` opens a nonblocking stream to 127.0.0.1 only.
It shares the same 16 slots as `local_try_connect` and `local_try_accept`.
Invalid ports return `err(22)`. A successful call can still have a TCP
handshake in progress. Use `local_poll` with mask 4 and a finite deadline
before the first write. Check the write result even when polling reports
readiness, since a refused connection can surface there as `err(111)`.
Close the handle on every path, including timeout. The
[HTTP client](lib/web/client/) shows GET and POST with bounded replies.

For Unix sockets use a private directory that other processes cannot modify. Binding
creates a socket with mode 0600, restores the process umask, and refuses
an occupied name. `local_wait` also works on the listener. Close each
accepted stream before reusing its slot. Explicitly close the listener
to remove its socket path. Close checks the pinned device and inode,
leaving a detected replacement alone and returning `err(116)`. The
identity check and removal use separate kernel calls, so the directory
must remain under the application's control. An abrupt exit can leave
the socket file behind. The runtime keeps one private page for listener
generations once listening has been requested.

Run `python3 bootstrap/tests/local/listener.py` for an
[Oil server](tests/local/server.oil) exchanging binary data with a local
peer, including simultaneous streams, write backpressure, 48 reconnects
and path replacement checks.

Run `python3 bootstrap/tests/local/verify.py` from the project root for an
[Oil client](tests/local/client.oil) and an isolated test peer in a temporary
directory. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to execute
both seeds and compare their generated clients byte for byte.

## Additional checks

Run [the portable corpus](tests/portable/) for byte-exact output and
diagnostics across the Linux, macOS, Wasm and Windows backends. The
[frame decoder](examples/frames/) combines typed errors, read-only packet
views and a locked project with pure tests.

* [Freestanding libraries](lib/README.md) include ASCII classification,
  case-insensitive comparison, decimal and hex parsing, and hex formatting.
  Run `bootstrap/tests/lib/verify.sh` from the project root.
* [The queue and timeout models](models/examples/README.md) include failing
  schedules and repairs. Run `bootstrap/models/examples/verify.sh`.
* [Target verification](tests/targets/README.md) checks malformed ELF images,
  repeats the compiler build in a minimal filesystem and tests binary output.
  Run `bootstrap/tests/targets/verify.sh` on Linux with Bubblewrap.

## Crude integration

The [Crude examples](https://github.com/nearbycoder/crude/tree/main/examples)
exercise the freestanding subset. The list replays keyboard input, keeps
focus separate from selection and renders both a JSON control tree and a
pixel buffer. The slider needs variable step sizes. [The divisor checks](divisors.oil)
cover that arithmetic on both CPU targets.

| Application need | Current compiler support | Remaining boundary |
|---|---|---|
| Input events and time | Local streams, bounded waits, monotonic milliseconds and virtual time | Window protocol handling and cancellable waits |
| Widget state and handlers | Typed records, immutable updates and statically bound effect handlers | First-class callback values |
| Coordinates | Checked signed and unsigned arithmetic, [fixed point](lib/fixed/) and [binary32](lib/float32/) | Floating-point types and literals |
| Rendering | Separate pixel array with 16,777,216 entries | Larger surfaces and independent array allocation |
| Desktop targets | Linux ELF, [macOS Mach-O and Windows PE](../docs/platform-bootstrap.md) | Full Windows frontend and Intel Mac hardware verification |
