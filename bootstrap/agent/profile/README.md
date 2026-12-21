# Oil language profiles and Linux builtin queries

From 0.4.1, `signedCells` on each dialect describes its two signed
workspace calls, index type, slot count, effect and a runnable example.
The Rust reference dialect reports `null`. Check the actual driver in
[the matrix](../capabilities/) before choosing a target.

Build [profile.oil](profile.oil) with the Linux seed. It imports the
checked-in [data.oil](data.oil) generated from [builtins.json](../builtins.json)
and [language.json](language.json). The executable runs on its own, with
no inventory file, interpreter or shared libraries.

From the repository root on Linux x64, run

```sh
profile="$(mktemp -d)/profile"
bootstrap/seeds/oil-linux-x64 build bootstrap/agent/profile/profile.oil -o "$profile"
"$profile" language
"$profile" lookup packed_read
```

On Linux ARM64 use `bootstrap/seeds/oil-linux-arm64`. Each command writes
one compact JSON object and a newline to stdout.

## Choose a driver and check a language feature

`profile language` returns [language.json](language.json) as
`oil.profile.language.v1`. This describes the compilers in this checkout.
It does not inspect an installed compiler. The other commands keep their
`oil.profile.v1` replies, including the Linux effect names in `capabilities`.

Select a key in `drivers`, then use its `dialect` to look up the language
rules in `dialects`. For example, to find the checked update limit for
arrays of `u64` on Windows with jq, run

```sh
"$profile" language | jq '.dialects[.drivers["windows-x64"].dialect].fixedArrays.operations.array_set'
```

Use `checkArgs` and `buildArgs` as argument arrays after the driver executable.
Replace entire `{source}`, `{output}` and `{target}` arguments with a source
path, a **new** output path and a Linux target from `targets` respectively.
On a failed JSON check, expect `checkErrorExit` and stop before building.

| Driver | Invocation notes |
| --- | --- |
| `linux` | Either Linux seed builds both targets. Keep `--target` after the output path. |
| `macos-arm64` | The [Apple silicon driver](../../targets/macos/) selects its own target. |
| `windows-x64` | Use the [PE generator](../../targets/windows/) with `check --json FILE`. Extra Linux flags are interpreted as file names. |
| `wasm`, `wasm-runtime` | [Wasm](../../targets/wasm/) checks while building, so `checkArgs` is null. Validate the module with the selected mode's imports. |
| `rust` | The [reference CLI](../../../llms-reference.txt) takes `check FILE --json`. A failed check exits 1. Use `describe` for its own builtins. |

