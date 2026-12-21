# Oil 0.4.2 reference language

Oil is an experimental systems programming language designed for coding
agents. This guide covers the **Rust reference compiler** (`target/release/oil`)
and the playground in [v0.4.2](releases/v0.4.2.md). The [native object
and header targets](native-objects.md), `export native fn` syntax and
[binary32 library](#binary32-arithmetic) are later additions in this
checkout. The [self-hosted lab](../site/lab/) and
[platform matrix](platform-bootstrap.md) describe the other compilers.

The reference profile supports concrete option fields and immutable
record updates. Use the [self-hosted guide](../bootstrap/README.md)
for signed arithmetic, fixed arrays, generic records and typed results.
For example, its [route program](../bootstrap/README.md#arrays-in-records-and-results)
returns a record containing four optional stops on either side of a
result. The Rust grammar lacks these array and generic type forms.
The [driver profiles](../bootstrap/agent/profile/) list the accepted
flags and limits. Both CLIs report `oil.check.v1` but differ in argument
order, diagnostic fields and exit status.

A project has a UTF-8 entry file and optional sibling imports. Names are ASCII identifiers, line comments start with `//`, function order is immaterial and recursive cycles are rejected. Use `oil fmt FILE` to write a formatted copy to stdout. The formatter preserves comments and literal spelling.

```oil
fn quotient(n: u64, d: u64[1..=100]) -> u64 {
    n / d
}

export fn price(total: u64, units: u64) -> u64 {
    if units > 0 && units <= 100 {
        quotient(total, units)
    } else {
        0
    }
}
```

The host can supply any 64-bit argument. The true branch narrows `units` to the range expected by `quotient`. Removing either bound rejects the call.

## Grammar

```ebnf
module   = { "use", name, ";" }, { constant | record | enum }, function, { function } ;
constant = "const", name, ":", "u64", [ bounds ], "=", constExpr, ";" ;
constExpr = number | name | "(", constExpr, ")"
          | constExpr, ( "+" | "-" | "*" | "/" | "%" | "&" | "^" | "|" ), constExpr ;
bounds   = "[", constExpr, "..=", constExpr, "]" ;
record   = "record", name, "(", params, ")", ";" ;
enum     = "enum", name, "{", variant, { ",", variant }, [ "," ], "}" ;
variant  = name, "(", ( "u64" | "bool" ), ")" ;
function = [ "export", [ "native" ] | "extern" | "private" ], "fn", name, "(", [ params ], ")", "->", type,
           [ "needs", "{", [ effects ], "}" ], ( block | ";" ) ;
params   = name, ":", type, { ",", name, ":", type }, [ "," ] ;
effects  = effect, { ",", effect }, [ "," ] ;
effect   = "args" | "stdin" | "stdout" | "fs" | "native" | "network" ;
type     = ( "u8" | "u16" | "u32" | "u64" ), [ bounds ]
         | "option", "<", ( "u64" | "bool" | "bytes" ), ">"
         | "bool" | "bytes" | "unit" | "json" | "entry" | "result"
         | "request" | "response" | name ;
block    = "{", { ( binding, expr | expr | jump ), ";" }, [ expr | jump ], "}" ;
binding  = "let", name, ( [ ":", type ], "=" | "=", "try" ) ;
jump     = "break" | "continue" ;
expr     = atom, [ ".", name ] | "!", expr | expr, op, expr ;
atom     = number | string | "true" | "false" | name | "(", expr, ")"
         | name, "(", [ expr, { ",", expr }, [ "," ] ], ")"
         | name, "(", name, ":", expr, { ",", name, ":", expr }, [ "," ], ")"
         | name, "(", { name, ":", expr, "," }, ".", ".", expr, [ "," ], ")"
         | name, ".", name, "(", expr, ")"
         | "if", expr, block, [ "else", block ]
         | "match", expr, "{", ( okArm, errArm | errArm, okArm ), "}"
         | "match", expr, "{", ( someArm, noneArm | noneArm, someArm ), "}"
         | "match", expr, "{", arm, { arm }, "}"
         | "with", name, "=", "read", "(", expr, ",", expr, ")", block
         | "while", expr, block
         | "for", name, [ ",", name ], "in", source, block
         | "fold", name, [ ",", name ], "in", source, "with", name, "=", expr, block ;
okArm    = "ok", "(", name, ")", block ;
errArm   = "err", "(", name, ")", block ;
someArm  = "some", "(", name, ")", block ;
noneArm  = "none", block ;
arm      = name, ".", name, "(", name, ")", [ "if", expr ], block | "_", block ;
source   = ( "lines" | "json_lines" | "walk" ), "(", ")"
         | ( "range" | "bytes" ), "(", expr, ")" ;
```

From lowest to highest precedence, binary operators group as `||`, `&&`, `== !=`, `< <= > >=`, `|`, `^`, `&`, `+ -`, `* / %`. Each group associates to the left. Prefix `!` binds tighter. Operands and call arguments evaluate left to right. Logical operators short-circuit. Only the selected branch executes. A `for` or `fold` evaluates its source once. A `fold` then evaluates its initial state once.

## Types and proof rules

- `u64` covers 0 through 18,446,744,073,709,551,615. Integer literals are decimal singleton intervals. A parameter or result can narrow the inclusive range. Assignment to a signature requires inclusion. Numeric branches join at the smallest interval containing both. Ordinary `let` bindings keep their inferred range.
- `u8`, `u16` and `u32` restrict the unsigned range to their width. Arithmetic still uses `u64`. For example, the sum of two `u8` arguments fits a `u16` return. Use `const LIMIT: u64 = 2 * 40;` before functions to name an endpoint such as `u8[1..=LIMIT]`. Initializers and endpoints can use earlier constants. Each intermediate must fit `u64`.
- `+`, `-` and `*` require every result in the inferred interval to fit. `/` and `%` require a positive lower bound on the divisor. Division truncates. Bitwise operations operate on unsigned values. The explicit `wrap_*` functions reduce modulo 2⁶⁴ and `sat_add` and `sat_sub` clamp. Saturation is a semantic choice that can lose data.
- Conditions require `bool`. Numeric and boolean equality are separate. Guards refine a variable compared with a literal. Negation, true conjunctions and false disjunctions propagate these facts. The checker can reject valid code when relationships between variables exceed its model.
- `bytes` is an immutable view. A string uses JSON escapes and yields UTF-8 bytes. `len` counts bytes. `at(x, i)` requires a proven index, such as `i < len(x)`, an index from `range(len(x))`, or an in-bounds index interval on a literal. `byte_or` handles the other cases with an explicit fallback.
- `unit` is the empty result. Nonfinal expressions must be bound or return unit. Function parameters, locals, iteration variables and state cannot shadow live bindings. An omitted `else` produces unit.
- `while condition { body }` tests a boolean before each iteration, so the body can run zero times. The body and the loop both return `unit`. The checker applies the condition's true-branch facts inside the body and checks effects in both parts, even when the condition is `false`. Write a semicolon after the loop if another expression follows. Bindings are immutable, so a pure condition that returns `true` will stay true. The checker does not prove termination.
- A `for` body returns unit. A `fold` body produces a new value of the accumulator type. A numerical accumulator widens to all of `u64` before the first iteration is checked, so facts about the initial value cannot leak into later iterations. Boolean, record, option and enum states also work. Only `range` and `bytes` folds can carry `option<bytes>`, including inside a record. Ranges exclude the upper limit. Byte iteration yields 0 through 255.

## Binary32 arithmetic

The [reference module](../lib/float32.oil) represents each IEEE 754
binary32 value by its 32 bits in a `u32`. Copy the module beside the
entry file and write `use float32;` at the top. Ordinary Oil arithmetic
operators still act on integers. The value `F32_ONE` encodes 1.0, while
the bit pattern `1` encodes the smallest positive subnormal.

For addition, subtraction, multiplication and division, call
`f32_native_add`, `f32_native_sub`, `f32_native_mul` and `f32_native_div`.
Each call rounds to nearest with ties to even. Arithmetic quiets the
first NaN operand and keeps its sign and payload. An invalid operation
without a NaN input produces `F32_NAN`. Compare with `f32_cmp`, which
treats the two zeros as equal and returns `F32_UNORDERED` for a NaN.

The evaluator, Wasm and reference CLI executable builds use integer
arithmetic for these functions. [Object builds](native-objects.md#ease-a-camera-move)
can use guarded scalar instructions. The [camera example](../lib/camera.oil)
checks that a host argument fits `u32` and uses `f32_is_finite` before
interpolating. The separate [self-hosted library](../bootstrap/lib/float32/)
includes integer conversion helpers for that profile.

## Loop control

`break` exits the nearest enclosing `for` or `while` body. `continue` skips the rest of the iteration. A `for` advances to the next item without evaluating the source again. A `while` tests its entire condition again. Both statements work inside `if` and `match` arms.

```oil
fn main() -> unit needs { stdout } {
    for i in range(10) {
        if i == 4 { break };
        if i % 2 == 0 { continue };
        print(i)
    }
}
```

This prints 1 and 3 on separate lines. Both statements have type `unit` and take no value. A semicolon is optional immediately before `}`. The checker still checks the rest of the block for types, bounds and effects. Calls such as `break()` and references to live bindings named `break` or `continue` keep their ordinary meaning.

Only a loop body is a target. A jump in a `while` condition or a `for` source must reach an enclosing loop body. A jump cannot cross a `fold`, including its source and initializer. A `for` or `while` inside a `fold` can still use both statements.

The checker reports `E025` for a missing target, a jump across a `fold` or a jump that would discard a saved operand. For example, `1 + if stop { break; 0 } else { 2 }` leaves the left operand pending. Move the test before the addition. Earlier call arguments, record fields and overrides also count as pending operands. Short-circuit operators `&&` and `||` allow jumps in either operand.

## Records, imports and results

`use math;` loads the sibling file `math.oil` in CLI file mode. Put imports first, then constant, record and enum declarations, then functions. Ordinary names are shared. A `private fn` is visible only in its source file and can share a name with another file's private helper. Cycles and symlink imports are rejected. Repeated imports contribute definitions once. Standard input, the playground and `serve` cannot load sibling files from disk. The [camera easing example](https://nearbycoder.github.io/oil/?example=easing#playground) supplies its own copy of `float32.oil`. `fmt` prints only the entry file. Use `fmt FILE --check` to verify its formatting without writing files.

`record Point(x: u64, y: u64);` declares a nominal, immutable type. Names begin with an uppercase letter. Specify at least one field, each an unsigned integer, boolean or scalar option. Construct with `Point(x: 3, y: 4)` or `Point(y: 4, x: 3)` and access a field with `p.x`. Arguments run once in written order. Without a base, name every field exactly once or use the positional form `Point(3, 4)`.

Use `Point(y: 7, ..p)` to make a new point with `y` set to 7 and `x` copied from `p`. The original `p` stays unchanged. Only record constructors accept a base introduced by `..`. Whitespace and line comments may separate the two dots. The base must have exactly the declared record type and must come last, with an optional trailing comma. Each override needs a distinct field label and must satisfy the field's type and bounds.

Overrides run once each in written order, then the base expression runs once. This holds even for `Point(y: f(), x: g(), ..origin())`, where every field is replaced. `Point(..p)` copies the entire point. A base can itself be an update, as in `Point(y: 7, ..Point(x: 5, ..p)).x`, which evaluates to 5.

The checker validates the field ranges at construction. An explicit `let n: u64[0..=9] = 3;` enforces a bound and keeps the more precise inferred value. Guards such as `if x >= y` can prove `x - y` safe.

Use `option<u64>`, `option<bool>` or `option<bytes>` for a value that
may be absent. A constructor such as `some(false)` gives its payload
type. Bare `none` takes its type from context, including a field
declaration or a local annotation. Match `some(value)` and `none`
once each in either order. A record with any option fields has an
eight-word limit. Count two per option even when absent and one for
each integer or boolean. The reference compiler allows wider records
when all fields are integers or booleans.

```oil
record Reading(value: option<u64>);

fn present(r: Reading) -> bool {
    match r.value { some(n) { true } none { false } }
}

fn test_zero() -> bool {
    let empty = Reading(none);
    let zero = Reading(value: some(0), ..empty);
    present(zero) && !present(empty)
}
```

A `result` contains `ok(value)` or `err(code)`, both carrying one u64. Match both once in either order. The two branches must agree on the result type. The unannotated binding `let n = try operation();` binds the success value or returns the same error from the enclosing block, skipping the remainder of that block. The block must produce a result.

```oil
fn total(s: bytes) -> result {
    let quantity = try parse_u64(s);
    checked_mul(quantity, 100)
}

fn test_total() -> bool {
    match total("12") {
        err(code) { false }
        ok(value) { value == 1200 }
    }
}
```

| Code | Meaning |
|---|---|
| 1 | Arithmetic overflow, underflow or decimal overflow |
| 2 | Zero divisor in `checked_div` |
| 3 | Empty or malformed unsigned decimal in `parse_u64` |
| 4 | Out-of-bounds index in `checked_at` |
| 5 | File I/O failure, invalid path or non-regular file |
| 6 | File too large for the limit or host view |
| 7 | File or HTTP buffer allocation failed |
| 8 | HTTP socket creation failed |
| 9 | HTTP listener setup failed, including a port already in use |
| 10 | HTTP event loop or signal setup failed |

The checked arithmetic operations are `checked_add`, `checked_sub`, `checked_mul` and `checked_div`. Functions may also define their own error numbers. Use `take` and `skip` for length-clamped subviews, and `equal`, `starts_with` or `ends_with` to compare bytes.

## Enums

In the reference compiler and self-hosted Linux seeds, an `enum` declares a nominal type with one or more named variants. Each value carries exactly one variant and its payload. For example, a reading can come from a switch or a level sensor.

```oil
enum Reading {
    Digital(bool),
    Analog(u64),
}

fn high(reading: Reading) -> bool {
    match reading {
        Reading.Analog(level) {
            level >= 512
        }
        Reading.Digital(on) {
            on
        }
    }
}

fn test_readings() -> bool {
    high(Reading.Digital(true)) && !high(Reading.Analog(511))
}
```

Start type and variant names with an uppercase letter. Variant names must be unique within their enum. Two enums with identical variants are distinct types. Qualify constructors and patterns with the type name. The word `enum` remains available as an identifier outside declarations.

The reference compiler accepts one `u64` or `bool` per variant. A `u64` payload preserves all 64 bits. The [self-hosted Linux seeds](../bootstrap/tests/variants/) also accept `bytes`, an ordinary `slice`, or a previously declared nongeneric record of up to seven words.

`match` evaluates the subject once. For the active variant, it tests
guards such as `Reading.Analog(n) if n >= 512` in source order and runs
only the first matching body. The payload is local to the guard and body
and cannot shadow a live name. Cover each variant with an unguarded
arm after its guards or use a final `_ { ... }` for remaining cases.
The wildcard takes no payload or guard. The checker verifies effects
in every arm and joins arm values as for `if`. Only enums allow guards
and a wildcard. The built-in `ok` and `err` patterns and `try` binding
apply only to `result`.

The reference compiler supports enum parameters and returns for internal functions in native and Wasm builds. The [self-hosted Linux seeds](../bootstrap/README.md#records-and-tagged-values) and the separate [Wasm generator](../bootstrap/targets/wasm/#enums) support up to eight variants. The signatures of `main`, `extern fn` and `export fn` cannot contain enums. The [complete example](../examples/variants.oil) passes numbers across the Wasm boundary and constructs a `Reading` in Oil. Run `oil eval examples/variants.oil decode 0 1` to see `Reading.Digital(true)`. The evaluator accepts only scalar and byte arguments on the command line.

## Effects and borrowed data

A function without `needs` is pure. The caller's declared set must include each callee's declared effects. Unused permissions are allowed. These declarations are checked statically and give no OS isolation.

| Operation | Requires | Semantics |
|---|---|---|
| `argc()`, `arg(i)` | args | Zero-based arguments exclude the executable name. Missing indices read as empty bytes. Use argc to distinguish an empty value. |
| `http_serve(port, handle)` | network plus handler effects | Bind IPv4 loopback and call a named `fn(request) -> response`. Handlers cannot declare `network`. Returns a result. See the [HTTP guide](http.md). |
| `with data = read(path, limit) { ok(len(data)) }` | fs | Read a regular file up to a byte limit. The body runs on success. It must return a numeric result, so its byte view cannot escape. Storage is freed on either result. |
| `file_size(entry)` | fs | Read the apparent byte size, including a directory’s own size when called on directories. |
| `lines()` | stdin | Split on LF, retain CR, preserve empty lines and an unterminated last record. Final LF does not create a phantom record. |
| `json_lines()` | stdin | Parse one complete JSON value per line using yyjson. Empty or invalid records terminate the CLI with status 2. |
| `walk()` | fs | Visit the current directory, including `.`, and physical descendants in directory order. Include hidden names. Do not follow symlinks. |
| `blocks512(entry)` | fs | Read allocated blocks per directory entry, including directories. Hard links count once per name. |
| `print(x)`, `write(x)` | stdout | Output decimal numbers, true/false or raw bytes. Only print appends LF. |

A second binding in `for line, number in lines()` or `fold line, number in lines()` is a one-based source line number. It counts every line including skipped and empty lines, saturating at the maximum u64. Other iterators take one binding. The pure predicates `directory` and `regular` inspect an entry’s kind.

After `break` in a `lines()` or `json_lines()` loop, the next input loop starts with the next unread line. Each `lines()` loop starts its own line count at one.

A line, entry, parsed value or derived view lives through its loop iteration. Reading stdin inside an active stdin iteration is rejected, including through helpers. Helpers can return views into arguments or static literals. Loops cannot carry a borrowed view into the next iteration. Oil has no user pointers, mutable globals, heap allocation syntax or garbage collector. The native host allocates storage for input, traversal and JSON. Records and traversal depth are limited by available resources.

`get` uses a byte key on a JSON object. Missing values and non-objects propagate a missing sentinel. `string_or` returns its fallback for missing or non-string data. `field` splits on a non-overlapping byte delimiter and returns empty bytes for missing fields or an empty delimiter. `decimal_or` defaults on empty, signed, fractional, overflowing or otherwise invalid input. See `oil describe` for the complete builtin list.

## Entry points and execution

- Native executable builds require a parameterless main returning unit (status 0) or a declared subrange of `u64[0..=255]`. Forward arguments with `oil run FILE -- ARGS`. The driver writes an executable only after Clang succeeds. Linux glibc is the tested host. The generated code uses GNU C statement expressions and a small trusted host. Literal and loop-invariant byte filters with a side-effect-free nonmatch path can skip complete unmatched lines using AVX2 on compatible x86-64 machines. The ordinary scanner handles other machines and partial records.
- In a reference CLI reporting `targets.object.abi` equal to `oil.c.v1`, [object and header builds](native-objects.md) accept pure `export fn` and `export native fn` declarations. The C symbol for `NAME` is `oil_NAME`. Unrestricted `u64` parameters and scalar returns use `uint64_t`, including a boolean return encoded as 0 or 1. The host supplies the entry point.
- With `targets.object.borrowedBytes` set to `true`, an `export native fn` can also accept `bytes` in any parameter position. Each [read-only span](native-objects.md#borrowed-bytes) uses a `const uint8_t *` and a `size_t` length. The caller keeps the bytes valid throughout the call. An invalid span detected by the wrapper returns zero, so a scalar result must admit zero or be `bool`. A native export stays callable within Oil and is omitted from the Wasm export table. In check reports `export` is true for both forms, and `nativeExport` identifies the native-only form.
- With `targets.object.recordResults` set to `true`, only `export native fn` can [return a record to a C caller](native-objects.md#return-a-material-record). Its fields must be unsigned numbers, including checked ranges, or booleans. Each occupies one `uint64_t` in declaration order. The wrapper appends an output pointer and size, returns 1 on success and leaves the output unchanged on rejection. The separate status allows fields with ranges that exclude zero.
- Wasm builds require at least one `export fn`. Exports are pure, accept unrestricted `u64` and return numbers or booleans. The name `memory` is reserved. Imports are unnecessary. JavaScript uses BigInt for i64, `BigInt.asUintN(64, value)` to recover unsigned results and numeric 0/1 for booleans. Native main can coexist in the same module.
- `oil eval` checks a pure function's inputs and interprets the tree directly. It accepts bytes from UTF-8 command arguments, booleans and decimal integers. The evaluator used by `oil eval`, `oil test` and the playground allows one million expression visits and 256 nested visits per invocation. Each `while` condition and body evaluation counts toward this budget. Exceeding it reports `E070`. Compiled native and Wasm programs have no corresponding limit.

The Linux reference CLI can [discard unused sections](native-objects.md#linux-section-cleanup)
in an executable with `oil build app.oil -o out/app --gc-sections`. This
is opt-in. Linux object builds automatically separate functions and
data into sections for the host linker.

## Agent protocol

`oil test FILE --json` checks the project and runs pure zero-argument `test_*` functions returning bool in the evaluator, including imported and private tests. The `oil.test.v1` report includes the results and any diagnostics. An empty suite, false return, invalid test, evaluation failure or check error exits 1. No main or effectful test runs. The native [oproject](../bootstrap/tools/oproject/) and [odriver](../bootstrap/tools/odriver/) project commands skip private tests.

`oil check FILE --json` returns `oil.check.v1`. Success includes signatures, effects, referenced calls, zero-based UTF-8 byte offsets and definition hashes. The `enums` array lists each type's `name` and its `variants`, each with a `name` and payload `type`. Failure reports the first diagnostic with its code, message, optional help and one-based line and Unicode-scalar column. Failed checks exit 1. Use `-` as the source for stdin.

`oil serve` accepts one JSON object per line with `source`, an optional `id` and an optional `summary` boolean. Summary mode omits the definitions. Every request reparses its input. Each function's BLAKE3 key combines all constant, record and enum declarations, its token sequence and all callee keys in sorted callee-name order. Independent definitions can move. Identifier or literal spelling changes invalidate the key. The memory cache covers the last successful module only. Failed checks do not replace it.

## Native extensions

An `extern fn` ends in a semicolon, has no body, declares `needs { native }`
and uses only unrestricted `u64`, `bytes` or `bool` in its signature.
The caller needs the same capabilities. Use an explicit trusted header
with `oil build file.oil --host implementation.h --lib name -o program`.
The C function is named `o_` followed by the Oil name and uses `o_num`,
`o_bytes` or `o_bool` from the runtime. Its type is checked by Clang.
Views must remain valid throughout use. The header owns lifetime checks,
bounds, allocation, and every side effect it performs. Native calls cannot be
evaluated as pure functions or compiled to Wasm. See [examples](../tools).

## Safety boundary

The language rejects specific classes of mistakes before code generation. It does not establish application correctness, resource sufficiency, host reliability or compiler correctness. I/O may fail, a host may provide malformed data, streams can be infinite and logic can be wrong. Several host failures currently end the process with a diagnostic and status 2. OS termination and signals are also possible. The compiler, C host, Clang, libc, yyjson and Wasm engine are part of the trusted implementation. No formal soundness proof or production hardening is claimed.
