# Oil programs in WebAssembly

Build a standalone WebAssembly module with the Linux Oil seed. The generator
uses [Oil for parsing and checks](compile.oil) and [Oil for binary encoding](binary.oil).
It runs independently of the original toolchain. The module has no start
function or WASI dependency. Only programs with output calls have an import.
Linear memory is allocated only when needed. Functions share identical Wasm
signatures and adjacent locals share type declarations after Oil checks finish.

From this directory on Linux x64, run the following in a fresh output directory.
On Linux ARM64, use the `oil-linux-arm64` seed.

```sh
out=$(mktemp -d)
seed=../../seeds/oil-linux-x64
"$seed" check --must-use --strict-borrows source.oil binary.oil compile.oil
"$seed" build --must-use --strict-borrows source.oil binary.oil compile.oil -o "$out/oil-wasm"
"$out/oil-wasm" example.oil -o "$out/example.wasm"
node --input-type=module - "$out/example.wasm" <<'JS'
import { readFile } from "node:fs/promises";
const bytes = await readFile(process.argv[2]);
const { instance } = await WebAssembly.instantiate(bytes);
const { tick, average, admit, mix } = instance.exports;
console.log(tick(1023n, 2n));                   // 1n
console.log(average(42n, 6n));                  // 7n
console.log(average(42n, 0n));                  // 0n
console.log(admit(2n, 3n));                     // 1
console.log(BigInt.asUintN(64, mix(10n, 11n))); // 1099511628211n
JS
```