For the [Rust reference compiler's C interface](../../../docs/native-objects.md),
use `drivers.rust.nativeExports.objectArgs` and `headerArgs` with the same
source and distinct output paths. Confirm the actual compiler reports
`targets.object.abi` matching the profile's `nativeExports.abi` under
`oil describe`. For byte arguments, also check `nativeExports.borrowedBytes`
and `targets.object.borrowedBytes` are both true. For a flat numeric record
result, check `nativeExports.recordResults` and `targets.object.recordResults`
are both true. Generate a fresh header for the exact layout. These targets first
appear in source after v0.4.2.

For binary32, compare `drivers.rust.nativeExports.binary32` with
`targets.object.binary32`. The fields identify the checked
[arithmetic module](../../../lib/float32.oil), its `u32` bit representation,
the four recognized forwarders and their integer fallback. The hardware
field identifies a supported configuration. Actual use depends on the
checked definitions, target and [caller's floating-point environment](../../../docs/native-objects.md#when-objects-use-hardware).
See the [camera example](../../../lib/camera.oil) for a scalar export.

On Linux, `drivers.rust.linuxBuild.objectSeparateSections` describes object
builds with separate function and data sections. Confirm
`targets.object.separateSections` in the running CLI. For an executable,
use `linuxBuild.nativeGcSectionsFlag` only if `targets.native.gcSections`
is true and `targets.native.gcSectionsFlag` agrees. Enabling this option
allows the linker to discard unreferenced sections. Keep the default when
a host relies on symbols that are only looked up dynamically.

For Linux and Apple silicon, the argument arrays enable `--must-use` and
`--strict-borrows`. Insert at most one flag from `checkModes` after
`--json` for more diagnostics. Other drivers omit these safety flags.

To opt into [stronger checks during a loan](../../tests/helper-lifetimes/),
look up `drivers[driver].checked`. On Linux and Apple silicon, replace
the two flags in `checked.implies` with `checked.flag` (`--checked`) for
both check and build. This also rejects tracked writes when the compiler
cannot prove that the destination is disjoint from the borrowed bytes.
The analysis covers a limited set of direct operations and helper calls.
It can reject a write that would be disjoint at runtime. A null `checked`
means the driver lacks this mode.

* `constants` applies to every driver. Operator groups go from lowest to
  highest precedence. `maxDepth` counts pending operators and open parentheses
  together. See the [checked constant rules](../../tests/const/).
* The bootstrap dialect has [immutable fixed arrays](../../tests/native-arrays/).
  Lengths and constant indices accept module constant expressions. All
  operations use the array's length limits unless the operation specifies a
  smaller maximum. `array_get(a, i)` returns `ok(value)` or `err(i)`.
  `array_with(a, K, x)` returns a copy. `array_set(a, i, x)` evaluates
  `x` even on a miss and returns `ok(copy)` or `err(i)`. A visible
  function of the same name takes precedence. These forms have no builtin
  rows. A null `fixedArrays` means the dialect lacks this syntax.
* `result.bare` gives the success and error types of plain `result` in
  order. `typed` indicates whether explicit type arguments are accepted.
  The [payload limit](#records-with-array-fields-and-typed-results) applies
  to each arm separately. A direct array success fits seven words.
* `drivers.linux.lowering` lists separate source transformations.
  [oarray](../../tools/oarray/) adds local constant indices and arrays of
  `i64`, `bool` or records within its word limits.
  [oprotocol](../../tools/oprotocol/) specializes static protocols.
  Pass the transformed source to the Linux compiler.

## Arrays of scalar options

Linux, Apple silicon, Windows and both Wasm modes accept
[`[option<T>; N]`](../../tests/option-arrays/) directly. Read
`fixedArrays.optionElements` for their lengths and operations. The
outer `fixedArrays.element`, length limits and operations describe
`u64` arrays. Rust has `fixedArrays: null` and rejects both array types
and array literals.

This query extracts a program that prints `missing`, `0` and `miss 2`
on separate lines.

```sh
"$profile" language | jq -r '.dialects[.drivers.linux.dialect].fixedArrays.optionElements.examples.states.source'
```

Substitute `u64`, `bool` or `bytes` for `T`. The first element of
`[some(false), none]` supplies the type. A leading `none` needs context
from a local annotation, parameter or return type, even when a later
element is present. Both updates take the replacement type from the
receiver, so `array_with(a, 0, none)` clears slot zero on a copy.

| Operation | Length | Return type |
| --- | --- | --- |
| `a[K]` | 1–4 | `option<T>` |
| `array_with(a, K, item)` | 1–4 | `[option<T>; N]` |
| `array_get(a, i)` | 1–4 | `result<option<T>, u64>` |
| `array_set(a, i, item)` | 1–3 | `result<[option<T>; N], u64>` |

A checked read distinguishes `ok(none)` from `ok(some(0))`,
`ok(some(false))` or `ok(some(""))`. Only a miss returns `err(i)`,
preserving all 64 bits. The constant index rules and visible function
precedence in `fixedArrays` apply to both element kinds.

Each element uses two words, including its presence tag. Four elements
fill eight words. A direct array success requires a plain `u64` error and fits
at most three elements in seven payload words. In
[internal calls](../../tests/option-array-cross/slots.oil), all element
words count toward the 16 argument words and 64 live slots.
The outer result tag costs one live slot and zero argument words, so a
three-element update result takes six argument words and seven live slots.

Function type parameters and nested options cannot supply `T`. An
array can be a record field. Direct array types cannot be enum or
option payloads, result errors or exported parameters or returns.

## Results with an optional value

Read `result.optionSuccess` from the selected dialect. This query extracts
a Linux example that prints `off`, `missing` and the error code `42` on
separate lines.

```sh
"$profile" language | jq -r '.dialects[.drivers.linux.dialect].result.optionSuccess.examples.states.source'
```

Linux, Apple silicon, Windows and both Wasm modes support three
[direct option successes](../../tests/result-option-cross/) in internal
calls.

* `result<option<u64>, u64>`
* `result<option<bool>, u64>`
* `result<option<bytes>, u64>`

Substitute a concrete `payloadTypes` entry for `T` in `syntax` and
`tryBinds`. A function type parameter, nested option or nested result
cannot fill that position. `requiresError` means plain `u64`. Even a
range covering all unsigned values is invalid. `result.optionError`
is false on every driver. These pairs cannot cross an export boundary.
The Rust reference dialect has `optionSuccess: null`. It accepts
concrete option fields and bare numeric results separately.

A parameter, return type or local annotation supplies the expected pair
for `ok(none)`. For example, write `let r: result<option<bool>, u64> = ok(none);`.
Both `ok(item)` in a match and `let item = try r;` bind the whole option.
Only `err(code)` propagates through `try`. Match `item` again to distinguish
`none` from `some(false)`, `some(0)` or `some("")`.

Each parameter uses two of the 16 argument words for the value and
option tag. The outer result tag brings the cost to three of 64 live
slots, even on error. [Eight parameters](../../tests/result-options/),
13 more result bindings and one scalar fill those slots.

## Generic records and option fields

Read `genericRecords` from the dialect and `genericFunctions` from the
driver. All drivers accept the three `concreteRecordOptionPayloads` in
fields such as `item: option<bool>`.

| Driver | `record Box<T>(item: option<T>);` | `fn id<T>(x: T) -> T { x }` |
| --- | --- | --- |
| `linux` (both CPUs), `macos-arm64`, `windows-x64` | Yes | Yes |
| `wasm`, `wasm-runtime` | Yes | No |
| `rust` | No (`genericRecords` is null) | No |

For example, to get the checked programs for standalone Wasm, run

```sh
"$profile" language | jq '.dialects[.drivers.wasm.dialect].genericRecords.optionFields.examples'
```

Each example contains a complete `source` and either exact `stdout` or the
expected diagnostic message. In `binding`, the annotation in
`let empty: Box<u64> = Box(none);` supplies the missing type. Without
context, `let empty = Box(none);` fails with `cannot infer option payload`.

* A [generic record](../../tests/generic-records/) declares one to four
  distinct parameters, each used in a field. Names begin with an uppercase
  ASCII letter. Annotations give every argument in declaration order.
  Positional and labeled constructors infer them afresh. Repeated uses
  must agree. An update keeps the base declaration
  and all its arguments even when every field is replaced.
* An [option field](../../tests/generic-options/) can be the only use of
  `T`. A present value, typed option (including a projection), typed `if`
  or `match` arm, another field sharing `T`, or the update base can bind it.
  A matching local, call parameter or return annotation also supplies
  context. A fold needs its accumulator type before checking the body.
* If any field uses `option<T>` or `[option<T>; N]`, every use of that
  parameter must resolve to `u64`, `bool` or `bytes`. An independent
  plain parameter can also carry an ordinary `slice` or, where
  `genericFunctions` is true, a
  [helper's type parameter](../../tests/generics/). An unconstrained helper
  parameter cannot supply an option payload, including in a standalone
  `option<T>` signature. Signed, narrow and ranged types cannot be type
  arguments. Nested options and generic records as enum payloads are
  unsupported.
* A plain parameter field uses one word. An option uses two even when
  absent. Four options fill the eight words of a record without arrays.
  Two such records fill the 16 argument words and six more copies fill
  all 64 local slots.

## Records with array fields and typed results

In the bootstrap dialect, both concrete and generic records can contain
`[u64; N]` or `[option<T>; N]` fields. See `genericRecords.arrayFields`
for syntax and inference, and `fixedArrays` for element widths and lengths.
An array element can use a record parameter only in `option<T>`.
A field of type `[T; N]` is invalid.

In `record Stops<T>(values: [option<T>; 2]);`, the second element of
`Stops([none, some(42)])` binds `T` to `u64`. A standalone literal
`[none, some(42)]` still needs a type. If all elements are absent, a
typed array, another field sharing `T`, the update base or an expected
record type can supply the missing information. The
[route cases](../../tests/route-cross/) check inference, copies and
the order of evaluation.

All records have at most eight fields. Each array counts once and uses
the sum of its element widths. Use these word limits per record and
per [typed result](../../tests/typed/) arm.

| Record layout | Record | Either result arm |
| --- | --- | --- |
| No array fields | `genericRecords.maxRecordWords` = 8 | `result.maxPayloadWords` = 7 |
| At least one array field | `genericRecords.arrayFields.maxRecordWords` = 16 | `result.maxArrayRecordPayloadWords` = 15 |

The wider limit applies even if the only array is the last field.
The larger of the two arms counts toward the 16 argument words. Add
one slot for the result tag when counting the 64 live slots. The
seven-word limit still applies to other payloads, including direct
array successes.

Read `result.genericRecord` for the allowed arms and type arguments.
Each generic record in a result needs concrete `u64`, `bool` or `bytes`
arguments, even for a plain parameter that could otherwise hold a
`slice`. A call checks both arms, including the inactive one. With
`try`, the propagated error must match the enclosing error type,
including the record declaration and all ordered type arguments.
These pairs work in internal calls. The reference dialect has
`result.genericRecord: null`.

This query extracts an example that prints `42` and `closed` using
`result<Stops<u64>, Stops<bytes>>`.

```sh
"$profile" language | jq -r '.dialects[.drivers.linux.dialect].result.genericRecord.examples.bothArms.source'
```

## Enums, formatted output and cleanup

The bootstrap dialect lists [generic enum](../../tests/native-enums/)
arguments and qualifiers under `genericEnums`. It also describes
[interpolation](../../tests/native-interpolation/) for output. Check
`drivers[name].formatInterpolation` before storing the message in a
workspace. Both Wasm modes can print, and only `wasm-runtime` can
format to a snapshot.

Check `collectionLoops` for the accepted sources and bindings. Use
`blockCleanup.statement` only if `blockCleanup` is non-null. The Linux
and Apple silicon drivers evaluate [cleanup](../../tests/native-cleanup/)
arguments on registration and run the saved calls in reverse order
when leaving the block. Process termination bypasses remaining calls.

## Linux builtin queries

For example, the lookup above returns

```json
{"schema":"oil.profile.v1","ok":true,"targets":["linux-x64","linux-arm64"],"capabilities":["native","stdin","stdout","args","fs","local","clock","stderr","env","network"],"builtins":[{"name":"packed_read","args":["u64","u64"],"returns":"result","needs":["native","stdin"]}],"count":1}
```

| Command | Which signatures match |
| --- | --- |
| `list` | All signatures in inventory order |
| `lookup NAME` | Every overload of the exact, case-sensitive name |
| `returns TYPE` | Every signature with the exact return type |
| `requires EFFECT...` | The builtin needs every named effect and may need others |
| `allows [EFFECT...]` | All effects the builtin needs are in the supplied set |

Use the inventory spelling for return types. For example, `returns result`
finds builtins such as `packed_read` that return `result<u64, u64>`.
The other return types are `bool`, `bytes`, `slice`, `u64` and `unit`.

Pass effects as separate arguments. Order and duplicates have no effect.
For example, `requires native stdin` includes `stdin_seek`, which also
needs `fs`. The query `allows native stdin` excludes `stdin_seek` and
includes `packed_read`. With no arguments, `allows` selects only rows with
empty `needs`. Callers must also account for effects from argument
expressions and other callees.

`count` counts signatures. Both `lookup print` and `lookup write` return
two rows, each with an `aliasOf` implementation name. See the
[inventory guide](../README.md) for type and syntax details.

Valid queries exit 0, including effect filters with no matches.
An unrecognized builtin such as the syntax form `ok` exits 2 and returns

```json
{"schema":"oil.profile.v1","ok":false,"error":{"code":"unknown_name"}}
```

Unrecognized return types and effects return `unknown_type` and
`unknown_effect` respectively. Invalid commands or argument counts
return `usage`. All errors use the same format and exit 2.

## Developer checks

After updating either JSON file, run `python3 bootstrap/agent/profile/generate.py`
and rebuild the executable. To check freshness and test the CLI without
changing the sources, use Python 3.9+ and the host seed.

```sh
python3 bootstrap/agent/generate.py --check
python3 bootstrap/agent/profile/verify.py bootstrap/seeds/oil-linux-x64
```

The verifier checks generated data and exact CLI replies, then runs
[generated programs](probes.py) through the published argument arrays.
It tests constant and result limits, every array width, misses at the
maximum `u64`, rejected inputs, flag handling and Linux lowering. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute emulator
path to run the other Linux profile, seed, lowerers and programs too.

The verifier checks the embedded examples and the [shared generic
programs](../../tests/generic-cross/) with their rejection messages.
It reads back every field for all 256 plain and 81 optional four-parameter
substitutions and checks one word beyond each layout limit. Separate
probes exercise concrete options and generic function syntax on each driver.

The [route programs](../../tests/route-cross/) cover all record widths
from one to 16 words, both result arms through 15 words, mismatched
substitutions, `try` and the argument and live slot limits. Separate flag
probes check that `--checked` implies both safety flags, rejects unresolved
direct and helper writes and accepts a disjoint write on Linux and Darwin.

The [optional result cases](../../tests/result-option-cross/) exercise all
three payloads, full-width misses, `try`, folds and both slot limits through
the same driver arguments. The verifier checks the rejection messages for
invalid pairs, constructors, bindings and exports. Rust must reject each
typed lookup at the opening `<` of the result type.

The [option array cases](../../tests/option-array-cross/) cover all 30
presence patterns per payload, fixed and checked copies, full-width misses,
evaluation order, `try`, slot limits and the corresponding diagnostics.
Rust must reject both an annotation and an inferred literal for each
payload. The Linux lowering probes use a local index for these arrays.

To check compiler sources ahead of the seeds, build both Linux drivers
in scratch space. With `QEMU_AARCH64` set on x64, use `--guest-seed` to
select the rebuilt ARM64 compiler. Without this flag the emulator runs
the checked-in guest seed.

```sh
work=$(mktemp -d)
bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o "$work/oil-linux-x64"
"$work/oil-linux-x64" build bootstrap/oil.oil -o "$work/oil-linux-arm64" --target linux-arm64
OIL_SEED="$work/oil-linux-x64" python3 -IB bootstrap/agent/profile/verify.py \
    "$work/oil-linux-x64" --guest-seed "$work/oil-linux-arm64"
```

Cross-compilers check sources and build PE and Mach-O images on Linux.
The verifier does not execute those images. Node, when available, runs
both Wasm modes. The Rust probes use `target/release/oil` when present
and require a native C toolchain. To require them explicitly, pass
`--rust PATH` after the seed argument. With the locked dependencies
cached locally, build and test the reference CLI offline on Linux x64.

```sh
work=$(mktemp -d)
cargo build --locked --offline --release --bin oil --target-dir "$work/target"
python3 -IB bootstrap/agent/profile/verify.py bootstrap/seeds/oil-linux-x64 \
    --rust "$work/target/release/oil"
```
