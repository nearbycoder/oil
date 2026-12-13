# Windows x64 console target

This standalone generator builds Windows x64 PE32+ console programs from
Oil source files. It can compile its own six sources and the unmodified
[Linux compiler](../../oil.oil). These builds produce two tools.

| Windows x64 program | Input | Output |
| --- | --- | --- |
| `oil-pe.exe` | The Oil subset below | Windows x64 PE32+ |
| `oil-linux.exe` | The full bootstrap compiler's input language | Linux x64 or ARM64 ELF |

This development version also reads [locked projects](#locked-projects)
and supports [collection loops](#collection-loops), [generic enums](#enums)
and [interpolation](#interpolation-and-capture). Try [readings.oil](readings.oil)
for a standalone voltage report using all three.

The Linux x64, Linux ARM64 under QEMU and Wine checks compare the two
tools byte for byte. The [platform matrix](../../../docs/platform-bootstrap.md)
identifies earlier native Windows runs by revision. Wine coverage of
the development version is separate from a run on Windows hardware.

From the Oil repository root, use a fresh directory for the output.

```sh
d=$(mktemp -d)
p=bootstrap/targets/windows
bootstrap/seeds/oil-linux-x64 build "$p/source.oil" "$p/expressions.oil" "$p/statements.oil" "$p/pe.oil" "$p/x64.oil" "$p/main.oil" -o "$d/oil-pe"
"$d/oil-pe" check "$p/hello.oil"
"$d/oil-pe" build "$p/hello.oil" -o "$d/hello.exe"
"$d/oil-pe" build "$p/args.oil" -o "$d/args.exe"
"$d/oil-pe" check "$p/word-count.oil" "$p/words.oil"
"$d/oil-pe" build "$p/word-count.oil" "$p/words.oil" -o "$d/count.exe"
"$d/oil-pe" build "$p/ranges.oil" -o "$d/ranges.exe"
"$d/oil-pe" build "$p/differences.oil" -o "$d/differences.exe"
"$d/oil-pe" build bootstrap/tests/signed-native/temperature.oil -o "$d/temperature.exe"
"$d/oil-pe" build bootstrap/tests/const/protocol/main.oil -o "$d/protocol.exe"
"$d/oil-pe" build "$p/narrow.oil" -o "$d/narrow.exe"
"$d/oil-pe" build "$p/enums.oil" -o "$d/enums.exe"
"$d/oil-pe" check --json "$p/readings.oil"
"$d/oil-pe" build "$p/readings.oil" -o "$d/readings.exe"
"$d/oil-pe" build bootstrap/tests/match-guards/pass/order.oil -o "$d/guards.exe"
"$d/oil-pe" build bootstrap/tests/wildcards/pass/order.oil -o "$d/wildcards.exe"
"$d/oil-pe" build "$p/options.oil" -o "$d/options.exe"
"$d/oil-pe" build "$p/try.oil" -o "$d/pairs.exe"
"$d/oil-pe" build "$p/wide-results.oil" -o "$d/wide-results.exe"
"$d/oil-pe" build "$p/typed-results.oil" -o "$d/typed-results.exe"
"$d/oil-pe" build "$p/option-results.oil" -o "$d/option-results.exe"
"$d/oil-pe" build "$p/option-arrays.oil" -o "$d/option-arrays.exe"
"$d/oil-pe" check --json "$p/route.oil"
"$d/oil-pe" build "$p/route.oil" -o "$d/route.exe"
"$d/oil-pe" build "$p/array-set.oil" -o "$d/array-set.exe"
"$d/oil-pe" build bootstrap/tests/portable/records.oil -o "$d/records.exe"
"$d/oil-pe" build bootstrap/tests/portable/record-options.oil -o "$d/record-options.exe"
"$d/oil-pe" build bootstrap/tests/portable/record-option-limits.oil -o "$d/record-option-limits.exe"
"$d/oil-pe" build bootstrap/tests/generic-records/pass/imports/main.oil -o "$d/generic-imports.exe"
"$d/oil-pe" build bootstrap/tests/generic-options/pass/inference.oil -o "$d/inference.exe"
```

On an ARM64 Linux host use `oil-linux-arm64` to build the same generator.
Copy `hello.exe` to Windows x64 or run it under Wine. The expected stdout
is `Oil on Windows 42` followed by LF, with exit status 7.
For the [argument example](args.oil), run `args.exe "two words" café`.
It prints `count=2`, `first=two words` and `second=café`, each on a
separate line, then returns status 2.

The [word counter](word-count.oil) calls a [later helper](words.oil).
Running `count.exe "two words" "" café` prints 2, 0 and 1 on separate
lines. Both `check` and `build` accept either file order. The compiler
inserts one LF between files, so a trailing line comment ends before the
next file.

An ordinary `fn` is visible throughout the program. Use `private fn` for
a helper that callers can name only in the same source file. For example,
two files can each define their own `adjust` and call it from a shared
function.

```oil
private fn adjust(x: u64) -> u64 { wrap_add(x, 1) }
fn left(x: u64) -> u64 { adjust(x) }
```

Importing this file makes `left` available without exposing `adjust`.
Two private helpers in one file cannot share a name. A private helper
also cannot reuse the name of a shared function, constant, record or
enum in any file. The entry point `main` must be shared. The word
`private` still works as a function, parameter or local name.

A leading `use units;` loads `units.oil` from the same directory. The
compiler visits dependencies in source order before their importers.
It compares paths byte for byte, visits a shared dependency once even
when listed explicitly, and rejects cycles. The
[protocol example](../../tests/const/protocol/main.oil) imports two
modules that both use the same constants. Running `protocol.exe` prints
253, 0 and 65527 on separate lines.

## Locked projects

The development PE compiler includes an offline runner for
[`Oil.pack` projects](../../tools/opack/README.md#project-format).
It needs the compiler, the manifest, a committed `Oil.lock` and the
listed source files. There is no registry, build script or external
hash utility. The Linux-hosted PE generator accepts the same commands.

With the Windows download in `oil-demo`, use PowerShell from a checkout
containing the [counter project](../../examples/project/). If you copied
the project elsewhere, set `$project` to its directory. Keep the exact
file bytes, including LF line endings, when copying a locked project.

```powershell
& {
    $oil = '.\oil-demo\oil.exe'
    $project = '.\bootstrap\examples\project'
    $out = Join-Path $env:TEMP ("oil-counter-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $out | Out-Null
    $tests = Join-Path $out 'tests.exe'
    $app = Join-Path $out 'counter.exe'
    & $oil project check $project
    if ($LASTEXITCODE) { throw 'Check failed' }
    & $oil project test $project -o $tests
    if ($LASTEXITCODE) { throw 'Test build failed' }
    & $tests
    if ($LASTEXITCODE) { throw 'Tests failed' }
    & $oil project build $project -o $app
    if ($LASTEXITCODE) { throw 'Build failed' }
    & $app
    if ($LASTEXITCODE) { throw 'Program failed' }
}
```

The check prints one [`oil.check.v1` object](#machine-readable-checks).
The test executable reports three passing tests and the application
prints `Remaining stock: 12`. Both output names must be new. The compiler
never launches the generated programs. Only run projects you trust.

| Command | What it does |
| --- | --- |
| `project check DIR` | Verify the lock, check every body and measure the image. Return 0 or emit a JSON diagnostic and return 2. |
| `project build DIR -o NEW.exe` | Perform the locked checks and create the console program. |
| `project test DIR -o NEW.exe` | Check the application including `main`, then substitute a test entry point and create the test executable. |
| `project lock DIR [-o NEW]` | Read the manifest and imports without requiring the previous lock. Write a candidate to a new path or stdout. |

Tests are public, pure functions named `test_*` with no arguments and
a `bool` return. The test build rejects a wrong signature or an empty
suite. Private helpers are invisible to discovery. The generated entry
runs each test in source order, continues after `false` and emits one
`oil.driver.tests.v1` object with `tests`, `passed`, `failed` and `ok`.
Its exit status is 0 on success and 1 for failed assertions.

For a new project, a minimal `Oil.pack` can contain these three lines.

```text
root meter
package meter
source readings.oil
```

Place [readings.oil](readings.oil) beside it. Use
`.\oil-demo\oil.exe project lock .\meter -o .\meter\Oil.lock` for an
initial lock. After an edit use a fresh path such as `Oil.lock.next`,
review the hashes and replace the old lock only when satisfied. Prefer
`-o` in PowerShell to keep the raw LF-terminated bytes. Lock creation
checks the source list and imports. Use `project check` for type checking.

The compiler hashes the original manifest and source buffers with SHA-256,
visits packages dependency first, and visits sibling imports before their
users. Only listed files are eligible for imports. The lock must match
every byte, including path order, the two spaces after each lowercase
digest and the final LF. The compiler checks and emits from the same
buffers. Source diagnostics use manifest-relative paths and load-order
`combinedByte` offsets. Each file must contain complete declarations.

The manifest accepts LF or CRLF and at most 128 KiB of printable ASCII
with tabs. A project can have 256 packages, 2,048 dependency edges,
1,024 sources and a 200,000-byte lock. Use relative `/`-separated
`.oil` paths of at most 1,024 bytes, 255 per component and 4,095 with the
directory prefix. Windows also rejects case-insensitive duplicates,
device names such as `NUL.oil` and components ending in a dot. A deeply
nested project can exhaust the compiler's 8 MiB string arena sooner.
The loader checks each component below the supplied directory with
`file_info` and rejects visible links. Use a trusted, stable directory.
The metadata and open operations are separate, and Wine may report a
Unix symlink as its target.

## Rebuild the generator

With the Linux generator and directory from above, copy the sources into
the temporary directory so both hosts can use the same relative names.
Run these commands in the same shell with Wine on PATH, keeping `d` and
`p` from the first example.

```sh
(
    set -e
    set -- source.oil expressions.oil statements.oil pe.oil x64.oil main.oil
    cd "$p"
    cp "$@" word-count.oil words.oil "$d/"
    cd "$d"
    ./oil-pe build "$@" -o oil-pe.exe
    wine oil-pe.exe check "$@"
    wine oil-pe.exe build "$@" -o stage2.exe
    cmp oil-pe.exe stage2.exe
    wine stage2.exe build "$@" -o stage3.exe
    cmp oil-pe.exe stage3.exe
    wine stage3.exe build word-count.oil words.oil -o rebuilt-count.exe
    cmp count.exe rebuilt-count.exe
    wine rebuilt-count.exe "two words" "" café
)
```

Use the same source order throughout. The PE generator reads the source
files itself, checks the whole program and creates a new executable
directly through Win32. The Windows stages require no Linux compiler,
linker, C runtime or helper process.

## Build the Linux compiler for a Windows host

From the repository root, keep the generator and temporary directory
from the first example. The following commands compare a Windows-hosted
build under Wine with an independent Linux build for each ELF target.

```sh
(
    set -e
    cp bootstrap/oil.oil "$d/"
    "$d/oil-pe" check bootstrap/oil.oil
    "$d/oil-pe" build bootstrap/oil.oil -o "$d/oil-linux.exe"
    for arch in x64 arm64; do
        bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o "$d/reference-$arch" --target "linux-$arch"
        (cd "$d" && wine oil-linux.exe build oil.oil -o "rebuilt-$arch" --target "linux-$arch")
        cmp "$d/reference-$arch" "$d/rebuilt-$arch"
    done
)
```

The Windows-hosted Linux compiler defaults to `linux-x64`. It also
accepts source on stdin with no arguments and writes an ELF to stdout.
For sibling imports, pass paths such as `protocol/main.oil`. The directory
scan in `oil.oil` recognizes only `/`. The PE generator itself accepts
either slash. Use trusted input trees with both tools. Wine can expose a
Unix symlink as its target even when a caller asks for the link's metadata.

## Supported input

The [example](hello.oil) uses a parameterless `fn main() -> unit`.
Declare `stdout` to use `write` and `print` with decimal integers
(`u64` or `i64`) and NUL-free strings. Supported escapes are newline, carriage
return, tab, quote and backslash. With the `args` effect, both operations
also accept `argc()` and `arg(n)` for a u64 index. The program name
is excluded. Missing arguments yield an empty string. Use `len(s)`,
`equal(a,b)` and `byte_or(s,index,fallback)` on strings. All lengths
and indices count UTF-8 bytes. A bare local named `arg` or `argc` does
not require the `args` effect. The pure `is_arm64()` returns the u64 value
zero on this x64 target, independent of the generator's host.

Declare exactly one entry point, `main`, anywhere among up to 1,024
[helper functions](functions.oil). Helpers accept up to 16 parameter
words and may call one another in any declaration order. A record counts
each scalar or array element once and each embedded option twice. An enum uses one
word for its tag plus enough words for its widest payload. A result
parameter counts its wider payload. A standalone option parameter counts
one word. A result with an option success counts two words.
Only top-level result and option tags are excluded from the argument
budget. The checker rejects conflicting names and direct or
indirect recursion, including in unused helpers. Only helpers are callable.
Parameters use Win64 registers and stack slots. Each call gets its own frame.
A helper may declare effects. The caller must declare all of them as well.
A helper returning `unit` accepts statements and is called as a statement.

Immutable `let` bindings accept integers, `bool`, `bytes`, `slice`,
`result`, `option`, arrays, records and enums, either inferred or declared. A function
has 64 local slots, including parameters. An option counts as two live
slots. A result carrying an option, array, record or enum uses its wider
payload plus one tag. This costs three slots for a result carrying an
option, even on an error. Scalar-only results retain the Windows target's
one-slot layout. Other values use one slot per word. Binding a name
twice, using an undeclared name or printing a boolean is a compile-time
error.

The [expression checker](expressions.oil) accepts nested parentheses and
the unsigned operators `+`, `-`, `*`, `/`, `%`, `&`, `^` and `|`. It tracks
unsigned bounds through immutable locals, rejects possible overflow or a
zero divisor, and offers explicit `wrap_add`, `wrap_sub`, `wrap_mul`,
`sat_add` and `sat_sub` calls. Use a direct comparison with zero to prove
a variable divisor safe, e.g. `if step > 0 { n / step } else { 0 }`.
The proof applies only to the relevant arm. Compound conditions do not
establish a proof. Expressions use at most 64 parser frames.

A direct comparison of two unsigned bindings or their immutable fields
can also prove a subtraction safe. For example, both arms of the
[distance function](differences.oil) subtract the smaller value from the
larger one.

```oil
fn distance(a: u64, b: u64) -> u64 {
    if a < b { b - a } else { a - b }
}
```

The first difference is positive. The second can be zero because the
`else` arm includes equality. The checker recognizes `<`, `<=`, `>` and
`>=` in either order. The proof applies to the same two operands in the
selected arm, a `while` body or a guarded enum arm. It expires at the end
of the block. Calls, copies and arithmetic expressions cannot stand in
for either operand.

If each operand has exactly one possible value, the checker uses the
[constant evaluator](#checked-constants) to prove the exact unsigned result.
For example, `1 / (3 % 2)` is safe because the remainder is one. For
`x: u8[1..=3]`, `1 / (x % 2)` fails because two is a possible input.
This rule also applies to singleton ranges from calls, parameters and
locals. Both operands still run once, left to right.

An inclusive unsigned range such as `u64[1..=255]` restricts a parameter, a
helper's return value or a local binding. Both endpoints accept checked
constant expressions. The checker proves the range at each call, return and
initializer. A local retains a tighter inferred bound when available.
Callers see the declared return range. A direct comparison between a
local or its field and a literal or named constant, in either order,
can narrow both `if` arms or the body of a `while`. The previous bounds
apply again after the block.
The [percentage example](ranges.oil) uses these rules to prove that
the divisor is positive and the output lies between 0 and 100.

`u8`, `u16` and `u32` are checked `u64` ranges starting at zero and ending
at 255, 65535 and 4294967295 respectively. Use them on parameters, helper
returns, local bindings and record fields. Each still occupies one word.
The compiler rejects values that could exceed the limit and never truncates
them. Both endpoints of a narrower range must fit the type. The
[packet example](narrow.oil) uses `u8[1..=255]` for a nonzero divisor and
multiplies two `u32` fields to produce a full-width product.

Bounds include full-width products that fit in u64, quotients, remainders
and the highest possible bit of OR and XOR. The pure `count_ones`,
`leading_zeros` and `trailing_zeros` functions use baseline x64 instructions.
For zero they return 0, 64 and 64 respectively.

### Signed integers

The [portable signed-width example](../../tests/portable/signed-widths.oil)
subtracts two `i16` positions, then clips the `i32` difference to `i8`.
These types occupy one word each and have the same representation as
`i64[-32768..=32767]`, `i64[-2147483648..=2147483647]` and
`i64[-128..=127]`, respectively. The checker rejects values outside the
declared interval. A narrower annotation such as `i8[-127..=127]` also
allows safe negation without exceeding the return type.

An `i64` occupies one word and spans `-9223372036854775808` through
`9223372036854775807`. Parameters, helper returns, locals and record fields
can specify an inclusive interval with decimal endpoints, each optionally
preceded by a minus sign. The [temperature example](../../tests/signed-native/temperature.oil)
uses bounded corrections and signed record updates.

```oil
fn add_offset(x: i64[-500..=500], offset: i64[-20..=20]) -> i64[-520..=520] {
    x + offset
}

fn toward_zero(x: i64) -> i64 {
    if x < 0 { x + 1 } else { if x > 0 { x - 1 } else { 0 } }
}
```

A negative decimal, including `-0`, has type `i64`. A positive decimal or
zero defaults to `u64`. An annotation, a parameter, a field, a return type
or a signed operand can supply signed context. For example, `let n: i64 = 1 - 2;`
produces `-1`. A bare decimal on the left of `2 * x` or `0 > x` can take its
type from `x`, as can a bare decimal ending the first arm of an `if` with
a signed second arm. A signed first arm supplies context to the second.
Unsigned constants, locals and computed values never convert implicitly.

The checker proves that every intermediate result fits, including unary
negation, `+`, `-`, `*`, `/` and `%`. Division truncates toward zero and a nonzero remainder
has the dividend's sign. Both operations reject a possible zero divisor
or the operand pair `-9223372036854775808`, `-1`. Compare an immutable local or field directly
with a decimal to refine either `if` branch, a `while` body or a guarded
enum arm. A single interval cannot exclude an interior zero with `d != 0`.
Use separate positive and negative branches. A signed fold accumulator
has the full range at the start of each iteration.

Bitwise operations, wrapping and saturating calls and module constants
require unsigned integers. Results, options and enums cannot carry `i64`
directly. An enum can carry a record with signed fields.

### Checked constants

Declare a `u64` constant after any imports and before functions. Constants
can alternate with records and enums. Optional inclusive bounds constrain
the initializer. Each read still has the exact value and emits the same
instructions as a decimal literal, consuming no local slot or runtime storage.

```oil
const WORD: u64 = 4;
const HEADER: u64 = WORD * 2;
const LIMIT: u64[HEADER..=255] = (64 * WORD) - 1;

fn payload(n: u8[HEADER..=LIMIT]) -> u8[0..=LIMIT - HEADER] {
    n - HEADER
}
```

Initializers and unsigned range endpoints accept decimal literals, earlier
constants, parentheses and binary operators. Precedence increases from
`|` to `^`, `&`, `+ -`, then `* / %`. Equal precedence associates left.
Division truncates. Every intermediate must fit in `u64`. The checker
rejects zero divisors, overflow, underflow and calls even in unused
constants. Local bindings and parameters cannot shadow constants. Field
labels and qualified variants may share their names.

Functions see all constants across files. A constant
initializer or a record field range sees only earlier constants in
dependency order. A self-reference or forward reference fails at the name.

### Conditions and value blocks

Compare two integers of the same type with the six relational operators. Booleans
support `==`, `!=`, prefix `!` and short-circuit `&&` and `||`. Use
a boolean `if` condition with optional `else` to select a statement
block. Locals belong to the block that declares them. Up to 64 blocks
can nest, and a `process_exit` can terminate a branch. A value-producing
`if` requires a final expression of the same type on both paths. The
checker combines their numeric bounds.

Helpers that return a value, each arm of a value-producing `if` or
`match`, and the body of a `fold` end in an expression. Before it, use
`let` declarations, `print`, `write`, calls to unit helpers, or unit-valued
`if`, `match`, `for` and `while` statements. Separate them with semicolons.
A binding is visible after its initializer and expires at the end of
that block. Sibling arms can reuse names and
local slots. As in the [guarded division example](../../divisors.oil),
copying a positive divisor preserves the proof within the arm.

```oil
fn ticks(n: u64, step: u64) -> u64 {
    if step > 0 {
        let divisor: u64 = step;
        n / divisor
    } else {
        0
    }
}
```

### Fixed arrays

An immutable array has a fixed element type and length. Even `[u64; 1]`
is distinct from `u64`. A literal evaluates each element once, from left
to right, even when immediately indexed. A final comma is optional.

| Element type | Words per element | Length for literals, fixed operations and `array_get` | Length for `array_set` |
| --- | --- | --- | --- |
| `u64` | 1 | 1–8 | 1–7 |
| `option<u64>`, `option<bool>`, `option<bytes>` | 2 | 1–4 | 1–3 |

```oil
const WIDTH: u64 = 3;

fn rotate(a: [u64; WIDTH]) -> [u64; WIDTH] {
    [a[WIDTH - 1], a[0], a[1]]
}

fn main() -> unit needs { stdout } {
    let original = [10, 20, 30,];
    let changed = array_with(original, WIDTH - 1, 42);
    print(rotate(changed)[0]);
    print(original[2])
}
```

This prints 42 and 30. `array_with(a, K, value)` returns an array of the
same type with one element replaced. The original and its aliases keep
their values. The entire array expression runs once, including the
element being replaced, then the replacement runs once.

Lengths and the zero-based index `K` in `a[K]` and `array_with(a, K, value)`
use [checked constant expressions](#checked-constants). A local or
parameter cannot supply `K`, even under a guard.

Use `array_get(a, i)` for a runtime `u64` index. For an array of `u64`
the result is a plain [`result`](#results), equivalent to
`result<u64, u64>`. The entire array expression runs once, then the
index runs once, even on a miss.

```oil
fn lookup(a: [u64; 3], i: u64) -> result {
    array_get(a, i)
}
```

For `[10, 20, 30]`, index 1 returns `ok(20)`. Every index from 3 through
18446744073709551615 returns `err(i)` with the original index, including
literal indices. Use `match` or `try` to handle the result.

Use `array_set(a, i, value)` to replace an element at a runtime `u64`
index. The updated array must fit in seven words because the result tag
needs the eighth word at maximum width. The array, index and replacement
run once each, in that order, even for an out-of-bounds index.

```oil
fn replace(a: [u64; 3], i: u64) -> result<[u64; 3], u64> {
    array_set(a, i, 42)
}
```

For `[10, 20, 30]`, index 1 returns `ok([10, 42, 30])`. A miss returns
`err(i)` with all 64 bits of the index. The original and its aliases
stay unchanged. A visible helper named `array_get`, `array_with` or
`array_set` takes precedence, even when declared after the call.

Each unsigned read has the full `u64` range. For division, bind the element first
and guard the binding, as in `let d = a[0]; if d > 0 { print(42 / d) }`.

Arrays can pass through helpers, branches, matches and folds. All their
words count toward the 16 argument words and 64 live slots. Arrays use
no record or enum descriptors. Compare elements individually. A record
can contain an array. Nested arrays and direct array payloads in options
and enums are unsupported.

#### Optional elements

For `[option<bytes>; N]`, a fixed read returns an `option<bytes>` and
`array_get` returns a `result<option<bytes>, u64>`. An empty string is a
present value. An absent slot is a successful read. Only an invalid
index produces an error.

```oil
fn main() -> unit needs { stdout } {
    let labels: [option<bytes>; 2] = [none, some("")];
    let revised = array_with(labels, 0, some("new"));
    for i in range(3) {
        match array_get(labels, i) {
            ok(value) { match value { some(s) { print(len(s)) } none { print("absent") } } }
            err(index) { write("miss "); print(index) }
        }
    };
    match revised[0] { some(s) { print(s) } none { print("absent") } }
}
```

This prints `absent`, `0`, `miss 2` and `new` on separate lines.
Likewise, `some(0)` and `some(false)` are distinct from `none`.
Inference proceeds left to right. In `[some(false), none]` the first
element supplies the type. A leading `none` needs context from a binding,
field, parameter or return type. Context passes through `ok`, fixed reads and
the receivers of array operations. Both updates take the replacement
type from the receiver, so `array_set(labels, i, none)` clears one slot
on a copy and returns `result<[option<bytes>; 2], u64>`.

The [label trace](option-arrays.oil) prints each receiver element
(`ABC`), index (`I`) and replacement (`V`). Even on a miss, constructing
the replacement evaluates its own three elements. A `try` binding
propagates the original index. Running `option-arrays.exe` prints

```text
ABCI<>
ABCI-
ABCI miss 3
ABCIABCV-<last><new>
ABCIABCV miss 18446744073709551615
```

### Records

Declare up to 256 records and enums combined across the input files.
Put each declaration before the first function in its file. A function
can refer to a type defined in a later file. The name must begin with an
uppercase ASCII letter and be unique among records, enums, functions and constants.

The [portable example](../../tests/portable/records.oil) swaps two readings
three times in a fold. Its helper uses the positional constructor
`Sample(s.right, s.left, s.divisor, !s.swapped)`, which takes arguments
in declaration order. With labels, the helper can supply the same fields
in any order.

```oil
record Sample(left: u64, right: u64, divisor: u64[1..=4], swapped: bool);

fn swap(s: Sample) -> Sample {
    Sample(
        swapped: !s.swapped,
        right: s.left,
        left: s.right,
        divisor: s.divisor,
    )
}
```

Use one to eight distinct field names. A record containing an array can
occupy up to 16 words. Other records can occupy up to eight. An integer
with an optional range or a `bool` uses one word. Each `option<u64>`,
`option<bool>` or `option<bytes>` uses two words, even when its value is
`none`. An array uses the sum of its [element widths](#fixed-arrays). Supply
each field exactly once when constructing a record from scratch. Use
either positional arguments or labels throughout.

The [optional readings example](../../tests/portable/record-options.oil)
fits three options and two integers into eight words. Its `revise` helper
takes two readings and uses all 16 argument words. A field's declared
type supplies the context for `none` in a constructor or update.

```oil
record Reading(number: option<u64>, scale: u64[1..=4], active: option<bool>,
               offset: i64[-10..=10], label: option<bytes>);

fn clear(row: Reading) -> Reading {
    Reading(number: none, active: some(false), label: some(""), ..row)
}
```

To copy a record with changes, put `..` and a base expression after the
labeled fields. For example, this version of `swap` inherits `divisor` from
`s` and leaves `s` unchanged.

```oil
fn swap(s: Sample) -> Sample {
    Sample(swapped: !s.swapped, right: s.left, left: s.right, ..s)
}
```

The base must have exactly the constructor's record type and come last.
Whitespace and line comments may separate the two dots. Each label can
occur at most once. `Sample(..s)` copies all fields.
`Sample(left: 0, ..swap(s)).right` projects a field from an update whose
base is a call. All constructor forms allow a trailing comma. Calls to
helper functions remain positional.

Constructor arguments run once from left to right as written, including
fields discarded by a projection. In an update the base runs once after
the overrides, even when every field is overridden. The checker uses each
label to look up the field's type and prove its range. Reading a field
recovers its declared range, so `s.left / s.divisor` is safe. A direct
guard such as `if s.left > 0` further narrows that field of that binding
inside the guarded arm. Copies and computed records retain their declared
field ranges.

Records are immutable. Bindings, helper arguments and returns, both arms
of an `if` or `match`, and fold updates must agree on the record type.
Two different declarations with identical fields are distinct types.
Compare individual scalar fields to test equality. Use `match` to inspect
an option field. A record cannot directly contain another record.
A field whose type is the record itself produces `recursive record layout`
at the field name.

Running `records.exe` prints the final readings followed by the unchanged
original readings and exits with status 0.

```text
swapped 9 42
original 42 9
```

### Generic records and helpers

A [generic record](../../tests/generic-records/) declares one to four
distinct type parameters. Each name begins with an uppercase ASCII letter
and must appear in a field. Its scope ends with the declaration. A type
parameter cannot shadow a constant, record or enum in any input file.

```oil
record Entry<Key, Value>(item: option<Value>, key: Key, count: u8[1..=4]);

fn clear<K>(old: Entry<K, bytes>) -> Entry<K, bytes> {
    Entry(item: none, ..old)
}

fn main() -> unit needs { stdout } {
    let original = Entry(key: 7, count: 2, item: some("saved"));
    let empty: Entry<u64, bytes> = Entry(none, 9, 1);
    let copy = clear(original);
    match copy.item { some(s) { print(s) } none { print(copy.key) } };
    match original.item { some(s) { print(s) } none { print(empty.key) } }
}
```

This prints `7` and `saved` on separate lines. An annotation names all
arguments in declaration order. Constructors infer them from positional
or labeled fields. Repeated occurrences must agree. An update keeps the
base's declaration and all its arguments, even when it replaces every
field. Both the declaration and the ordered arguments determine identity.
One declaration uses one of the 256 nominal slots across all its instances.

A field of type `T` occupies one word. Its argument can be `u64`, `bool`,
`bytes` or `slice`. When `T` is `u64`, a projection has the full unsigned
range until a guard narrows it. Write bounds on a concrete integer field
such as `count`. Narrow, signed and ranged annotations cannot be type
arguments.

An [`option<T>` field](../../tests/generic-options/) occupies two
words and restricts the parameter to `u64`, `bool` or `bytes` throughout
the record. A present or typed option, another field or the update base
can supply the payload type. In a field expression a typed `if` or `match`
arm can resolve another arm's `none`. A fold needs the accumulator type
before its body. If no field or base determines the type, supply a matching
local, return or helper parameter annotation as for `empty` above.

The same restriction applies to `[option<T>; N]` fields. A later `some`
in the literal can resolve a leading `none` when constructing a generic
record. For an all-absent field, give the constructor a type or use a
base with a known type. Project a constant index with `r.stops[0]` or
check a runtime index with `array_get(r.stops, i)`.

```oil
record Route<T>(id: u64, stops: [option<T>; 3]);

fn clear(r: Route<bool>) -> Route<bool> {
    Route(stops: [none, none, none], ..r)
}
```

Helpers can declare up to four type parameters, each used in an input.
The checker verifies one body with each parameter treated as an opaque
word. A helper can pass that value through a plain field, local, result
or another helper. The [import example](../../tests/generic-records/pass/imports/)
uses `Pair<T>` and `result<T, bool>` in the same signature. An inline
result constructor can infer its active type when the other type is
known or the same parameter. An unconstrained helper parameter cannot
fill an optional field's payload or a standalone `option<T>`.

### Enums

An enum has one to eight variants. Each variant starts with an uppercase
ASCII letter, has a unique name within the enum and carries zero or one
payload. Use a qualified name such as `Reading.Rate(42)` or
`Reading::Rate(42)`. Omit parentheses for an empty variant in both
the constructor and the match arm. A payload can be `u64`, `bool`,
`bytes`, `slice` or a previously declared non-generic record with up
to seven words.

An enum can take up to four type parameters. Each must appear as a
variant payload. The permitted concrete arguments are the same as the
payload types above. Use an explicit type when a payload alone leaves
the arguments ambiguous.

```oil
enum Item<T> { Value(T), Missing }

fn show(item: Item<u64>) -> unit needs { stdout } {
    match item {
        Item.Value(n) { print(n) }
        Item.Missing { print("absent") }
    }
}

fn main() -> unit needs { stdout } {
    let present = Item.Value(0);
    let absent: Item<u64> = Item.Missing;
    show(present);
    show(absent);
    show(Item<u64>::Missing)
}
```

The checker can also infer a variant from a parameter, result arm or
earlier branch. Distinct concrete arguments produce distinct enum types.
The compiler shares a table of 256 entries across record declarations,
enum declarations and concrete enum instances. Using an existing
instance again costs no additional entry. The
[layout example](../../tests/native-enums/pass/layout.oil) uses
different instances in the two arms of a result.

Use a record for narrow integers and ranges. In the [rate example](enums.oil),
the checker verifies `seconds` on each construction and update. The
`Timed` arm can then divide by that field without another check.

```oil
record Window(count: u32, seconds: u8[1..=60]);
enum Reading { Timed(Window), Rate(u64), Missing(bytes) }

fn show(reading: Reading) -> unit needs { stdout } {
    match reading {
        Reading.Missing(reason) { print(reason) }
        Reading.Timed(sample) { print(sample.count / sample.seconds) }
        Reading.Rate(n) { print(n) }
    }
}
```

The example prints `42`, `21`, `18446744073709551615` and `offline` on
separate lines. The third value uses all 64 bits of the payload.

Both statement and value matches evaluate the subject once. Only guards
for the selected variant run, in source order. The first true guard selects
its body. Each variant needs an unconditional arm after its guards, or a
final `_ { ... }` to handle all remaining cases. This includes variants
with no named arm and those whose guards all failed.

```oil
fn seconds_for_84(reading: Reading) -> u64 {
    match reading {
        Reading.Rate(n) if n != 0 { 84 / n }
        Reading.Timed(sample) if sample.count == 84 { sample.seconds }
        _ { 0 }
    }
}
```

The [wildcard](../../tests/wildcards/pass/order.oil) can be the only arm,
even with all 64 local slots in use. It binds no payload, takes no guard
and must come last. The checker rejects it if every variant already has
an unconditional arm. Options and results still require both named arms.

A named arm's payload is visible in its boolean guard and body. A direct
integer comparison can narrow the bounds of the payload or an outer
local in that body. Here `n != 0` proves that division is safe. Later
arms inherit no proof from a failed guard. The checker verifies types
and effects even in unreachable arms. Value arms must agree on their
type, and the checker combines numeric bounds across all arms.

An enum can pass through helpers, branches
and [folds](../../tests/variants/pass/mixed.oil) without changing its type.
Two enum declarations with identical variants are distinct types. Use
`match` to inspect a value. Direct field access and comparison are
unsupported. A variant cannot carry another enum, a result or an option.

### Options

Use `option<u64>`, `option<bool>` or `option<bytes>` when a value may be
absent. The [label example](options.oil) picks the first available label.
An empty string is a valid choice. Running `options.exe` prints `[]`,
`[group]`, `[default]` and `missing` on separate lines.

```oil
fn first(local: option<bytes>, group: option<bytes>, global: option<bytes>) -> option<bytes> {
    match local {
        some(label) { some(label) }
        none { match group { none { global } some(label) { some(label) } } }
    }
}
```

`some(value)` infers its payload type and preserves checked integer bounds.
Bare `none` needs an expected option type from a parameter, a record
field, a return type or a binding such as `let label: option<bytes> = none;`.
This context passes through parentheses, `if` branches, `match` arms and the initializer
of a [fold](../../tests/option/pass/find.oil). The accumulator determines
the body's type. Local names `some` and `none` remain usable as bare
values. Both names are reserved as function names. Write `none`
without parentheses.

Statement and value matches evaluate the subject once. Supply exactly
one `some(name)` arm and one `none` arm in either order. The binding is
visible only inside the `some` arm. Both arms must have the same type.
Use an [explicit match](../../tests/option/pass/mixed.oil) to convert
between options and results. A `try` binding requires a result.

### Results

A `result<Success, Error>` carries either `ok(value)` or `err(problem)`.
Each payload can be `u64`, `bool`, `bytes`, `slice`, a scalar type parameter,
a record or an enum. A generic record on either side must supply a
concrete `u64`, `bool` or `bytes` for each type parameter. The argument
order and types must agree when propagating a record error with `try`.
An array can be the success type when the error is `u64`. It may contain
one to seven unsigned words or one to three scalar options.
The length must match exactly, including for a one-element array.
Records containing arrays can use up to 15 words per result payload.
All other payloads use at most seven. When a result carries an enum,
the enum's record payload has room for six words because both outer tags count.
The [nested example](../../tests/record-options/pass/nested.oil) passes
three independent options through both `ok` and `err`.
The checker compares both types at calls, returns, bindings, branch joins
and fold updates. The short spelling `result` means `result<u64, u64>`.

An annotated local, a helper parameter or a return type supplies the
expected pair for a constructor. That context passes through parentheses,
`if` branches, `match` arms and fold initializers. A fold body takes its
context from the accumulator. Without a result context, constructors
expect a numeric payload. For example, write
`let status: result<bool, bytes> = ok(true);` to specify the error type.
An inferred binding such as `let status = enabled(frame);` keeps the
complete return type of the helper.

The [route example](route.oil) imports [two generic records](routes.oil).
Its `route` helper returns `result<Route<u64>, Missing<bytes>>`. The
seven-word success and its outer tag use eight live slots. The error
type supplies the element type for `err(Missing(id, [none]))`. The
`replace` helper propagates an invalid index with `try` and copies
all other stops on success. Running `route.exe` prints

```text
absent
0
18446744073709551615
invalid 18446744073709551615
43
unchanged
rejected 18446744073709551615
missing 18446744073709551615
```

An option can be the success type when the error type is `u64`. The
supported pairs are `result<option<u64>, u64>`, `result<option<bool>, u64>`
and `result<option<bytes>, u64>`. The expected pair supplies the type
for `ok(none)`. A successful `try` binds the whole option, including
`none`. Only `err(code)` propagates an error.

The [separator example](option-results.oil) searches for the first equals
sign. A missing separator means the value starts at byte zero. An input
error passes through both helpers with its original code.

```oil
fn value_start(input: result<bytes, u64>) -> result {
    let position = try separator(input);
    match position {
        some(index) { ok(wrap_add(index, 1)) }
        none { ok(0) }
    }
}
```

Running `option-results.exe` prints `4`, `1`, `0`, `0` and
`error 18446744073709551615` on separate lines.

The [sensor frame decoder](typed-results.oil) reads a length-prefixed
payload in the shared workspace. It checks the declared length before
reading the flag. A `bytes` error can pass through all three helpers
even as the success type changes from `u64` to `slice` to `bool`.

```oil
fn enabled(frame: slice) -> result<bool, bytes> needs { native } {
    let data = try payload(frame);
    let flag = try first_byte(data, "missing flag");
    if flag > 1 { err("invalid flag") } else { ok(flag == 1) }
}
```

Run `typed-results.exe` without arguments. It prints the following lines
and exits with status 0.

```text
on
off
invalid flag
truncated frame
missing flag
missing length
```

Run the [increment example](wide-results.oil) as `wide-results.exe`
without arguments. It exits with status 0 and writes three lines to
stdout, each ending in LF. The first two show the same payload with
different tags. The third preserves an earlier error with bit 63 set.

```text
ok 18446744073709551615
err 18446744073709551615
err 9223372036854775808
```

A result `match` evaluates its input once and requires one `ok` arm and
one `err` arm in either order. Both must be unguarded.
Each arm binds its own payload type locally. Use
statement blocks or value blocks with matching result types.
The [result fold](../../result-fold.oil) preserves the first error.

`let n = try operation();` evaluates a result once. Success binds its
payload without a type annotation. Failure skips the remainder
of the innermost block and returns the original tagged error. That block
must produce a result with exactly the same error type, even when the
block's type is inferred. In a fold, a failed iteration passes the error
to the next iteration as its accumulator. Skipped statements still need
their effects and must type-check.

Constructors preserve the numeric bounds of a `u64` payload through local
bindings, `match` and successful `try` bindings. Parameters, calls and
fold results can carry any `u64`. A block containing `try` can also return
an earlier error outside the bounds of its final expression. The checker
uses the full range for that block's result. Guard arithmetic on such
payloads as in the increment example.

The [pair reader](try.oil) combines two input bytes into a big-endian
number. A byte of 255 marks an error and ends the current pair immediately.
For example, `printf '\000\052\377\001\002' | wine "$d/pairs.exe"`
prints `42`, `marker` and `258` on separate lines. EOF ends the program
with status 0, including in the middle of a pair.

### Streams and workspace

The `read_byte()` expression requires `native` and `stdin`. It returns
one byte or 256 on EOF or closed input pipe. All functions share a
4 KiB ReadFile buffer. Other I/O errors exit with status 2.
The `emit_byte(n)` expression writes the low byte, including zero, and
returns 0. It requires both `native` and `stdout`.

The [binary copy example](echo.oil) uses `while` to read until EOF.
Each loop re-evaluates its boolean condition without growing the stack.
A `for i in range(n)` loop evaluates its exclusive upper bound once and
uses two local slots. The checked index can access arguments by number.
The [checksum example](checksum.oil) uses a `fold` expression. A fold
uses two slots for the range limit and index. Its accumulator uses the
same number of slots as a local binding of its type.
The accumulator starts at the initializer and takes the body value after
each step. An empty range returns the initializer.

### Collection loops

Use `for item in items` or `for i, item in items`. The collection is
evaluated once. Its elements are visited in order from index zero,
including absent entries in an array of options. A byte string or a
slice yields a `u64` in 0 through 255, one byte at a time. Only slice
iteration requires `native`. Invalid and empty slices have no visits.

```oil
fn main() -> unit needs { stdout } {
    for i, b in bytes("µ") { print(f"{i} = {b}") };
    for item in [some(0), none] {
        match item {
            some(n) { print(n) }
            none { print("absent") }
        }
    }
}
```

The first loop prints `0 = 194` and `1 = 181`. The wrappers
`bytes(text)` and `slice(view)` immediately after `in` assert the
source type. They are optional. A collection loop uses two local slots
for the index and limit, storage for the collection and an item binding.
An optional item uses two slots. The [visit examples](../../tests/native-iteration/visits.oil)
combine loops with nested branches and early exits.

Use `break` or `continue` as a statement inside a `while` or `for` body,
including in a [nested guard or match arm](../../tests/match-guards/pass/loops.oil).
`break` leaves the innermost loop. `continue` rechecks a `while` condition
or advances a range or collection index once. Neither jump can cross a fold, a saved
operand, an earlier array element or an earlier call argument. An
`array_with` replacement has a saved operand when the array has two
or more elements. The index in `array_get` and both later arguments of
`array_set` always have a saved array, even at length one.
Calls and references to bindings named `break` or
`continue` retain their meaning.

### Shared workspace

The [byte histogram](histogram.oil) shares state through `cell(i)` and
`put_cell(i,value)`. For [signed coordinates](../../tests/signed-native/coordinates.oil),
`cell_i64(i)` reads those bits as an `i64` and `put_cell_i64(i,value)`
stores and returns an `i64`. Indices remain unsigned. Programs using any
of these native operations reserve 4,194,304 zero-filled 64-bit cells in
their own writable range. An index
outside the workspace terminates with status 2 before access.

The same workspace exposes 33,554,432 little-endian bytes through
`packed_get(i)`, `packed_set(i,byte)`, `packed_word(i)` and
`packed_put_word(i,value)`. Stores return their input. Unaligned words
are legal when all eight bytes fit. `packed_copy(dest,start,count)` handles
overlapping spans and returns the count. Empty spans may start one past
the end. All five operations require `native`. Invalid ranges or bytes
above 255 exit with status 2 before the operation touches memory.

The scalar scans `packed_find`, `packed_find2`, `packed_find_special`,
`packed_find_pair`, `packed_count`, `packed_mask` and `packed_pair_mask`
take a byte offset, a candidate count and a byte or 16-bit pair. All
require `native`. Find returns the absolute offset or start plus count.
`find2` accepts either byte, and `find_special` also stops below 32 or
above 127. Adjacent pairs match low byte first and require one extra
readable byte for a nonempty scan. Masks accept at most 64 candidates
and set bit i for a match at start plus i. Out-of-range arguments exit 2.

[Checked slices](../../slices.oil) alias that same byte storage.
`packed_slice(start,length)` and `subslice(parent,offset,length)` create
views. A provably impossible workspace range is a compile error. Invalid
dynamic ranges yield an invalid view of length zero, distinct from an
empty valid view. Construction, narrowing, `slice_valid` and `slice_len`
are pure. The native operations `slice_get(view,index)` and
`slice_put(view,index,byte)` return `ok(byte)`, `err(22)` for invalid
views or `err(34)` for invalid indices or byte values. Errors leave
storage untouched.

A slice loop borrows the viewed bytes throughout its body. A
`borrow live = packed_slice(14, 4);` binding keeps the bytes read-only
until the end of its lexical block. Pass it to a helper declared with
`borrow live: slice`. A borrowed value cannot escape its block or be
used as the target of `slice_put`. The checker also rejects
`put_cell(2, 66)` while this example is live, because cell 2 covers
bytes 16 through 23. A `packed_set(18, 66)` is disjoint.

The PE checker records a byte interval for each write and conservatively
combines a helper's writes through the call graph. It can reject a
disjoint write when a helper, dynamic destination or upper bound leaves
the overlap uncertain. Keep the loan short and use separate, bounded
workspace ranges. These checks are automatic on PE. The Linux flags
`--checked`, `--strict-borrows` and `--must-use` are unavailable.

The [block copy example](block-copy.oil) uses `packed_read(start,count)`
and `packed_write(start,count)` on byte spans. Both require `native` plus
`stdin` or `stdout` respectively. Reads require a positive count and
return `ok(n)` for a possibly short read or `ok(0)` at EOF. They drain
any unread bytes in the shared input page before requesting more. Writes
retry partial transfers and return `ok(count)`. Invalid ranges return
`err(22)` before I/O. Other Win32 transfer errors become `err(5)`, even
when part of the output has already been written.

`read_cells(start,count)` follows the same read contract for 1 to 4,096
cells. Each byte replaces a full cell and unused cells stay unchanged.
`write_cells(start,count)` sends the low bytes of 0 to 4,096 cells through
a separate output page. It returns 0 or exits with status 2 on any error.
Both require `native` and the corresponding stream effect.

A final `process_exit` accepts a u64 expression and requires
`native`. It terminates the process even from a nested helper and uses
the low eight bits. Returning normally from `main` exits with zero.

### Interpolation and capture

`print(f"stop {name} has {n} riders")` appends a newline.
`write(f"stop {name}")` leaves the line open. Each field is a single
`bytes`, `u64` or `i64` expression. All fields run once, left to right,
before any part of the message is sent. Double literal braces as `{{`
and `}}`. Nested strings, comments and blocks work inside fields.
Format specifiers are unsupported. A field uses one live local slot
until the call ends. Literal fragments need no slots.

`format(start, capacity, f"...")` requires `native` and `stdout`.
It evaluates both cell arguments and then the fields. It returns
`result<bytes, u64>`. A field of the form `{try expression}` unwraps
a result with a `u64` error. On failure this skips later fields and
returns the error from `format`. The two workspace arguments occupy
two additional local slots. An ordinary function named `format` remains
callable when there is no direct interpolated string argument.

The [tickets example](../../tests/native-interpolation/tickets.oil)
uses nested formatting calls. A successful call commits the rendered
bytes to the requested workspace cells, one byte per cell, then takes
an immutable snapshot. Reusing those cells preserves earlier strings.

| Error | Outcome |
| --- | --- |
| 16 | A capture was already active and remains open. |
| 22 | The destination range is invalid. |
| 27 | Output exceeded capacity. No cells changed. |
| 28 | The bytes reached the destination, but the string arena was full. |

To capture ordinary stdout directly, use
`capture_begin(start, capacity) -> result` and `capture_end() -> result`
with the same effects. Begin validates the full span within 4,194,304
cells and returns `ok(0)`. All stdout operations, including
`emit_byte`, `write_cells` and `packed_write`, append to a private
buffer. This preserves newlines and NUL bytes. End resumes normal
output and returns `ok(length)` after committing the bytes, `err(27)`
after overflow or `err(9)` if there was no active capture. Direct
capture does not allocate a string. The buffer and its 32-byte header
use 4,194,336 zero-filled bytes only in programs that use capture or
`format`. The `fault` diagnostic still goes to stderr.

### Files, strings and diagnostics

The [host I/O test](host-io.oil) exercises the file operations used by
both compilers. All four require `native` and `fs`. Pass paths in
the host's format. Windows converts UTF-8 paths to UTF-16 in a buffer of
32,768 code units including the terminator. Win32 path limits still apply.

`file_read(path,start,capacity)` returns `ok(length)` after reading a
complete file, one unsigned byte per cell. The range must fit in the
workspace. An empty file fits at start 4,194,304 with zero capacity.
A separate 4 KiB page keeps stdin and its unread bytes intact. The reader
checks EOF even on an exact fit and closes the handle on every read path.
Discard the destination on error because it may contain a partial read.

| Error | Meaning |
| --- | --- |
| `err(2)` | File or path missing |
| `err(5)` | Other open, read or close failure |
| `err(13)` | Access denied at open |
| `err(22)` | Invalid cell range or failed path conversion |
| `err(27)` | File exceeds capacity |

`file_info(path,start,follow)` accepts a boolean final argument and returns
`ok(0)` after writing 16 cells. An invalid span returns `err(22)`. Open
and conversion errors use the table above. A non-disk handle, metadata
query failure or close failure returns `err(5)`. Errors leave all cells
unchanged. With `follow` false, the open requests the final reparse point
itself. A reported reparse point takes precedence over the directory bit.

| Cell offset | Windows value |
| --- | --- |
| 0 | File type bits only, 32768 for a regular file, 16384 for a directory or 40960 for a reparse point |
| 1 | Size in bytes |
| 3–5 | Volume serial number, file index and hard link count |
| 2, 6–14 | Zero for unavailable fields |
| 15 | Availability mask 773 for type, link count, file index and size |

`redirect_input(path)` returns `ok(0)` after replacing stdin and clearing
its read buffer. Path conversion and open errors return the same codes
as `file_read` and preserve the old stream, including prefetched bytes.
Both redirection operations exit with status 2 if closing a previously
owned handle fails.

`redirect(path,mode)` returns 0 or exits with status 2. Mode 0 opens an
existing input file and discards any buffered stdin bytes. Both mode 1
(executable) and mode 2 (data) use `CREATE_NEW` for stdout and require a
disk file. They refuse existing paths. Redirection persists across helper
returns. Stream operations still require their own `stdin` or `stdout`
effect.

`bytes_to_cells(text,start,capacity)` requires `native`. It writes one
unsigned byte per cell, omits the terminator and returns `ok(length)`.
An invalid cell range returns `err(22)`. Text longer than the capacity
returns `err(27)`. Neither error changes any cells. An empty string fits
a zero-capacity range starting at 4,194,304.

`bytes_from_cells(start,length)` requires `native`. It copies bytes in
1–255 to an immutable string that lasts until process exit. Each copy
uses length + 1 bytes of a private 8 MiB arena. An invalid range, zero
byte, value above 255 or exhausted arena exits with status 2.
`bytes_remaining() -> u64` requires `native` and reports the unused
capacity of the same arena. Allow one extra byte for the terminator.

`fault(message,number)` requires `native`. It writes the message, one
space, the unsigned decimal number and LF to stderr and exits with
status 2, including after a stdout redirect.

The generator accepts line comments. It rejects unsupported syntax
and missing effects before creating the executable.

The `check` command also checks the complete generated layout and writes no
executable. Source errors identify the filename, one-based line and byte
column, and zero-based byte offset within that file.

### Machine-readable checks

Run `oil-pe.exe check --json word-count.oil words.oil` to check the same
PE source profile with one LF-terminated UTF-8 JSON object on stdout.
The Linux-hosted generator accepts the same command. Only the first
argument after `check` selects JSON. Plain `check` remains silent on success
and reports failures on stderr. The `build` command treats `--json` as a path.

The PE generator uses the [Oil check format](../../README.md#diagnostics-for-agents)
with `schema` set to `oil.check.v1` and a numeric `status` matching the exit code.

* Success has `ok: true`, status 0 and an empty `diagnostics` array. `count`
  gives the number of functions, including `main`. `sourceBytes` counts imports and LF
  separators. `imageBytes` is the size a build would write. `reused` is zero.
  The PE parser reads source bytes directly and omits token counts.
* Failure has `ok: false`, status 2 and one diagnostic with `code`, `message`,
  `file`, `byte`, `combinedByte`, `line` and `column`. `byte` is zero-based within
  the file. `combinedByte` is zero-based across inputs in load order, including
  separators. Lines and byte columns start at one. Invalid UTF-8 filename
  bytes on Linux become replacement characters.
* Source read failures use code `io` and include the numeric `errno` returned by
  `file_read`. The location points to the start of the requested file at the
  current input position. Other failures use code `check`. Command errors
  without an input use an empty filename and byte offsets of zero.

This mode stops at the first error. The Linux compiler's `--detail` and
`--all` options are unavailable in `oil-pe`.

## Limits

Options carry only `u64`, `bool` or `bytes`. Only record fields can use
`[option<T>; N]` with a type parameter. Nested options and option-valued
errors are unsupported. An enum can carry a non-generic record with
option fields. A direct option payload is allowed
only on the success side of a result with a `u64` error. The checker rejects
`result<option<T>, u64>` with a type parameter, nested results, borrowed
slices, `unit`, narrow integers and payload ranges such as
`result<u64[0..=9], bool>`.
Native slice and stream operations keep their numeric result types.

This target lacks callbacks, `export`,
deferred services (`defer`, `run`, `and_then` and `recover`), models,
network APIs and filesystem operations beyond `file_read`, `file_info`,
`redirect_input` and `redirect`. The only effects are `args`, `stdin`,
`stdout`, `native` and `fs`. Use `process_exit` in `main` or unit helpers.
It is unavailable in value blocks.

Up to 2,048 files may contribute 1,048,576 source bytes in total, including
imports and LF separators. Input paths may use 131,072 bytes in total.
Each imported path may use up to 4,095 bytes. Use trusted directories.
In explicit file mode the generator uses `file_read` for imports and
follows filesystem links. [Project mode](#locked-projects) restricts the
resolver to listed paths.
With imports, each file must contain complete declarations. Explicit
inputs without imports may split declarations across files, except
that a private function must stay in one file from `private` through
the closing brace. If a shared function spans files, each call can
use the private helpers in the file containing the call.

A build accepts up to 2,048 constants across all files. A constant expression
can have 512 pending operators and opening parentheses combined. Reading
an earlier constant takes no additional expression depth.

Function indexing balances up to 512 nested interpolated strings.
Body checking permits up to 64 nested expression frames, including
interpolation calls and the expressions in their fields.

The emitter allows 65,536 intermediate operations, a 300,000-byte
literal pool and a 16 MiB staged image. It packs the image into the
workspace and calls `packed_write` after checking and relocation. A
write failure may leave a partial file.

## Implementation and verification

[The loader](main.oil) packs each source byte into the workspace and
records dependency order separately from the original source positions.
[The parser](statements.oil) checks constants
and nominal types before collecting signatures, checking bodies and
recording typed operations. It walks helper calls to reject cycles.
The [instruction emitter](x64.oil) measures code, then resolves addresses
after [PE layout](pe.oil). Oil writes all headers, sections, imports and
unwind records directly. Calls to Windows system APIs use the
[Win64 calling convention](https://learn.microsoft.com/en-us/cpp/build/x64-calling-convention?view=msvc-170)
with 32 bytes of shadow space. Main, each helper and the output routine have
separate `RUNTIME_FUNCTION` entries in `.pdata`. These point to aligned
unwind records after the literals in `.rdata`. The generator requires
no linker or Windows SDK.
The executable requires no C runtime. Output uses WriteFile on the standard
output handle, retrying partial writes. Only `packed_write` reports a
recoverable write error. Other output errors exit with status 2. Output is
raw bytes, including when redirected. Terminal display depends on the
console encoding.

Plain images import only GetStdHandle, WriteFile and ExitProcess from
KERNEL32. Input programs also use ReadFile and GetLastError. Programs
that access arguments additionally use GetCommandLineW,
[CommandLineToArgvW](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-commandlinetoargvw)
from SHELL32, [WideCharToMultiByte](https://learn.microsoft.com/en-us/windows/win32/api/stringapiset/nf-stringapiset-widechartomultibyte)
for UTF-8 conversion and LocalFree. They reserve 128 KiB of zero-filled
memory in the writable section for stable UTF-8 copies of all arguments.
Command-line quoting follows Windows conventions. File operations add
MultiByteToWideChar, CreateFileW and CloseHandle from KERNEL32.
`redirect` also uses GetFileType to reject device outputs such as NUL.
`file_info` checks the handle type and calls GetFileInformationByHandle.
Recoverable opens use GetLastError even in programs without reads.

### Private Oil calling convention

This convention is private to one generated image. Scalar results and
standalone options return the payload in RAX and a separate tag in RDX.
The tag is 0 for `ok` or `some` and 1 for `err` or `none`. Bare `none`
clears RAX. RAX holds a full-width integer, boolean, stable string
pointer or slice descriptor.
Passing a slice preserves its alias to the shared workspace. Both `match`
and `try` test EDX. If a result can carry an option, array, record or
enum, both arms use the value area. The shorter payload is padded with
zeros. An option success stores its value in the first word and its
`some` or `none` tag in the second, just like an option field in a record.
The outer result tag stays in RDX. When `try` changes the success type, its
error path moves the payload between RAX and the value area as needed.

For up to three parameters with scalar payloads, RCX, RDX and R8 carry
the arguments. R9 carries the caller's frame address for effectful
helpers. Result and option tags use the low byte of the
extra stack argument at caller RSP + 32, 40 or 48. The caller writes these
tags after evaluating every argument. The callee saves all payloads
before reusing RDX to copy tags into its own frame.

If any parameter uses the value area, or there are more than three
parameters, the caller saves each argument as it finishes evaluating it.
RCX points to the contiguous payload words and RDX to the corresponding
tag bytes. R9 still passes the service context. The callee copies the
payloads and any result or option tags into its own locals.

An array occupies consecutive words in index order. Even a single-element
array uses the value area for a computed result. A record occupies
consecutive words in field order. Each option element or field holds a
full payload word followed by a full tag word, including for `none`.
Every word is eight bytes and aligned to eight bytes. A fixed option
projection loads both words into RAX and RDX. Projecting an entire array
from a computed record copies words in increasing index order toward the
start of the value area. Constructors stage all words before evaluating
later fields or the base. Updates copy each override directly to its
field offset so inherited fields survive.

An enum occupies two to eight consecutive words. The payload starts in
the first word and the last word holds the zero-based variant index.
Unused words are zero. Dispatch tests each distinct tag at most once.
The last remaining tag needs no comparison. The first arm for a tag
copies its payload into local slots. A false guard jumps to the next
arm for that tag, which reuses the same words even if the guard computed
another enum in the shared value area. With a final wildcard, the last
failed guard for each uncovered tag and any unmatched tags branch to
the same body. A lone wildcard skips the tag load and payload copy.
Array operations, constructors and staged calls share a limit of
128 live argument words across nested expressions. For `array_with` the
compiler saves only the unchanged words (at most seven for unsigned
elements or six for options) while evaluating the replacement.
Both checked operations save all the words in index
order while evaluating the index. For `array_set` the compiler also saves
the index while evaluating the replacement. An unsigned 64-bit comparison
precedes scaling by eight or sixteen bytes. A successful option read
copies both words into the value area and clears EDX. A successful
`array_set` updates only the staged copy. A miss sets the error tag
in EDX and returns the index in RAX for an unsigned read or in the first
word of the value area for an option read or checked update.
A return using the value area copies the payload in ascending word order
to the corresponding area in the caller, separate from pending arguments
and locals.

Main and every helper use the same frame size. The base frame has 120 bytes
for outgoing arguments, service state and scratch space, 64 local words,
two banks of 64 temporaries and 192 tag bytes. Programs using arrays,
results with option successes, records, enums or helpers with more than
three parameters add 128 argument words and an eight-word value area,
then reserve 320 tag bytes. Declaring a record wider than eight words
expands the value area to 16 words for the whole image.
All frame sizes (1,848, 3,064 and 3,128 bytes) keep RSP aligned to 16 bytes at
calls. The shared writer uses a separate 72-byte frame. Images with up to
256 helpers reserve 1 MiB of stack, 257–512 reserve 2 MiB and 513–1,024
reserve 4 MiB. All initially commit one 4 KiB page. A chain of 1,024
helpers plus main uses at most 3,214,400 bytes including return addresses.

### Tests

Run `bootstrap/targets/windows/verify.sh` with Python 3 and Linux Oil.
The independent verifier checks [PE32+](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format)
sections, file and page alignment, directory bounds, import names,
unwind records, permissions, deterministic output and source rejection.
It deliberately damages and truncates temporary copies to verify that
invalid images fail inspection without execution.

The [portable checks](verify04.py) reuse the shared
[iteration](../../tests/native-iteration/), [enum](../../tests/native-enums/)
and [interpolation](../../tests/native-interpolation/) fixtures. They
compare native and lowered output, all 256 four-argument enum layouts
against equivalent concrete enums, and exact source locations for
119 rejections. They keep the original nested loop proof with a direct
helper call and omit callback-only programs and Linux result-use policy.
The capture checks include the entire 4 MiB buffer, failed commits,
preserved snapshots, evaluation order, early exits and arena exhaustion.

The project cases compare candidate locks with Python SHA-256 and the
committed counter and greeting locks. They check private helpers, passing
and failing tests, exact executable bytes against explicit files,
unlisted imports, invalid package graphs, unsafe paths, stale hashes and
malformed locks. A failed project build must leave the output absent.

It builds the current [Linux compiler](../../oil.oil) in a temporary
directory with the host seed and uses it to check the expected output
and exit status independently, including the [while loop stress test](../../while.oil).
For labeled constructors and updates it runs equivalent positional programs
on Linux with explicit bindings to preserve evaluation order. It compares both
checkers on direct divisor guards, range errors and calls across files.
For guarded differences it tests both arms of all four comparisons in
both operand orders, including equality and the unsigned endpoints.
It runs a Linux reference with explicit `wrap_sub` calls and checks that
those calls produce the same PE bytes as the proved subtractions.
Rejection tests check the operator location for reversed subtractions,
unrelated operands and proofs used after the guard ends.
The [native array suite](../../tests/native-arrays/) supplies all 36 valid
index positions, the 16-word argument and 64-slot local case, and the
window trace. The PE version calls the increment helper directly because
callbacks are unavailable. The verifier compares the matrix PE bytes
with equivalent positional records, checks plain and JSON diagnostics,
and exercises the last staged word and the first word beyond it. The
Linux-only `--must-use` rejection is outside the PE checks.

The [array update suite](../../tests/array-with/) checks the original
and updated values at all 36 positions. Computed and literal indices
must produce identical PE bytes. The [copy trace](../../tests/array-with/copy.oil)
calls `increment` directly on PE and retains the local named `array_with`.
Tests cover aliases, effects, nested replacements, loop transfers, private
and forward declarations, and the 128-word staging boundary.

The verifier compares `array_get` with [oarray](../../tools/oarray/)
on all 36 valid positions and 40 misses, including indices whose scaled
offset would wrap to zero. The [read trace](array-get.oil) checks the
order of effects, nested reads, unchanged aliases and `try` propagation
into a result carrying a record. Additional cases check helper precedence,
loop transfers, argument staging and result diagnostics.

For `array_set` the verifier compares all 28 valid positions and 35 misses
with `oarray`. The [update trace](array-set.oil) checks that a nested
replacement runs once on both paths and that the original and its alias
stay unchanged. The suite also tests `try` across result widths, helper
precedence, the 16-word argument and 64-slot local limits, and the last
staged index at word 128.

The option array tests compare the PE programs with independent expected
output and with [oarray](../../tools/oarray/) programs checked and run on
Linux. The three element types cover 30 fixed updates, 30 checked reads,
18 checked updates and 105 misses, including indices whose scaled byte
offset would wrap to zero. Literal and computed lengths and indices must
produce byte-identical images. Additional cases exercise contextual
`none`, nested updates, aliases, visible helpers, `try` across result
widths, and both sides of the 16, 64 and 128 word limits. The verifier
renames the three overriding helpers only for the lowerer, which reserves
the operation names.

The [private function example](../../tests/private-functions/main.oil)
uses direct calls in the PE suite. Its two `adjust` helpers have different
signatures and produce `22` and `42`. The verifier checks imports, explicit
input order, calls in split shared functions and diagnostics for invalid
uses. It compares the generated PE with one built using distinct shared
names.

The [range oracle](../../tests/ranges/verify.py) covers 768 outcomes near
zero, an interior interval and the maximum u64. The verifier compares
the packet and rate examples' PE images byte for byte with images built
using explicit `u64` ranges. Chains of 256, 257, 512, 513 and 1,024
helpers exercise both stack reserve transitions and all 16,384 parameter
slots. The verifier rejects a back edge from the last helper and a 1,025th
declaration. One image fills the source, operation and literal limits at
once and branches to the end of main. Tests also cover
both tags of all 16 scalar result pairs and mixed scalar and nominal results,
the [shared Linux typed result diagnostics](../../tests/typed/fail/expected.tsv)
for this subset, all eight combinations of three result tags,
the last temporary tag slot, early errors in nested value blocks and
folds, and diagnostic positions in later files. The
[shared record fixtures](../../tests/records) cover positional constructors,
projections with effects, bounded fields, branches, nested calls and folds.
The Windows cases trace effects in nested constructors and updates, check
copies and fully overridden bases, and rotate all eight fields through a
fold. They reject misplaced or mistyped bases, mixed, duplicate, unknown or
missing labels and values that violate the named field's type or bounds.
Additional tests reach the last record, parameter, local and argument slots.
The [record option suite](../../tests/record-options) exercises all 79
ordered layouts with at least one option, along with scalar controls.
The verifier runs the concrete effects, updates, guards and nested
payload cases, checks the 128th staged word and rejects word 129.
The [portable limit case](../../tests/portable/record-option-limits.oil)
fills all 64 local slots and uses a seven-word record in both result arms.

The [generic record matrix](../../tests/generic-records/verify.py) uses
the final nominal slot for all 256 ordered scalar substitutions. The
[generic option matrix](../../tests/generic-options/verify.py) compares
all 81 layouts with concrete declarations byte for byte. Each merge
uses 16 argument words and 64 local slots. Further cases compare generic
and concrete pairs, test staging words 128 and 129, and check plain and
JSON errors against the native compiler's byte offsets. The verifier
also runs the [result matrix](../../tests/parametric/verify.py) through
generic helpers and checks both tags of all 16 scalar pairs.

For each width from seven through sixteen words, the verifier compares a
generic record with its concrete equivalent byte for byte. It checks each
return copy's source and destination offsets, the frame size in the unwind
table and both directions of `try` across storage layouts through fifteen
words. The [route example](route.oil) checks a sibling import and a named
error. Other cases use the final nominal slot with four type arguments
in both result arms and fill the 16 argument words and 64 live slots.

The [enum fixtures](../../tests/variants) cover scalar and record payloads,
including [eight-word values](../../tests/variants/pass/wide.oil).
Generated programs exercise one to eight arms in different orders and
trace the evaluation of each subject. The PE verifier checks tag loads,
conditional branches and common exits in the rate example. It rejects
corrupted tags and jumps without running the damaged code.
The [shared guard suite](../../tests/match-guards) checks evaluation order,
nested matches, loop transfers, bounds and diagnostics. Its generated
case interleaves eight variants with seven-field payloads at the 64-slot
limit. Extra cases overwrite the value area in a guard and reuse the
last local slot across successive matches.
The [wildcard suite](../../tests/wildcards) checks all 216 combinations
of tag, guard outcome and number of open guard chains. It also exercises
nested matches at the slot limit, guard proofs, loop exits and invalid
patterns. Windows reports a missing stdout effect by name. The verifier
checks wildcard rejection with both scalar and enum result payloads.

The [signed integer suite](../../tests/signed-native/) supplies arithmetic
and comparison cases, guard proofs, the 8,192-parameter test and rejection
locations. The verifier runs the arithmetic matrix both in groups and
as a single program. It checks that two programs beyond the Linux
8,192-entry signature tables compile on PE, which stores an interval and
type in each parameter row. The flow case sends the same signed output
directly to stdout. Additional cases exercise signed
fields alongside narrow unsigned fields, calls with effects and grouped guards.

The [constant suite](../../tests/const/) covers every pair of operators,
full-width arithmetic, exact error locations and literal-equivalent PE
images. A second test loads a chain of 2,048 files with one constant per
file. Its PE must equal the one built from a single literal. The verifier
replaces decimal operands in the
[field guard matrix](../../tests/field-guards/verify.py) with named
constants for the comparisons and bounds. Both that matrix and the
[option interleave case](../../tests/option/pass/interleave.oil) retain
their generic declarations.

The [constant folding oracle](../../tests/constant-folding/) checks all
468 valid combinations of the eight unsigned operators and operands from
0 to 7. Each result must work in a constant, in range bounds and as the
exact return value of an inline expression. The verifier compares the PE
bytes with a version that uses literal bounds and keeps the runtime
operations. Two calls print markers before returning full-width operands
to check evaluation order. The 173 rejection cases include the 44 invalid
combinations in both constants and function bodies, unsafe wider ranges,
and 54 imported failures. The verifier checks the diagnostic and byte
offset for each failure and ensures a rejected build leaves no executable.

The [option tests](../../tests/option) fill all 64 live slots, exercise
register and staged arguments, and compare PE images with equivalent
`ok(value)` and `err(0)` programs. The verifier compares rejection reasons
and byte offsets with Linux for the supported syntax. Cases using
exports fail earlier in the Windows parser.

For results with option successes, the verifier builds five programs
both directly and with a concrete record wrapping the option. Linux runs
the record versions as references. Wine runs both versions and checks
their output and exit status. The tests distinguish `none` from zero,
`false` and empty bytes, propagate full-width errors across result widths,
and reach the 16-word argument, 64-slot local and 128-word staging limits.
Rejections check plain and JSON diagnostics and the first word past each limit.

Python models bit counts, overlapping copies, scan results and slice mutations.
When `/dev/full` is available, the suite forces output failures and
checks the platform-specific error codes as well.
When available, `llvm-readobj` also checks the number of runtime functions
in each image. Set `QEMU_AARCH64` to a user-mode emulator on x64 to rebuild
both generators with both Linux seeds and compare the resulting PE bytes.
With `wine` on PATH or `WINE` set to the executable, the verifier runs
the images in a temporary prefix and checks output and status. It compares
two successive Windows self-builds against the Linux-generated PE, then
uses the last Windows stage to compile the packet example and to compile
and run the temperature, rate, label and portable option field examples,
[guard trace](../../tests/match-guards/pass/order.oil),
[wildcard trace](../../tests/wildcards/pass/order.oil), imported protocol,
imported generic records, private helpers, constant chain, word counter
and host I/O test. It checks exclusive creation, Unicode paths, missing inputs,
later-file diagnostics and the combined source-size boundary.
Both Linux hosts and the rebuilt Windows generator check JSON output
for the generator itself, escaped paths, imports and later-file errors.
The same Windows stage builds `oil-linux.exe` from `oil.oil` and checks
its PE bytes against the Linux-generated image. The verifier runs this
compiler under Wine on stdin and named inputs. It compares both rebuilt
Linux compiler ELFs, an imported program and its source map, and JSON
diagnostics for missing files and imports against Linux results.

To prepare a self-contained suite for Windows x64, choose a new directory
on Linux and run the following command from the repository root.

```sh
bootstrap/targets/windows/verify.sh --bundle oil-windows-tests
```

For a full regeneration on Linux x64, set `QEMU_AARCH64` to the
`qemu-aarch64` executable and `WINE` to Wine. Both verifiers create
private prefixes. The six generator sources are always compiled in
the order used in [the self-build](#rebuild-the-generator).

```sh
(
    set -eu
    (cd bootstrap && sha256sum -c SHA256SUMS)
    export QEMU_AARCH64="$(command -v qemu-aarch64)"
    export WINE="$(command -v wine)"
    test -x "$QEMU_AARCH64" && test -x "$WINE" || exit 1
    out=$(mktemp -d)
    bootstrap/tests/pe-json/verify.sh --both --require-wine
    bootstrap/targets/windows/verify.sh --bundle "$out/windows"
    sha256sum "$out/windows/oil-pe.exe" "$out/windows/oil-linux.exe"
)
```

Copy that directory to a writable location on Windows. In Command Prompt,
run `verify.cmd`. The script rebuilds the bundled `oil-pe.exe` twice,
compares JSON success and failure output byte for byte, then reproduces
`oil-linux.exe` and both Linux ELF compilers. It compiles
the temperature, rate, label and portable option field examples, guard
and wildcard traces, imported protocol, imported generic records, private
helpers and word counter. The third stage also rebuilds 13 programs with
array fields, including the imported route example, and 16 standalone
generic programs, 31 unsigned and 12 option array programs, the five
option result programs and their record equivalents, `singletons.oil`, `controls.oil`,
`operands.oil` and `differences.oil`. It compares diagnostics for
119 standalone unsigned arithmetic cases, 39 guarded subtraction cases,
203 unsigned array cases, the shared generic cases, 39 option result cases and
15 private function rejections. It checks both plain and JSON diagnostics
for 111 additional option array rejections and 23 array field rejections.
It also checks exclusive output, rebuilds seven portable examples, and
regenerates the counter lock before building and running the application
and its tests.

The script checks each exit code and uses `fc.exe /b` to compare raw
bytes. Some Wine versions return status 2 for this switch. In that case
the bundled [Oil comparator](binary-equal.oil) checks the reference file
against redirected stdin, including NUL and line endings. Its self-test
checks equal input, a same-length mismatch and both length mismatches.
Reference files for this fallback are limited to 4 MiB.
The script exits with status 0 on success. On a mismatch it exits with
status 1 and leaves the `actual` directory for inspection. Remove that
directory before retrying.

The bundle includes `records.exe`, `narrow.exe`, `differences.exe`, `temperature.exe`, `enums.exe`,
`guards.exe`, `wildcards.exe`, `options.exe`, `record-options.exe`,
`record-option-limits.exe`, `wide-results.exe`, `typed-results.exe` and `option-results.exe`,
their sources and their expected output in the corresponding `.bin` files.
The other bundled cases cover the no-argument programs and
`quoted-args.exe "" "two words"`. The latter must preserve
an empty first argument and a space in the second and exit with status 2.
The Linux verifier adds Unicode and long arguments and device errors
such as `/dev/full`. With Wine enabled it also runs the generated command file.

### Native Windows verification over SSH

From a trusted Linux checkout run this against a configured OpenSSH alias
for an x64 Windows machine with a known host key and noninteractive login.

```bash
python3 -IB bootstrap/targets/windows/verify-ssh.py WINDOWS_HOST
```

The [runner](verify-ssh.py) builds a fresh test bundle on Linux, adds
the [portable cases](../../tests/portable/windows.py) and the
[JSON diagnostics](../../tests/pe-json/windows.py), and sends it via
SFTP. The Windows SSH and SFTP sessions must use the same user profile
with SFTP starting at its root. It needs Windows PowerShell, .NET ZIP support,
cmd.exe, findstr.exe and fc.exe. No compiler installation is needed.

The runner compares the archive SHA-256 before extraction. It checks
all three command exit codes and their expected completion lines. It
removes its random directory under the user's local temporary directory
on success or failure. If disconnected during cleanup, use the directory
name in the SFTP log to inspect any remaining files.