Node is one possible host for the module. A browser can use the same
`WebAssembly.instantiate` call on a fetched array buffer. Oil passes u64
as i64 bit patterns. In JavaScript pass BigInt arguments and use
`BigInt.asUintN(64, result)` to read large unsigned answers. Boolean
parameters accept an i32 with zero meaning false. Boolean results are 0 or 1.
Numeric `result` values carry a full u64 inside the module. To exchange the
full range with a host, pass [`--wide-results`](#result-abi) when compiling.

The CLI accepts one or more source paths and reads stdin
when invoked without paths. By default, inputs share a 65,536-byte source budget
including one newline inserted between files. The module
goes to stdout unless a new file is requested with `-o`. A syntax or
checking error exits 2 with a zero-based source byte offset on stderr.
The compiler finishes checking and assembly before opening the destination.
The output mode is 0666 subject to umask, with exclusive creation.

Pass `--locations` before the paths to also show the input number, line
and byte column, all starting at 1. For example,
`input 2:3:4: unknown binding 87` points to the fourth byte of line 3 in
the second file. The final offset counts bytes across all inputs, including
the inserted newlines. Stdin is input 1. The flags `--locations`,
`--runtime` and `--wide-results` can appear in any order before the paths.

```sh
printf '%s\n' 'export fn square(n:u64)->u64 { let x = n & 65535; x * x }' |
  "$out/oil-wasm" > "$out/square.wasm"
```

## Supported source

Provide at least one `export fn` or a parameterless `fn main() -> unit`.
The latter becomes a callable `main` export. Instantiation never calls it.
[The example](example.oil) shows
checked coordinates, a zero-safe average, a predicate and wrapping arithmetic.

Both modes accept calls to functions declared later, including in another
input file. By default, functions, records, enums and
[constants](#unsigned-constants) share a namespace across files.
Use [`private fn`](#file-private-functions) for a file-local helper.
The compiler checks callees before callers and keeps Wasm function
indices and exports in source order. Duplicate functions, unknown callees
and recursive cycles are errors, including cycles in unused private functions.

```oil
export fn average(total: u64) -> u64 { total / group_size() }
fn group_size() -> u64 { 4 }
```

- Parameters, immutable `let` bindings and return values use
  [unsigned integers](#checked-ranges-and-fallible-bindings), `bool`,
  `bytes` or `result`. Unexported signatures and local bindings can also use
  [signed integers](#signed-integers), `slice`, [scalar options](#scalar-options), [typed results](#typed-results),
  [fixed arrays](#fixed-arrays), [records](#immutable-records) and [enums](#enums).
  Functions can return `unit`.
  Separate unit statements with semicolons. A unit `if` can omit its `else`.
- Expressions support decimal integers, booleans, parentheses, function calls,
  `if` with `else`, comparisons, `!`, short-circuit `&&` and `||`, signed
  and unsigned `+`, `-`, `*`, `/`, `%`, and unsigned bitwise `&`, `^`, `|`.
- `count_ones`, `leading_zeros` and `trailing_zeros` take one u64. The
  checker tracks the result in 0 through 64.
- Arithmetic requires provable bounds. Bounds propagate across calls in
  either declaration order. For unsigned operands, multiplication must fit at
  the largest possible product and division requires a nonzero lower bound.
  Use `wrap_add`, `wrap_sub` or
  `wrap_mul` for modular arithmetic. Use `sat_add` to clamp at the unsigned
  maximum and `sat_sub` to clamp at zero. A direct comparison between
  unsigned bindings can also [prove a subtraction](#checked-ranges-and-fallible-bindings).
- For a plain `result`, `ok(n)` and `err(code)` accept every u64 through
  18,446,744,073,709,551,615. Use `match r { ok(v) { v } err(e) { 0 } }`
  to handle a result in Oil.
- `for i in range(limit) { ... }` evaluates its limit once. Its body must
  return unit. The index belongs to that body. Both modes support
  [`break` and `continue`](#loop-control).
- [Collection loops](#collection-loops) visit arrays, byte strings and
  slices. Use `for item in source` or `for index, item in source`.
- Both modes accept [interpolated output](#interpolated-output).
  With `--runtime`, [`format`](#format-a-snapshot) can keep a message
  as a byte string.
- A `fold i in range(limit) with state = initial { ... }` carries a u64, i64,
  bool, option, result, slice, array, record or enum. Default mode requires a proved
  upper bound of 65,536 iterations for each range. The index is bounded by the range.
  The changing accumulator has no implied numeric bounds from the initializer.
  A nested fold has its own limit and accumulator. There is no aggregate
  instruction budget.
- Default limits include 65,536 source bytes, 256 functions, 16
  parameters per function, 64 physical slots per function, 512 parser
  frames, 524,288 instruction bytes and 1,000,000 module bytes. Both
  modes recycle slots at lexical scope boundaries. The 64-slot budget
  includes parameters and shared temporaries. It covers the sum of the
  peak i32 and i64 slot counts, which can occur in different scopes.
  A `for` loop needs an index and a limit. A fold also needs an accumulator.
  An option or numeric `result` uses one slot of each type.
  A match with named arms saves the payload once. Arm bindings can reuse
  slots of the same Wasm type. See [capacity](capacity.md) for temporary slots.
  A `run` releases its service slots after its last handler. Bindings in a
  single block remain allocated through its end, even after their last use.
  Identifiers use ASCII letters, digits and underscores. Line comments
  start with `//`.
- This is a separate subset compiler. Neither mode implements recursion.
  The Linux compiler still emits ELF directly.

### File-private functions

A plain `fn` is callable from every input. An `export fn` is also callable
by the Wasm host. A `private fn` is callable only from its own input and
never appears in the module's exports. For example, these two files can
each declare `adjust` in either order.

```oil
// left.oil
export fn left(x: u64) -> u64 { adjust(x) }
private fn adjust(x: u64) -> u64 { wrap_add(x, 1) }
```

```oil
// right.oil
export fn right(x: u64) -> u64 { adjust(x) }
private fn adjust(x: u64) -> u64 { wrap_mul(x, 2) }
```

Pass the paths separately with `oil-wasm left.oil right.oil -o pair.wasm`.
The compiler tracks the input of each call, including handlers passed to
`defer`, `and_then` and `recover`. The Wasm subset does not support
function-typed parameters, generic functions or `use` imports.
Stdin and the [in-memory compiler](../../examples/wasm-compiler/) each
accept one source. Concatenating files before compilation erases their
boundaries and changes which helpers are visible.

The whole private declaration, from `private` through the closing brace,
must be in one input. Shared functions can still span inputs. A private
name cannot repeat in its own input or conflict with a shared function,
export, record, enum or constant in any input. `main` cannot be private.
The word `private` remains valid as a function, parameter or local name.

### Loop control

`break` exits the nearest enclosing loop body. `continue` skips the rest
of the iteration. In a `for`, it increments the index once and tests the
saved limit. In a [runtime `while`](#runtime-checks-and-crude-integration),
it evaluates the entire condition again. The usual range limits apply
even if the first iteration always exits.

```oil
fn main() -> unit needs { stdout } {
    for i in range(10) {
        if i == 4 { break };
        if i % 2 == 0 { continue };
        print(i)
    }
}
```

This prints 1 and 3. Both statements have type `unit` and work inside
`if` and `match` arms. Calls and references to bindings named `break` or
`continue` keep their usual meaning. The compiler still checks types,
effects and ranges after a jump.

A jump cannot cross a `fold`, including its limit or initializer. It also
cannot abandon a saved left operand, an earlier argument or array element,
a record override or the input to `run`. A jump can leave the receiver
of `array_get`, `array_set` or `array_with`. Both dynamic operations keep
the receiver while evaluating the index. `array_set` keeps both operands
while evaluating the replacement. A jump can leave the replacement in
`array_with` only for a one-element array, since wider arrays have
unchanged elements to keep.
An inner loop can still use both statements in those contexts.
See [the bounded example](loop-control.oil).

### Collection loops

Both modes evaluate the source once before either loop binding is in
scope. The index starts at zero. Each item and its optional index are
immutable, visible only in the body. A `continue` advances once, including
inside a match arm. A `break` exits the nearest loop.

```oil
fn main() -> unit needs { stdout } {
    let readings = [some(42), none, some(0)];
    for i, item in readings {
        match item {
            some(n) { print(f"{i} = {n}") }
            none { print(f"{i} missing") }
        }
    }
}
```

| Source | Value bound to the item |
| --- | --- |
| `[u64; N]` | Each full-width integer in order |
| `[option<T>; N]` | Each option, including `none`, for `u64`, `bool` or `bytes` |
| `bytes` | One `u64` in 0–255 per byte. The two bytes of `"é"` are 195 and 169. |
| `slice` | Each visible byte in 0–255, including zero. Empty and invalid views skip the body. |

The compiler infers the source type. After `in`, `bytes(expr)` and
`slice(expr)` can specify it explicitly. Array indices are bounded by
`N - 1`. Collection lengths come from the saved array type or validated
span. The limits on explicit `range` loops do not truncate collections.
See [the packet example](iteration.oil) for nested loops over an
optional array, a UTF-8 header and a binary packet.

A slice loop requires `native` and borrows the view until the loop ends.
Keep writes outside every active view. The compiler checks packed and
cell writes, including writes by callees and deferred handlers. It tracks
known offsets through local aliases and constant subslice offsets.
An unknown offset can cover the whole workspace. A helper's single
interval covers all its possible writes, including gaps. These conservative
checks can reject valid disjoint writes. The Wasm compiler has no explicit
`borrow` syntax. Host callbacks must also respect active views.

### Fixed arrays

Both modes support immutable arrays of `u64` or [scalar options](#scalar-options).
The element type and length must match. A one-element array stays
distinct from its element. A literal evaluates every element once, left
to right, even when followed by an immediate read. A trailing comma is optional.

| Element | Length | `array_get` result | Length for `array_set` |
| --- | --- | --- | --- |
| `u64` | 1–8 | `result<u64, u64>` | 1–7 |
| `option<T>` for `u64`, `bool` or `bytes` | 1–4 | `result<option<T>, u64>` | 1–3 |

```oil
const WIDTH: u64 = 1 + 2;

export fn last(x: u64) -> u64 {
    let a: [u64; WIDTH] = [10, 20, x,];
    rotate(a)[0]
}

fn rotate(a: [u64; WIDTH]) -> [u64; WIDTH] {
    [a[WIDTH - 1], a[0], a[1]]
}
```

`array_with(a, index, value)` returns a copy of the same length with one
element replaced. The replacement must have the exact element type.
The original array and its aliases keep all their values.

```oil
const WIDTH: u64 = 3;

fn main() -> unit needs { stdout } {
    let a: [u64; WIDTH] = [10, 20, 30];
    let alias = a;
    let b = array_with(alias, WIDTH - 1, 42);
    print(a[2]);
    print(b[2])
}
```

This prints 30 and 42. The receiver can be any array expression. It runs
once, including the element being replaced, before the replacement runs
once. Reading a different element of the copy still runs the replacement.

Lengths and the zero-based indexes in `a[K]` and `array_with(a, K, value)`
use [unsigned constant expressions](#unsigned-constants). Both modes reject
out-of-bounds constants and dynamic indexes in these positions. A local
`let` or a guard cannot supply a constant index.

Use `array_get(a, i)` for any `u64` index. It evaluates the entire array
once, then the index once, and leaves the array unchanged. It
returns `ok(value)` with the selected element when `i` is below the
length, and `err(i)` otherwise.
Even an out-of-bounds literal returns its full value as an error.

```oil
export fn sample(i: u64) -> result {
    let value = try array_get([10, 20, 30], i);
    ok(wrap_add(value, 1))
}
```

`sample(1)` returns `ok(21)` and `sample(3)` returns `err(3)`. Use
[`--wide-results`](#result-abi) to pass all 64 payload bits to the host.
Both forms of array read give an unsigned element the full `u64` interval.
To use it as a divisor, bind it first and guard that binding.

Use `array_set(a, i, x)` for a checked update at any `u64` index. It
evaluates the array, index and replacement once each in that order,
even on a miss. For an array of type `[T; N]` that fits in seven words,
the return type is `result<[T; N], u64>`. A hit returns `ok(copy)` with
just element `i` replaced by `x`. A miss returns `err(i)` with all 64 bits intact.
The original and its aliases keep their values in both cases.

```oil
fn revise(a: [u64; 3], i: u64) -> result<[u64; 3], u64> {
    array_set(a, i, 42)
}

export fn middle(i: u64) -> result {
    let b = try revise([10, 20, 30], i);
    ok(b[1])
}
```

`middle(1)` returns `ok(42)`, `middle(0)` returns `ok(20)` and
`middle(3)` returns `err(3)`. Eight unsigned elements or four options
fill eight words. These arrays still support `array_get` and `array_with`.

For an option element, a valid index can name an empty slot. A `try`
binding propagates only the invalid index and leaves an option to match.

```oil
fn label(i: u64) -> result<option<bytes>, u64> {
    let a: [option<bytes>; 3] = [none, some(""), some("ready")];
    let b = try array_set(a, 2, none);
    array_get(b, i)
}
```

`label(1)` returns `ok(some(""))`, `label(2)` returns `ok(none)` and
`label(3)` returns `err(3)`. The original last slot still holds `"ready"`.
Zero, false and empty bytes all count as present when wrapped in `some`.

Inference proceeds from left to right. `[some(false), none]` infers
`[option<bool>; 2]`. For a leading `none`, supply the type with an
annotation, parameter or return type. This context also flows through
a fixed projection, a typed `ok` and the receiver of the three operations.
Both updates take the replacement type from the receiver.

All three array operations accept a trailing comma. A visible
function with the same name takes precedence, even if declared later.
A local binding remains readable in `array_get(array_get, i)`.

Arrays can pass through local bindings, internal calls, branches, matches
and folds. Each unsigned element uses one i64. Each option uses an i32
tag and an i64 payload. The array itself needs no linear memory.
Functions taking arrays directly, in records or in results have a
[16-word argument limit](capacity.md). A [record field](#immutable-records)
can hold any supported fixed array. Exported array signatures, nested
arrays, direct array payloads of options, enum variants or result errors,
in-place assignment and whole-array comparisons are unsupported.

### Immutable records

Declare records before functions in each file. A caller can precede the
file that defines the record or a shared helper. Both modes support up
to 256 record declarations, enum declarations and [enum instances](#generic-enums)
combined. Record names start with an uppercase ASCII letter. A record
needs one to eight fields with unique names.
An integer or `bool` uses one word. An `option<u64>`, `option<bool>` or
`option<bytes>` uses two, including when absent. A fixed array occupies
the sum of its element widths in index order. A record containing at
least one array can use up to sixteen words. Other records have an
eight-word limit. A self-reference such as `record Loop(next: Loop);`
reports `recursive record layout` at the field name.

```oil
record Header(channel: u8[1..=15], size: u8);

export fn frame_size(large: bool) -> u64 {
    let header: Header = if large {
        Header(size: 255, channel: 15)
    } else {
        Header(1, 0)
    };
    total(header)
}

fn total(h: Header) -> u64[2..=257] { h.size + 2 }
```

Construct a record with positional arguments in declaration order or
label every field exactly once in any order. Both forms allow a trailing
comma. The checker verifies each expression against the type and inclusive
bounds of its field. Mixing forms, repeating a label or naming an unknown
field is an error.

An option field supplies the type for `none` in positional arguments,
labeled arguments and updates. Read the field with `.` and match it like
any other [option](#scalar-options).

```oil
record Item(id: u64, note: option<bytes>, active: option<bool>);

fn reset(item: Item) -> Item {
    Item(active: some(false), note: none, ..item)
}

fn title(item: Item) -> bytes {
    match item.note { some(text) { text } none { "untitled" } }
}
```

The [eight-word example](../../tests/portable/record-options.oil) combines
three options with a signed offset and a bounded divisor.

To update a record, put `..base` last, after any labeled overrides.
For example, `Header(size: 32, ..header)` keeps `header.channel` and
leaves `header` unchanged. The base can be any expression of exactly
the same record type. It supplies every omitted field. A trailing comma
is optional. `Header(..header)` copies the whole value. Whitespace or a
line comment can separate the two dots.

Arguments run once each in written order, including the base even when
every field is overridden. For example,
`Header(size: f(), channel: g(), ..make_header()).size` calls `f()`,
`g()` and `make_header()` in that order even though only the size is read.

A direct comparison such as `if row.count < LIMIT` can narrow the field
on that binding. Reads from other bindings or computed records keep the
declared bounds. Records with the same fields but
different names are distinct types, even if they each have only one field.

Unexported functions can take and return records. All arms of an `if` or
`match` can produce the same record type, and a `fold` can carry
one between iterations. Record words appear in declaration order, with
each option's i32 tag immediately before its i64 payload. Multi-word
returns and branches require Wasm multi-value support. The record itself
needs no linear memory. A byte string still uses the usual span into
[byte memory](#byte-strings). Exported signatures cannot contain records,
including with `--wide-results`. Bare `bytes` and `slice` fields,
nested records, whole-record comparisons and record services for deferred
handlers are unsupported.

### Generic records

Both modes accept one to four distinct type parameters. Their names
start with an uppercase ASCII letter and belong to the declaration.
Each must appear in a field, either directly or as the payload of an option,
including an option inside a fixed array.
Type arguments are concrete `u64`, `bool`, `bytes` or `slice`. A parameter
used in any option cannot be a slice, even in a plain field. An unsigned
parameter field has the full `u64` range. Concrete integer fields can
still carry bounds.

```oil
record Entry<V, K>(key: K, value: option<V>);

fn clear(row: Entry<bytes, u64>) -> Entry<bytes, u64> {
    Entry(value: none, ..row)
}

fn main() -> unit needs { stdout } {
    let old = Entry(42, some("ready"));
    let empty: Entry<bool, u64> = Entry(value: none, key: 7);
    print(clear(old).key);
    match old.value { some(s) { print(s) } none { print("-") } }
}
```

Write all arguments in annotations and omit them in constructors. Each
constructor infers its arguments independently. A typed option, another
field sharing the parameter, an update base or a matching annotation
on a binding, call parameter or return can supply the type of `none`.
Inside an option field, a typed arm of an `if` or `match` can resolve
another arm's `none`. A fold needs its accumulator type before its body.
An isolated `let x = Entry(42, none);` fails with
`cannot infer option payload`.

In a field of type `[option<T>; N]`, a later `some` can resolve a leading
`none`. An all-absent array can take its type from a matching annotation,
another field, an update base or a typed branch of the same length.
Outside a generic field, the usual [array inference rules](#fixed-arrays)
apply.

The declaration and ordered arguments determine equality. Every override
must agree with the base, even when all fields are supplied. All instances
share one declaration slot. Functions taking instantiated records use the
[16-word argument limit](capacity.md). A declaration such as `fn copy<T>`
fails with `generic functions are unsupported`. Use concrete substitutions
in function signatures. Both arms of a [typed result](#typed-results)
accept records instantiated with `u64`, `bool` or `bytes`. Signed, narrow
and ranged type arguments, nested options, records as type arguments and
generic records in enum variants are unsupported.

### Enums

Declare an enum before the functions in its file. Give it one to eight
distinct variants. Enum and variant names start with an uppercase ASCII
letter. A variant can be a bare tag or carry one `u64`, `bool`, `bytes`,
`slice` or previously declared non-generic record of up to seven words.
Omit parentheses on a bare tag in declarations, expressions and patterns.
Use a record for checked field bounds. A variant cannot directly carry
a result or another enum.

```oil
record Sample(total: u64, count: u64[1..=8]);
enum Reading { Data(Sample), Cached(u64), Missing }

export fn average(total: u64, ready: bool) -> u64 {
    let reading = if ready {
        Reading.Data(Sample(total, 2))
    } else {
        Reading.Cached(0)
    };
    resolve(reading)
}

fn resolve(reading: Reading) -> u64 {
    match reading {
        Reading.Data(s) if s.total >= s.count { s.total / s.count }
        Reading.Cached(value) { value }
        _ { 0 }
    }
}
```

Qualify constructors and named patterns with the enum name and `.` or `::`.
In both modes, `match` evaluates its subject once. Arms for different variants can be
interleaved. Only guards for the selected variant run, in source order,
stopping at the first true guard or unconditional arm.

A final `_ { ... }` handles every variant still missing an unconditional
arm. In the example, it handles both `Missing` and `Data` with a total
below the count. The wildcard binds no payload, takes no guard and can
be the only arm. It is an error after complete unconditional coverage.
Without a wildcard each variant needs its own unconditional arm, even
after `if true`. Matches on `result` and `option` require both named arms.

An arm's payload binding is local to its guard and body. A direct guard
such as `if n != 0` proves that `n` is a safe divisor in that body.
Later arms inherit no proof from a failed guard. All bodies must produce
the same type and contribute to the merged bounds. The compiler checks
the required effects of every guard and body, including skipped ones.
See the [evaluation trace](../../tests/match-guards/pass/order.oil).
Only named enum patterns can take guards.

Enums work in unexported signatures, bindings, branches and folds. Types
with identical variants but different names stay distinct. Use `match`
to inspect an enum. Field projection, whole-value equality and exported
enum signatures are unsupported. The [mixed example](../../tests/variants/pass/mixed.oil)
uses a dynamic fold count and runs with `--runtime`.

### Generic enums

Declare one to four uppercase parameters. Each parameter must appear
as a whole variant payload. An argument can be `u64`, `bool`, `bytes`,
`slice` or a non-generic record of up to seven words.

```oil
enum Reply<T> { Value(T), Missing }

fn read(online: bool) -> Reply<u64> {
    if online { Reply.Value(42) } else { Reply.Missing }
}

fn main() -> unit needs { stdout } {
    match read(true) {
        Reply.Value(n) { print(n) }
        Reply.Missing { print("offline") }
    }
}
```

A return type, local annotation, function argument, typed result, fold
accumulator or earlier branch can select the instance. A single payload
can infer one argument, as in `Reply.Value(false)`. Specify all arguments
when inference cannot determine the instance, as in `Reply<bytes>::Missing`.
Patterns use the subject's instance and any explicit arguments must
agree with it.

Each declaration and each distinct ordered enum instance consumes one
of the 256 nominal table entries. Repeated uses share one entry.
The [layout example](../../tests/native-enums/pass/layout.oil) combines
record payloads, bare tags and differently typed result arms.

### Scalar options

Both modes support `option<u64>`, `option<bool>` and `option<bytes>` in
unexported signatures, local bindings, record fields, [arrays](#fixed-arrays)
and folds. Use `some(value)` for a present value and bare `none` for absence.
The [byte search](../../tests/option/pass/find.oil)
keeps the first match, including offset zero.

```oil
fn first(input: bytes) -> option<u64> {
    if len(input) == 0 { none } else { some(byte_or(input, 0, 0)) }
}

export fn first_or(input: bytes, fallback: u64) -> u64 {
    match first(input) {
        some(n) { n }
        none { fallback }
    }
}
```

`some` infers its type from its argument. For `none`, the compiler needs
an option type from the return signature, a call parameter, a record field,
an earlier array element, a [typed `ok`](#typed-results) or an annotated
local such as `let flag: option<bool> = none;`. That type
flows through parentheses, `if` branches, match arms and fold initializers.
Only a [generic option field](#generic-records) can defer the payload type
of `none` to another branch. A fold body uses the accumulator's type.
The function names `some` and `none` are reserved. Bare references to
locals with these names still work.

A match evaluates the subject once and requires one arm of each kind, in
either order. Only `some` binds a payload. Both arms must yield the same
type. A direct `some(n)` preserves the checked integer bounds through a
local binding. Parameters, calls, folds and field projections allow the
full u64 range.

Options use an i32 tag (0 for `some`, 1 for `none`) and an i64 payload,
zeroed for `none`. This keeps all 64 bits and distinguishes `some(0)`,
`some(false)` and `some("")` from absence. Options and results are distinct
types. Use an [explicit match](../../tests/option/pass/mixed.oil) to convert
between them. `try` and deferred handlers require results. A non-generic
record with option fields can be an enum or result payload. An option can
be the success value of a result with a `u64` error. Direct option payloads
in another option, an enum or a result's error arm are unsupported.
Exported signatures exclude options even with `--wide-results`.

### Typed results

In both modes, each side of `result<Success, Error>` can be `u64`, `bool`,
`bytes`, `slice`, a record or an enum. A record containing an array can
occupy up to fifteen payload words. Other payloads can use up to seven
words, including an enum's tag. This leaves room for six record words inside
an enum carried by a result. The [nested example](../../tests/record-options/pass/nested.oil)
uses all six for three options and forwards both result arms through `try`.
An [array](#fixed-arrays) or a [scalar option](#scalar-options) can also
be the success type when the error type is exactly `u64`. The array
length, element type and any option payload type must match.
These pairs work in unexported signatures, local bindings, branches and
folds. The checker compares both types even
when only one variant is constructed. The short spelling `result` means
`result<u64, u64>`.

An annotated local, a parameter at a call site or a function's return type
supplies the pair for `ok` and `err`. This context flows through parentheses,
`if` branches, `match` arms and fold initializers. A fold body takes its
context from its accumulator. Without a pair, constructors expect a u64.
For example, write `let flag: result<bool, bytes> = ok(true);`. An inferred
local initialized by a call keeps the helper's full return type.

The result type below supplies the element type inside `ok`. The record
uses seven words and the result uses eight. A lookup can then fail
independently of loading the route.

```oil
record Route<T>(id: u64, stops: [option<T>; 3]);

fn load(id: u64) -> result<Route<u64>, u64> {
    if id == 0 { err(40) } else {
        ok(Route(stops: [none, some(0), some(id)], id: id))
    }
}

export fn stop(id: u64, i: u64) -> result {
    let r = try load(id);
    let item = try array_get(r.stops, i);
    match item { some(n) { ok(n) } none { err(41) } }
}
```

`stop(7, 0)` returns `err(41)` for an empty slot. `stop(7, 1)` returns
`ok(0)`. An invalid index such as 3 returns `err(3)`, while a missing
route returns `err(40)` before any lookup. Read a fixed position with
`r.stops[0]` or update a copy with
`Route(stops: array_with(r.stops, 0, some(9)), ..r)`.

Use `result<option<u64>, u64>`, `result<option<bool>, u64>` or
`result<option<bytes>, u64>` to distinguish a missing value from a failure.
For example, an empty input has no flag. A leading byte of 0 or 1 supplies
a flag and any other byte reports an error.

```oil
fn flag(data: bytes) -> result<option<bool>, u64> {
    if len(data) == 0 { ok(none) } else {
        let b = byte_or(data, 0, 0);
        if b > 1 { err(22) } else { ok(some(b == 1)) }
    }
}

export fn enabled(data: bytes) -> result {
    let value = try flag(data);
    match value { some(b) { ok(if b { 1 } else { 0 }) } none { ok(2) } }
}
```

`try` forwards `err(22)` and binds the whole option on success. Here
`some(false)` returns `ok(0)` and `none` returns `ok(2)`. The inner tag
and value count as two [argument words](capacity.md).

The [portable example](../../tests/portable/typed.oil) propagates a
`bytes` error while changing success from `bool` to `slice` to `u64`.
Views still alias the packed workspace, so writes after selection are
visible to the reader.

```oil
fn select(data: slice, flag: result<bool, bytes>) -> result<slice, bytes> {
    let right = try flag;
    ok(subslice(data, if right { 1 } else { 0 }, 1))
}
```

A `match` evaluates its subject once. Supply one `ok` and one `err` arm
in either order. Each arm binds its own payload locally. The two arms
must produce the same type, including both payload types for a result.

The [typed variant example](../../tests/variants/pass/typed.oil) forwards
an enum error through `try` while changing the success type. Borrowed
slices, nested results, `unit` and ranges such as `result<u64[1..=9], bool>`
are unsupported. The builtins `array_set`, `array_get` and `format` can return
typed results. Other fallible builtins use the numeric pair. Use `match`
to translate a numeric error into another type.

### Result ABI

For result parameters and returns, the host ABI accepts only
`result<u64, u64>` (also spelled `result`). The compiler rejects other pairs
in exported signatures, including with `--wide-results`. An exported function
can still use every supported pair internally.

Both modes represent enums and results with an i32 tag followed by one
i64 per word of the widest payload, padding shorter payloads with zeros.
Enums use one to seven payload words, including one zero word when every
variant is a bare tag. Results can reach fifteen when an
arm carries a record containing an array. Enum tags start
at zero in declaration order. Result tag 0 means `ok` and 1 means `err`.
Calls between Oil functions, including calls to exports, preserve all 64
bits of each word. Booleans and inner tags widen to i64 in the payload.
Bytes and slices retain their descriptors.
Calls and branches returning tagged values require a Wasm engine with
multi-value support. Tagged values use the Wasm stack and locals. The usual memory
requirements for bytes and workspace access still apply.

By default the host still passes and receives a single packed i64 per
`result`. Its low bit holds the tag. In JavaScript, recover the unsigned
payload with `BigInt.asUintN(64, word) >> 1n`. An exported result with
a payload above 9,223,372,036,854,775,807 **traps at the packed boundary**
with `WebAssembly.RuntimeError`. Both success and error payloads have this
limit. A host can also call an Oil function that matches the result and
returns a plain `u64`.

With **`--wide-results`**, each exported `result` parameter expands in place
to two arguments, tag then payload. Any nonzero input tag means error.
An exported `result` return becomes two Wasm values, received in JavaScript
as `[tag, payload]`. The export names and other parameter and return types
stay the same. For example, pass the maximum u64 through a fallible binding
using the output directory created above.

```sh
printf '%s\n' 'export fn pass(r:result)->result { let n=try r; ok(n) }' |
  "$out/oil-wasm" --wide-results > "$out/pass.wasm"
node --input-type=module - "$out/pass.wasm" <<'JS'
import { readFile } from "node:fs/promises";
const { instance } = await WebAssembly.instantiate(await readFile(process.argv[2]));
const [tag, payload] = instance.exports.pass(1, 18446744073709551615n);
console.log(tag, BigInt.asUintN(64, payload)); // 1 18446744073709551615n
JS
```

### Unsigned constants

Both modes accept [checked constants](../../tests/const/) before the
functions in each input. Constants can alternate with records and enums.
Supply dependencies as explicit files. Initializers and record field
bounds can refer to earlier constants. Function signatures and bodies can
refer to any constant in the build, including one from a later file.

```oil
const WORD: u64 = 4;
const HEADER: u64 = 2 * WORD;
const LIMIT: u64[HEADER..=1024] = 256 * WORD;
record Frame(length: u16[HEADER..=LIMIT]);

export fn payload(n: u64) -> u16[0..=LIMIT - HEADER] {
    if HEADER <= n {
        if n <= LIMIT { Frame(n).length - HEADER } else { 0 }
    } else { 0 }
}
```

Declare a constant as `u64`, optionally with an inclusive range. Its
initializer and both endpoints accept decimal integers, constants,
parentheses and the following operators in order of increasing precedence.
Each group associates left.

1. `|`
2. `^`
3. `&`
4. `+` and `-`
5. `*`, `/` and `%`

Every intermediate must fit in a u64. Division truncates. Zero divisors,
calls, local names and comparisons are errors, even in unused declarations.
Constants cannot shadow builtins or be shadowed by bindings. Field labels
and qualified variant names remain independent. Each read compiles to the
same instruction as the exact integer literal, even if the declared range
is wider. Constants use no Wasm functions, locals or runtime storage.

### Signed integers

Both modes accept `i8`, `i16`, `i32` and `i64` on unexported parameters and
returns, local bindings and record fields. Each value occupies one Wasm
i64 slot. The narrower annotations generate the same module as their
explicit inclusive intervals.

| Annotation | Equivalent interval |
| --- | --- |
| `i8` | `i64[-128..=127]` |
| `i16` | `i64[-32768..=32767]` |
| `i32` | `i64[-2147483648..=2147483647]` |

An explicit interval can further restrict any width. Each endpoint must
be a decimal literal with an optional minus sign. A call uses the declared
return interval, including the full range from `-9223372036854775808` to
`9223372036854775807` for plain `i64`. A local retains tighter bounds from
its initializer. A changing fold accumulator starts with the full range.

```oil
fn difference(a: i8, b: i8) -> i16 { a - b }

fn negate(x: i8[-127..=127]) -> i8 { -x }

fn adjust(x: i64[-500..=500], delta: i64[-20..=20]) -> i64[-520..=520] {
    x + delta
}

fn toward_zero(x: i64) -> i64 {
    if x < 0 { x + 1 } else { if x > 0 { x - 1 } else { 0 } }
}
```

The [temperature program](../../tests/signed-native/temperature.oil) runs
unchanged. A negative literal, even `-0`, is signed. A nonnegative decimal
defaults to `u64` unless a type annotation, parameter, field, return or
signed left operand supplies context. A bare decimal on the left can also
take its type from the right, as in `2 * x`. An unannotated `if` can infer
the sign of a bare decimal in either arm from the other arm. Give compound
expressions context before the first operation, as in `let n:i64 = 1 - 2;`.
Unsigned bindings, constants and computed values never convert implicitly.

The checker proves every intermediate fits `i64`, even with `--runtime`.
For example, negating `-128` produces `128`, so `negate` excludes that input
to keep its return value within `i8`. The [sample program](../../tests/signed-narrow/samples.oil)
uses guards to fit a sum into `i16` and update an `i32` field safely.
Negation must exclude the `i64` minimum. Division truncates toward zero and a
nonzero remainder has the dividend's sign. Both `/` and `%` must exclude
zero divisors and the minimum divided by `-1`. All six comparisons support
the [direct guard proofs](#checked-ranges-and-fallible-bindings) below.
One interval cannot represent a hole, so `d != 0` alone leaves an
unrestricted signed divisor unsafe.

Signed values cannot appear directly in exports, module constants,
option, result or enum payloads, unsigned builtins or loop limits.
Results and enums can carry a concrete record containing signed fields.
The [native integer rules](../../tests/signed-native/) describe the same
arithmetic and literal checks.

### Checked ranges and fallible bindings

Both modes accept `u8`, `u16` and `u32` on parameters, returns, typed
`let` bindings and record fields. These are short forms of
`u64[0..=255]`, `u64[0..=65535]` and `u64[0..=4294967295]`. Arithmetic
still uses a full unsigned word. For example, `fn sum(a:u8,b:u8)->u16{a+b}`
can return 510. Changing its return type to `u8` fails the range check.
The compiler rejects narrow types as direct result or option payloads.

An inclusive range such as `u8[1..=100]` can further restrict any unsigned
type. Both endpoints are [constant expressions](#unsigned-constants)
whose final values must fit the annotated width.
A single value is valid. The compiler checks the entire inferred interval
of every argument, return and initializer against its annotation. These
checks happen at compile time and keep the existing i64 representation.

When each unsigned operand has just one possible value, both modes infer
the exact result of `+`, `-`, `*`, `/`, `%`, `&`, `^` and `|`. For example,
`1 / (3 % 2)` has divisor one and can return `u8[1..=1]`. Operands can
also be calls with single-value return ranges. The generated code still
evaluates each operand once, left to right, and performs the operation.
Every intermediate must fit. With `x: u8[1..=3]`, the checker rejects
`1 / (x % 2)` because `x` can be two. Bounds for varying operands remain
conservative, particularly for bitwise operators.

```oil
export fn period(input: result) -> result {
    let hz = try input;
    if hz == 0 { err(1) } else {
        if hz > 100 { err(2) } else { ok(tick_ms(hz)) }
    }
}

fn tick_ms(hz: u64[1..=100]) -> u64[10..=1000] {
    1000 / hz
}
```

`let hz = try input;` evaluates the result once and binds the success
payload with its own type. Omit the binding's type annotation. Failure
skips the rest of the innermost block and yields the original tagged
error. That block must produce a result with exactly the same error type,
even when the block's type is inferred. In a fold, the next iteration
receives the error as its accumulator. Effects are checked even in code
skipped on failure. See the
[native example](../../tests/try/bindings.oil) for a deferred service,
an `if` arm and a fold.

Result constructors retain numeric bounds through locals, `match` and successful
`try` bindings. Result parameters, calls and folds allow the entire u64
range. A block containing `try` also allows the full range because an
earlier error can bypass its final expression. Guard arithmetic such as
`value + 1` against overflow or use `sat_add` or `wrap_add` as appropriate.

In `period`, the two guards prove that the argument to `tick_ms` lies
between 1 and 100. A direct comparison of a binding or its field with a
literal or named constant works in either order. It narrows each `if` arm,
the selected body of a guarded enum arm and the body of a runtime `while`.
The checker understands `<`, `<=`, `>`, `>=`, `==` and `!=`. It restores
the outer bounds on exit. Compound conditions and exclusions of an
interior value leave the enclosing interval unchanged.

For two unsigned bindings, `b > a` or `b >= a` proves that `b - a` fits
in the true arm. The false arm of `b <= a` or `b < a` gives the same
guarantee. Reversing the operands and the comparison sign also works.

```oil
fn share(a:u64,b:u64) -> u64 {
    if a <= b { 0 } else { 42 / (a - b) }
}
```

In the example the `else` arm proves `a > b`, so `a - b` is at least one.
The same lower bound holds in the true arm of `if a > b`. This permits
division, remainder and `a - b - 1`. Under `a >= b`, the difference can
be zero. A strict comparison also permits `a - 1 - b`, which can be zero
even when `a > b`.

The positive bound requires a direct subtraction of the two immutable
bindings compared by an active `if`. It survives nested blocks and ends
with the arm. A copy or a later binding with the same name gets no such
proof. A loop index, a fold accumulator, a `while` condition or an enum
arm guard can prove a subtraction safe without giving it a positive bound.

An annotated local keeps any tighter bounds from its initializer. Calls
to a function with a restricted return type use its declared interval.
Plain `u64` returns retain Wasm's inferred bounds. Exported functions
and deferred handlers require unrestricted parameters. Writing the
full interval explicitly is equivalent to plain `u64`.

## Deferred effects

`defer(handler, input)` captures a u64 input immediately. Each handler
returns the same `result<u64, E>` and takes the same one or two services
in order. Services can be `bool`, `bytes` or `u64`. The initial handler
takes the captured input as its first parameter. On success,
`and_then(plan, next)` passes the u64 payload to `next`. On failure,
`recover(plan, fallback)` passes the exact error type `E` to `fallback`.
Skipped steps preserve the tag and every payload word.

`run(plan, service)` or `run(plan, first, second)` evaluates each service
once in written order, checks the union of the required capabilities at
compile time and returns the final result. The [lookup example](../../tests/typed-effects/lookup.oil)
recovers one variant of an enum error. Plans are local, statically resolved
and limited to 32 steps, with up to 4,096 plan expressions per module.
Handlers can be declared before or after their use. Handler references
participate in cycle detection.

## Runtime checks and Crude integration

Pass `--runtime` before the source paths to compile applications with
workspace indices and ranges that depend on runtime state. This raises the source limit
to 256 KiB, the function limit to 1,024 and the per-range limit to
16,777,216. Unresolved memory accesses and range counts receive unsigned
64-bit bounds checks before narrowing. Violations trap synchronously
with a `WebAssembly.RuntimeError`. The default compiler still requires
proofs of these bounds at compile time. Neither mode provides a total
execution budget. Arithmetic and capability checks remain mandatory.
See the [capacity guide](capacity.md) for exact compiler limits and tests.

`while condition { ... }` is available in `--runtime` mode only. The
condition must be boolean and is evaluated on every visit, including
the first. The body returns unit and executes on a Wasm loop back edge
without growing the call stack. Long or infinite loops can block the host.

This mode also enables `fault(message, offset)` requiring `native`, which
traps without exporting the diagnostic, and `write_cells(start, count)`
requiring `native, stdout`. The latter checks the entire workspace range
and a maximum count of 4,096 before sending the low byte of each cell to
`oil.emit_byte`. It returns zero. Include the output callback when
instantiating a module that uses output even in a private helper.

### Text from events

`bytes_from_cells(start, length)` and `bytes_remaining()` require
`--runtime` and `native`. The first copies cells containing values
1 through 255, preserving earlier strings when work cells change.
It consumes length plus one bytes, including a NUL terminator, from an
8 MiB arena per instance. The second returns the unused byte count.
Check `length < bytes_remaining()` before allocating. An invalid range,
a zero or non-byte cell, or insufficient capacity traps. A failed copy
does not advance the arena cursor. Use the checked workspace for binary
data. The host retains write access to exported memory, so it must leave
the snapshot arena after the workspace and optional pixels intact.

Use `bytes_to_cells(text, start, capacity)` with `--runtime` and `native`
to copy a literal or snapshot back to mutable cells. The call writes one
unsigned byte per cell without a terminator and returns `ok(length)`.
It returns `err(22)` for an invalid destination span or `err(27)` when
the text exceeds capacity. Both errors leave the destination intact.
This direction uses no snapshot space.

### Format a snapshot

With `--runtime`, `format(start, capacity, f"...")` returns
`result<bytes,u64>` and needs `native, stdout`. Reserve `capacity`
workspace cells at `start`, one per byte. The call evaluates both
arguments and then the fields once, from left to right. A field can
use `{try expression}` to unwrap a result with a `u64` error. An error
skips later fields and returns the full error without committing text.

```oil
fn ticket(route: bytes, n: u64) -> result<bytes, u64> needs { native, stdout } {
    let name = try format(100, 32, f"{route} #{n}");
    format(100, 34, f"[{name}]")
}
```

The compiler emits a length check before writing any cell. A successful
call commits the text and copies it to the [snapshot arena](#text-from-events).
The copy consumes the byte count plus one, and remains valid when the
next call reuses those cells. Formatting alone needs no `oil.emit_byte`
import. Calls inside the fields can produce their own output. Wasm has
no explicit `capture_begin` or `capture_end` operation.

| Error | Effect |
| --- | --- |
| 22 | The destination is invalid. No cells change. |
| 27 | The complete text exceeds capacity. No prefix is stored. |
| 28 | The text reached the cells but the arena has insufficient space for the copy. |

The [manifest example](../../tools/osyntax/manifest.oil) runs directly
with `--runtime`.

### Verify Crude

To verify a real UI built from [Crude](https://github.com/nearbycoder/crude),
supply a separate checkout. The [optional fixture](verify-crude.sh)
compiles the unmodified Button sources, checks that `button_dispatch`
preserves an error carrying the maximum u64 and compares all 182,528 RGB
cells with a native Oil executable. When `src/hd_font.oil` is available,
both modes also compare 95 full-width glyph hashes and a failed lookup
with native output. All generated drivers and outputs use a temporary directory.

```sh
CRUDE_ROOT=/absolute/path/to/crude ./verify.sh
```

To compare the [whole gallery](verify-gallery.mjs), set
`CRUDE_GALLERY=1`. This defaults to a sibling `crude` checkout.
The verifier reads the scene manifest and each replay file, then
checks both the initial and replayed RGB buffers and accessibility
trees against native Oil. Each scene compiles to its own module.
When a guest emulator is configured, the Wasm binaries from both
generator architectures must also match byte for byte.

Scenes listed in the optional `examples/highres.txt` use a 992 × 736
surface and load `src/hd_font.oil` and `src/hd.oil` before the scene.
Other scenes use 496 × 368. Checkouts without this manifest keep the
original dimensions for every scene. Duplicate names or unknown
high-resolution scenes fail verification.

The native test program contains the fixture's calls. The Wasm driver
receives events **after compilation**, one per call to `main()` in the
same instance. It reserves the last 258 workspace cells for a command,
an argument and up to 256 input bytes. The test host clears the input
after each event. The grapheme and rich text editors also exercise
a paste containing a combining accent, a variation selector and an
emoji sequence joined by a zero-width joiner. The tests compare the
resulting pixels and tree again after this paste.

This convention belongs to the [gallery harness](verify-gallery.mjs).
Applications can define their own workspace layouts.

```sh
CRUDE_GALLERY=1 ./verify.sh
```

## Host output

Use `write(value)` or `print(value)` with `needs { stdout }`. They
accept bytes or a signed or unsigned integer in decimal. Only `print` appends
a line feed. The [example](output.oil) runs unchanged as native Oil.
The signed writer emits a minus sign when needed and passes the magnitude
to the shared unsigned decimal writer, including for the minimum `i64`.
These internal functions do not count against the source function limit.

```sh
"$out/oil-wasm" output.oil -o "$out/output.wasm"
```

Calling `emit_byte(n)` requires `needs { native, stdout }`. It writes
the low eight bits of n and returns zero. All three calls share a function
import, `oil.emit_byte`, taking an i32 and returning nothing. Declaring
`stdout` alone does not add the import. Output is synchronous. The host
must supply the callback and handle its own output errors.

With `--runtime`, `packed_write(start, count)` requires `native, stdout`
and sends each byte of a packed workspace span, including embedded zeros.
It returns `ok(count)` or `err(22)` for an invalid range. Validation
precedes all output. An empty span at 33,554,432 is valid. Each callback
is synchronous and can observe or modify exported memory. A thrown host
exception propagates and may leave partial output.

The [binary event example](event.oil) checks an incoming packet, finds
the header terminator and emits the two payload bytes 0 and 255.

```sh
"$out/oil-wasm" --runtime event.oil -o "$out/event.wasm"
```

```js
const output = [];
const { instance } = await WebAssembly.instantiate(bytes, {
  oil: { emit_byte: byte => output.push(byte) }
});
instance.exports.main();
console.log(Uint8Array.from(output));
```

### Interpolated output

Both modes accept `print(f"stop {i} has {n} riders")` and
`write(f"[{value}]")`. Each field accepts a single expression producing
`bytes`, `u64` or `i64`. Use a conditional to display a boolean. Double
literal braces as `{{` or `}}`. Normal string escapes still apply.

The fields run once in source order before the first part of the
message is printed. Only `print` adds a newline. The
[message example](../../tests/native-interpolation/messages.oil) includes
calls with output, nested expressions and both integer extremes. Use
[`format`](#format-a-snapshot) to keep the text as a value.

## Checked workspace

An effectful `fn main() -> unit needs { native }` may use `cell`, `put_cell`,
`cell_i64`, `put_cell_i64`,
`packed_get`, `packed_set`, `packed_word`, `packed_put_word` and `packed_copy`.
Other helpers must declare
the same capability before using them or calling another function
that requires it. The compiler rejects `export fn` with effects.

The first workspace access in the source reserves 32 MiB of zeroed
linear memory at byte offset 131,072. Cell 0 aliases packed bytes 0
through 7 in little-endian order. The host can access the same memory
using `new DataView(instance.exports.memory.buffer, 131072)`. Cell indices
must be proved below 4,194,304, packed offsets below 33,554,432 and
unaligned words must fit in full. The checker rejects unbounded indices
and values above 255 for byte stores. Mask or clamp external inputs
before indexing. State persists between calls to `main()`.

Use `cell_i64(i)` for a signed coordinate and `put_cell_i64(i, value)`
to store and return an `i64`. The [quarter turn](https://nearbycoder.github.io/oil/lab/?example=turn)
uses these calls. They use the same unsigned indices, loads and stores as
`cell` and `put_cell`. Standalone mode needs a proven in-range index.
With `--runtime`, a dynamic index is checked at full width before conversion
to a Wasm address. An invalid index traps before touching the slot.

To exchange coordinates with JavaScript, pass signed `BigInt` values and
select little-endian byte order. This example runs
[`turn`](../../tests/signed-native/coordinates.oil) inside `main`,
which initializes cells 0 and 1 before rotating the point.

```js
const cells = new DataView(instance.exports.memory.buffer, 131072);
instance.exports.main();
console.log(cells.getBigInt64(0, true), cells.getBigInt64(8, true)); // -7n -12n
cells.setBigInt64(0, -18n, true); // A following cell_i64(0) reads -18.
```

`packed_put_word(offset, value)` stores and returns a little-endian u64 at
any byte offset through 33,554,424. `packed_copy(dest, start, count)`
returns the count of bytes copied. Overlap works in either direction.
An empty span may start one byte past the workspace. Both spans must
fit in full before the first write. Default mode requires provable ranges.
With `--runtime`, unresolved ranges trap on failure before any mutation.

### Searching packed events

Each search takes `(start, count, pattern)`, requires `native` and returns
the first absolute matching byte offset or `start + count` if none matches.
The compiler checks the entire span and the pattern width before a scan,
including when the count is zero. Unproved bounds require `--runtime`.

| Function | Pattern |
| --- | --- |
| `packed_find` | One byte, 0 through 255 |
| `packed_find2` | Either byte of a 16-bit pattern |
| `packed_find_special` | Either pattern byte, a byte below 32 or a byte at least 128 |
| `packed_find_pair` | Both bytes consecutively, low byte first |

For adjacent pairs, count measures candidate positions. Nonempty searches
need one additional byte in the workspace. For example,
`packed_find_pair(100, 9, 2573)` looks for CRLF in ten bytes at offset 100.

`packed_count(start, count, byte)` counts all matching bytes in a valid
span, including spans larger than 64 bytes. `packed_mask(start, count, byte)`
and `packed_pair_mask(start, count, pair)` return a u64 with bit i set for
a match at `start + i`. They accept at most 64 candidates. Adjacent matches
can overlap. The same span, pattern and capability checks apply to these
operations. A mask with a proved maximum width of eight fits in one byte.

### Checked slices

The [native packet example](../../slices.oil) runs unchanged in either
mode. A `slice` is an opaque view into the packed workspace. A function
can pass, return or fold a slice internally. Exported function signatures
cannot carry slices. Creating views and inspecting their length or
validity are pure and do not allocate memory.

* `packed_slice(start, length)` addresses bytes in the workspace. The
  compiler rejects ranges proved impossible. Other invalid ranges yield
  an invalid view, including when the arguments would overflow if added.
* `subslice(view, offset, length)` must fit the parent. An invalid parent
  always produces an invalid child. Empty views at the end are valid.
* `slice_valid(view)` distinguishes an invalid view from an empty one.
  `slice_len(view)` returns zero for either.
* `slice_get(view, index)` and `slice_put(view, index, byte)` require
  `native` and return `ok(byte)` on success. A write is visible through
  overlapping views. Both operations return `err(22)` for an invalid view
  or `err(34)` for an out-of-range index or byte without accessing memory.

These operations handle dynamic bounds through validity and result
checks in both modes. Direct workspace access still requires proof in
default mode.

## Drip game model

[Drip](drip.oil) uses a deterministic falling drop, three lives, bounded
motion, increasing speed and a 112-position spawn cycle. Cell 0 holds
the input bits. Use 1 for left, 2 for right, 4 for restart and 8 for pause.
Cells 1 through 8 expose the tick, catcher x, drop x and y, score, lives,
spawn counter and phase. Phase 0 initializes on the next step, phase 1 is
playing and phase 2 stays frozen until restart. The verifier compares all
eight fields to the native Oil program for 240 ticks.

[The renderer](drip-view.oil) paints a 128 by 96 RGBA scene entirely
in Oil. The verifier compares three complete frames with the native
executable byte for byte. Build the [frame entry point](drip-main.oil)
and call `main()` once per simulation step.

```sh
"$out/oil-wasm" drip.oil drip-view.oil drip-main.oil -o "$out/drip.wasm"
```

```js
const { main, memory } = instance.exports;
const input = new DataView(memory.buffer, 131072);
const pixels = new Uint8ClampedArray(memory.buffer, 33685504, 128 * 96 * 4);
input.setBigUint64(0, 2n, true); // move right
main();
context.putImageData(new ImageData(pixels, 128, 96), 0, 0);
```

### Play offline

Package the generated module and [browser host](drip.template.html)
into one local HTML file. The [packer](drip-page.oil) accepts a Wasm file
and template of at most 64 KiB each and writes only to a fresh path.

```sh
../../seeds/oil-linux-x64 build drip-page.oil -o "$out/pack"
"$out/pack" "$out/drip.wasm" drip.template.html "$out/drip.html"
```

Open the generated page in a browser. Use the left and right arrow keys
or hold the touch controls to catch the falling drops. Space starts and
pauses the game. The browser schedules ticks, forwards inputs, copies
the frame to a canvas and displays the score. All gameplay and scene
rendering run inside the embedded Wasm module. The page makes no
network requests.

## Packed pixels

`pixel_load` and `pixel_store` also require `native`. They reserve a separate
64 MiB pixel region after the 32 MiB workspace. Inspect it with
`new DataView(instance.exports.memory.buffer, 33685504)`. Each pixel is
an unsigned 32-bit little-endian word. Prove the index is below 16,777,216
and the value fits 32 bits. The pure `pixel_capacity()` returns 16,777,216
without requiring or allocating memory.

## Byte strings

`bytes` literals are UTF-8 source bytes. The compiler accepts `\n`, `\r`,
`\t`, `\\` and `\"` escapes. `len(data)` counts bytes. `byte_or(data, i, fallback)`
returns the byte at i or the supplied u64 for any out-of-range index.
`equal(a, b)` compares the length and each byte, including embedded zeros
in host input. Any exported
function that takes or returns bytes also makes the first two pages
of the `memory` export available. A span is an i64 with length in the high 32 bits
and byte offset in the low 32 bits.

```js
const data = new TextEncoder().encode("Oil");
new Uint8Array(instance.exports.memory.buffer).set(data, 0);
const span = BigInt(data.length) << 32n;
// Pass span to an exported Oil function accepting bytes.
```

Stage input at offsets 0 through 65,535. Keep the next page intact for
the module's literals. The embedding host has write access to the entire
buffer. Any range of at most 65,536 bytes inside those two pages is valid,
including a literal returned from another function. An incoming span
outside those bounds becomes the empty span at offset zero, unless it
is a span of up to 4,194,304 bytes inside the allocated snapshot prefix. A module
that uses bytes only internally keeps the memory private.

## Compile the Oil standard library

The [ASCII](../../lib/ascii.oil), [number parser](../../lib/parse.oil)
and [hex formatter](../../lib/hex.oil) modules run directly as Wasm.
The portable parser sets its own 63-bit limit even with `--wide-results`.

```sh
"$out/oil-wasm" ../../lib/ascii.oil ../../lib/parse.oil ../../lib/hex.oil -o "$out/lib.wasm"
node --input-type=module - "$out/lib.wasm" <<'JS'
import { readFile } from "node:fs/promises";
const { instance } = await WebAssembly.instantiate(await readFile(process.argv[2]));
const api = instance.exports;
const data = new TextEncoder().encode("7fffffffffffffff");
new Uint8Array(api.memory.buffer).set(data);
const result = BigInt.asUintN(64, api.parse_hex(BigInt(data.length) << 32n));
console.log(result & 1n ? "error" : "ok", result >> 1n);
JS
```

## Verification

Run `./verify.sh` with Bash, Node and Python 3. An optional directory
argument selects staged compilers in place of `bootstrap/seeds`.
On x64, set `QEMU_AARCH64` to the
path of an ARM64 user-mode emulator for cross-seed checks. On ARM64,
set `QEMU_X86_64` for the reverse. The suite compares both builds of
each generator, checks emitted bytes and diagnostics across both CPUs,
validates modules with the host WebAssembly engine, and compares exported
calls with the same functions compiled to a native Oil executable.
If a heavily loaded machine times out during emulated compilation, set
`OIL_WASM_GUEST_TIMEOUT_MS=60000` for the compiler comparison. This
changes the per-process timeout for the emulated compiler only. The
default is 15,000 ms and the maximum is 120,000 ms.
It also covers [both result ABIs](verify-wide.mjs),
[scalar options and shared native fixtures](verify-options.mjs),
[option successes, concrete record equivalents and full-width errors](verify-option-results.mjs),
[all 16 scalar result pairs and shared rejection cases](verify-typed.mjs),
[record layouts, labeled arguments, updates and evaluation order](verify-records.mjs),
[fixed array calls, projections, checked reads, updates and limits](verify-arrays.mjs),
[option arrays, contextual absence and helper visibility](verify-option-arrays.mjs),
[all 79 layouts with option fields, projection slots and tagged payloads](verify-record-options.mjs),
[array fields, cross-file results and copies of one to sixteen words](verify-record-arrays.mjs),
[generic record substitutions, inference and layout](verify-generics.mjs),
[enum matches, nominal results and typed recovery](verify-enums.mjs),
[bare tags and all 256 ordered enum substitutions](verify-generic-enums.mjs),
[guard order, fallbacks and payload bindings](verify-guards.mjs),
[final wildcards and native diagnostic locations](verify-wildcards.mjs),
[constant evaluation, literal-equivalent code and diagnostics](verify-const.mjs),
[range proofs](verify-ranges.mjs), [try bindings](verify-try.mjs),
[loop control and the native loop fixtures](verify-loop-control.mjs),
[collection loops and borrowed slice writes](verify-iteration.mjs),
[interpolated output and format commits](verify-interpolation.mjs),
[multi-file diagnostics](verify-modules.mjs),
[file-private calls, handler lookup and split declarations](verify-private.mjs),
[forward calls and cycles](verify-forward.mjs), signed LEB128 boundaries,
long names and sections, scope, type and arithmetic errors, resource limits
and file creation.

The [generic record tests](verify-generics.mjs) run the native
[box](../../tests/generic-options/pass/box.oil) and
[inference](../../tests/generic-options/pass/inference.oil) examples
unchanged. The [fixture generator](prepare-generics.py) checks all 256
ordered scalar and 81 optional substitutions in the final declaration
slot against native Oil. Both modes compare module bytes with the rebuilt
Wasm compiler and compare all 16 four-field `u64` and `bool` layouts with
concrete records. The original native generic option matrix uses 66,401
source bytes and runs only in runtime mode. Its module matches the
81 concrete declarations byte for byte, including updates with 64 live slots.

The shared [record](../../tests/generic-records/) and
[option field](../../tests/generic-options/) cases compare messages and
byte offsets. Three projections have different offsets. Wasm rejects
generic functions and borrow syntax earlier. One unused result parameter
is accepted because Wasm has no `--must-use`.

The [record array tests](verify-record-arrays.mjs) compare generic and
concrete layouts byte for byte. They check every element after a copy
and both result arms through fifteen words, including full-width errors
across separate source files. The [encoding tests](verify-encoding.mjs)
read the actual Wasm parameter and return types on both sides of the
eight-word boundary.

The [array tests](verify-arrays.mjs) share the [native fixtures](../../tests/native-arrays/).
They compare all 36 positions with known values and equivalent positional
records, including byte-for-byte module checks. The native window example
runs unchanged on Linux. Wasm uses a direct call to its sole callback.
Of the 70 native rejection cases, 67 have matching messages and byte
offsets. Wasm rejects generic functions and borrow syntax earlier and
accepts an unused result binding that native `--must-use` rejects.

The [native update fixtures](../../tests/array-with/) check every word
of the original and the copy for all 36 positions. Literal and computed
indexes produce identical Wasm modules. The tests also cover nested
updates with all 64 slots live, evaluation order and file-private names.
Wasm calls the single callback in the copy example directly and receives
the private helper and caller as separate inputs. Both modes run 1,100,000
updates in nested folds. Runtime mode also runs the original single fold.
Of the 54 native rejection cases, 52 match the message and byte offset.
The other two exercise borrow syntax and unused results as above.

For `array_get` and `array_set`, the [fixture generator](prepare-arrays.py) runs the
[oarray](../../tools/oarray/) lowering with the native seed. Both Wasm
modes and the rebuilt Wasm compiler compile the original source directly.
The tests compare all 36 read positions and all 28 checked updates,
including every word of the copy, original and alias. They check misses
at each length, indices with high bits set through the maximum `u64`,
and the order of effects on success and failure.

The same comparison covers all 30 positions in the 12 option array
types, including fixed updates at every position and 18 checked updates.
The [option array tests](verify-option-arrays.mjs) also check inferred
types, calls at the 64-slot limit and diagnostics from the rebuilt compiler.

The [range tests](verify-ranges.mjs) use the [rebuilt native compiler](../../oil.oil)
for the [strict difference cases](../../tests/order-ranges/). Both Wasm
modes compare division, remainder and decrement results across eight guard
spellings and 36 pairs of unsigned endpoints. They also check overlapping
and touching ranges, nested guards and the locations of rejected operations.

The [constant tests](verify-const.mjs) use the [native arithmetic
oracle](../../tests/constant-folding/) to check all 468 exact unsigned
returns on operands from 0 to 7, the 44 invalid pairs, varying operands
and the order of calls with effects. They compare module bytes with
literal versions that retain the runtime operations. The
[fixture generator](prepare-folding.py) supplies imports as explicit
files. Standalone mode runs the 937-function program in four batches.
Only `--runtime` fits the whole program, the shared constant graph and the
deep dependency chain. The native flat sum exceeds both source limits.
The tests check that rejection and run sums of 32,741 and 131,045 additions
that fill the respective 64 KiB and 256 KiB buffers.

Both modes check all 280 native rejection cases. Oversized sources fail
at the Wasm byte limit before parsing. Wasm reports subtraction underflow
in function bodies as `possible subtraction underflow` and points to the
first digit of an overflowing decimal. Shifts (`<<`, `>>`) are unsupported.
In a function body the second character triggers `expected identifier`.

The [signed checks](verify-signed.mjs) share the native
[arithmetic](../../tests/signed-native/verify.py) and
[width](../../tests/signed-narrow/verify.py) cases. They compare decimal
output with Python and native Oil, check diagnostic messages and locations,
and compare module bytes with explicit `i64` intervals and with the
[rebuilt Wasm compiler](../../examples/wasm-compiler/). Wasm sends output
directly to the host in the native capture example. Standalone mode uses
`if` for single-iteration `while` loops and keeps only the called row from
each 513-function fixture. Runtime mode runs those fixtures in full.
Both modes test their own last parameter and return bounds.

The [WebAssembly binary format](https://www.w3.org/TR/wasm-core/#binary-format)
defines the sections and integer encodings used by this generator.
