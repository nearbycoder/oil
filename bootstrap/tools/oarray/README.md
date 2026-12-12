# oarray

`oarray` is an opt-in, freestanding Oil-to-Oil prototype for short,
fixed-size value arrays. It reads one program on stdin, checks it, and
writes ordinary Oil to stdout. Compile the lowered source with a Linux
seed, even if that seed predates native `array_get`.

## When to lower

The Linux compiler built from [source](../../oil.oil) and `oarray` both
accept [fixed arrays](../../tests/native-arrays/) of type `[u64; N]`
for lengths 1 through 8.

- Use `a[K]` to read a slot and [`array_with(a, K, x)`](../../tests/array-with/)
  to replace it on a copy. Use literals or module constant expressions
  for the length and `K`. An out-of-bounds fixed index fails at compile time.
- Use `array_get(a, i)` for any `u64` index, including a loop variable.
  Both paths evaluate the receiver and then the index, each exactly once.
  The result is `ok(value)` for a valid slot and `err(i)` otherwise, preserving
  all 64 bits. Even `array_get([42], 1)` returns `err(1)`. Handle the
  `result<u64, u64>` with `match` or propagate the error with `try`.
- Use [`array_set(a, i, x)`](../../tests/array-set/) for a checked update
  with a runtime index. For one to seven words it returns
  `result<[u64; N], u64>` and leaves the original array unchanged.

Both paths also accept [arrays of scalar options](../../tests/option-arrays/).
Each option takes two words, so a checked read can address one of four
elements. A checked update can return up to three elements plus a tag.

Lower the program for local constant aliases in fixed indices, additional
element types or arrays in other result shapes or enums.
The [limits below](#array-expressions) apply. The compiler gives visible
functions and callbacks precedence over `array_get`, `array_with` and
`array_set`. The tool reserves all three names.

## Run the examples

Run from the repository root with Bash on Linux x64 or ARM64. Lower all
five examples, then build the weather station directly with a fresh
compiler and compare its output with the lowered version.

```bash
set -euo pipefail
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
dir=bootstrap/tools/oarray
oil=bootstrap/seeds/oil-$target
"$dir/build.sh" "$tmp/oarray" "$target"
for name in example frame signed options records; do
    "$tmp/oarray" < "$dir/$name.oil" > "$tmp/$name.oil"
    "$oil" check --strict-borrows --must-use "$tmp/$name.oil"
    "$oil" build --strict-borrows --must-use "$tmp/$name.oil" -o "$tmp/$name" --target "$target"
    "$tmp/$name" | tee "$tmp/$name.txt"
done
"$oil" build bootstrap/oil.oil -o "$tmp/current" --target "$target"
"$tmp/current" check --strict-borrows --must-use "$dir/frame.oil"
"$tmp/current" build --strict-borrows --must-use "$dir/frame.oil" -o "$tmp/native" --target "$target"
"$tmp/native" > "$tmp/native.txt"
cmp "$tmp/frame.txt" "$tmp/native.txt"
```

[The channel example](example.oil) folds seven samples into two banks of
two channels. It disables the first channel of the last bank on a copy
of the mask. The local bindings `last_bank` and `first_channel` select slot 2.
Reusing the original mask restores that channel. An invalid final route
propagates through `try` and the caller reports it.

```text
11 15 0 2
11 15 65 2
invalid channel 4
```

[The weather station](frame.oil) sends two temperature and humidity
samples after a two-word header. A fold uses `try array_get(frame, i)`
to compute the XOR checksum. A fixed update puts it in the last word.
The receiver prints the latest humidity and detects a flipped bit in
the second packet. The sender still has its original zero checksum.

```text
station 7 latest humidity 55%
bad checksum
checksum 0 -> 49
```

[The signed example](signed.oil) exercises both signed limits and a
dynamic read past the end. See [Signed elements](#signed-elements).

```text
-3
9223372036854775806
-9223372036854775807
invalid channel 3
0
-9223372036854775808
```

[The optional samples example](options.oil) clears each channel on a
copy. An empty channel is a successful read. An invalid channel returns
its index. The original last sample retains all 64 bits.

```text
0 -> empty
empty -> empty
42 -> empty
invalid channel 3
original 18446744073709551615
```

[The batch example](records.oil) seals a copy of each selected batch and
reports its average. The record's count is always positive. The original
last batch remains open and retains its earlier total and count.

```text
sealed 12
sealed 8
invalid batch 2
open 7
```

## Array expressions

This example needs lowering for the local index `last`. Replace both uses
of `last` with `SIZE - 1` to compile directly.

```oil
const SIZE: u64 = 3;

fn revise(a: [u64; SIZE], i: u64) -> result<[u64; SIZE], u64> {
    let old = try array_get(a, i);
    array_set(a, i, sat_add(old, 1))
}

fn main() -> unit needs { stdout } {
    let a = [10, 20, 30];
    let last = SIZE - 1;
    let b = array_with(a, last, 40);
    print(a[last]);
    match revise(b, 2) {
        ok(next) { print(next[last]) }
        err(index) { print(index) }
    }
}
```

This prints `30` and `41`. The length and element type are both part of
the value's type. Arrays can cross internal calls, return from branches,
be copied into new bindings, and accumulate in a fold. A literal infers
its type and length from its expressions. Every element must have the
same type. A final comma is allowed.

| Element type `T` | Words per slot | Literals and fixed access | `array_get` | `array_set` |
| --- | --- | --- | --- | --- |
| `u64`, `i64`, `bool` | 1 | 1–8 | 1–8 | 1–7 |
| `option<u64>`, `option<bool>`, `option<bytes>` | 2 | 1–4 | 1–4 | 1–3 |
| Nongeneric record of width `W` | 1–8 | `N × W ≤ 8` | `N × W ≤ 8` and `W ≤ 7` | `N × W ≤ 7` |

| Form | Result | Check |
| --- | --- | --- |
| `[T; N]` | Array type | Constant `N` must fit the element type's limit |
| `[x, y, z]` | `[T; 3]` | All three elements have type `T` |
| `a[K]` | `T` | Constant `K` must be less than `N` |
| `array_with(a, K, x)` | `[T; N]` | Same bound, replacement must have type `T` |
| `array_get(a, i)` | `result<T, u64>` | `ok(value)` or `err(i)` |
| `array_set(a, i, x)` | `result<[T; N], u64>` | `ok(copy)` or `err(i)` when the array fits in seven words |

Indices are zero-based. Dynamic indices use the full `u64` range.
An out-of-bounds dynamic access returns the offending index even if the
caller supplied a literal.

Both updates leave the original unchanged. Literal elements and call
arguments run once in source order. This includes the replacement value
on a failed dynamic update. Use `match` or `try` to handle a dynamic result.
The prototype adds no implicit fallback or mutation.

## Record elements

```oil
record Batch(total: u64, count: u16[1..=1000], sealed: bool);

fn average(batches: [Batch; 2], index: u64) -> result {
    let batch = try array_get(batches, index);
    ok(batch.total / batch.count)
}
```

Each batch occupies three words. Both `batches[0].count` and the checked
read above preserve the declared range 1 through 1000. For additional
guard proofs, bind the record once and compare a field of that binding.
Repeated fixed reads are separate helper calls.

- Declare the record before using it. Its integer fields can be signed,
  narrow or ranged. Booleans occupy one word and each scalar option
  occupies two, including its tag. A pair of four-word records fills
  the array and allows fixed updates and dynamic reads. A single
  eight-word record permits only fixed reads and updates.
- The exact record name and length determine the array type. For
  `record A(v: u64);` and `record B(v: u64);`, the types `[A; 1]`,
  `[B; 1]`, `[u64; 1]` and `A` are all distinct. Both update forms
  require the original record type. A successful `array_get` returns
  that record directly.
- The seeds accept only simple fields in a nongeneric record. The
  lowerer gives each array type a private storage record with the
  element fields repeated in order. It emits the checked numeric
  bounds so storage declarations can precede named constants. Typed
  helpers receive complete values, copy fields from their parameters
  and reconstruct the declared record on reads. Generic records,
  enums and arrays as elements remain unsupported.

## Inline option elements

```oil
let labels: [option<bytes>; 3] = [none, some(""), some("ready")];
let changed = array_with(labels, 2, none);
let sample: result<option<bytes>, u64> = array_get(changed, 1);
match sample {
    ok(value) {
        match value {
            some(s) { print(len(s)) }
            none { print("empty slot") }
        }
    }
    err(index) { print(index) }
}
```

This prints `0`. Index 1 contains an empty string. Index 2 would yield
`ok(none)` and index 3 would yield `err(3)`. The index check and the
option have independent tags. A `try` binding on the read propagates
only the index error and leaves an option to match.

- An option occupies two words inline in the generated record, even
  when absent. `some(0)`, `some(false)` and `some("")` are present values.
  Literals and replacements require the exact option type. Wrap a
  scalar explicitly with `some` and use `match` to extract it.
- As in [Oil options](../../tests/option/), bare `none` needs an expected
  type. An annotation, parameter, return type or preceding element can
  supply it. `[some(0), none]` infers `[option<u64>; 2]`. Annotate
  `[none, some(0)]` because inference proceeds from left to right.
  Both update operations take the replacement type from the receiver.
- The Linux seeds support [native option fields](../../tests/record-options/).
  They also support [optional successes](../../tests/result-options/)
  in `result<option<T>, u64>` for concrete `u64`, `bool` or `bytes`.
  [options.oil](options.oil) uses local fixed-index aliases that require
  lowering. With module constants it can run directly. When lowering an optional
  success, the transform puts the option in a private one-field record
  and projects it on reads of the `ok` or `try` binding. Each payload
  type has a distinct wrapper, separate from a length-one array and any
  user record. The generated program uses ordinary native records and
  results. The transform adds no general support for nested tagged types.
- Direct `bytes` arrays, signed, narrow or ranged option payload types,
  nested options, options of arrays, and option-valued result errors
  remain unsupported. An option success requires an exact `u64` error.

## Checked sizes and fixed indexes

The length in `[T; N]`, the index in `a[K]` and the second argument to
`array_with` use Oil's [unsigned constant evaluator](../../tests/const/).
For example, these expressions from the weather station select a
seven-word record, field 6 for the checksum and field 5 for humidity.

```oil
const HEADER: u64 = 2;
const FIELDS: u64 = 2;
const SAMPLES: u64[1..=2] = 2;

fn latest(raw: [u64; HEADER + SAMPLES * FIELDS + 1], check: u64) -> u64 {
    let frame = array_with(raw, HEADER + SAMPLES * FIELDS, check);
    frame[HEADER + (SAMPLES - 1) * FIELDS + 1]
}
```

- Declare `u64` constants before functions and before any other constant
  or enum that uses them. A name denotes its exact value even when the
  declared range is wider. Self-references, forward references in
  initializers and shadowing are errors.
- Use decimal literals, constants and parentheses. From lowest to highest
  precedence the binary operator groups are `|`, `^`, `&`, `+ -`, and
  `* / %`. Operators within a group associate left. Division truncates.
  Calls, comparisons and negative operands are unavailable.
- Fixed reads and `array_with` also accept unsigned `let` bindings whose
  initializers use only those expressions and earlier such bindings in
  scope. For example, `let mask = 7; let k = 10 & mask;` selects slot 2
  in `a[k]`. The tool computes the exact value even when Oil infers a
  wider range. Array lengths and integer range endpoints still require
  literals or module constants and expressions built from them.
- Use `array_get` or `array_set` for parameters, loop variables, match
  payloads, `try` bindings and values derived from calls or control flow.
  Even a guard that narrows a variable to one value leaves it dynamic.
  The original `let` stays in the output and must pass Oil's usual
  arithmetic and type checks independently of the index proof.
- Every intermediate must fit in `u64`, even on an `i64` array. For
  `MAX = 18446744073709551615`, `(MAX + 1) % 8` fails at `+`.
  Subtraction below zero, multiplication overflow, and division or
  remainder by zero also fail at the operator. An oversized decimal
  fails at its first digit.
- The final length must be positive and fit the element type's
  eight-word storage budget. A fixed index must be 0 through
  `N - 1`. Bounds errors point to the first token
  of the expression. For example, `a[(N - 1) + 1]` fails at `(`.
  Equivalent expressions select the same slot and share the same
  update helper. Fixed reads and updates use the selected fields
  directly, with no runtime index argument.
- A program can declare 2,048 constants. Each expression can have 512
  pending operators and opening parentheses combined. Referencing an
  earlier constant uses its computed value and takes no extra stack depth.

## Signed elements

[The signed example](signed.oil) moves a sensor reading one step toward
zero on a copy and returns the new reading. Both signed limits fit in one word.

```oil
let original = [0, 9223372036854775807, -9223372036854775808];
let calibrated = array_with(original, 0, -4);
let sample: result<i64, u64> = array_get(calibrated, 2);
```

- A negative decimal, including `-0`, supplies signed context. Earlier
  bare decimals in the same literal can take that type. All-positive
  literals default to `u64` unless a type such as `[i64; 3]` supplies the
  context. A signed array also gives its replacement value signed context.
  Unsigned locals, named constants and computed unsigned values never
  convert implicitly. Every signed decimal must fit the
  [native range](../../tests/signed-native/).
- A direct comparison such as `if a[0] < 0` proves that `a[0] + 1` fits
  in that branch. The proof applies only to that slot of that binding.
  For dynamic reads, guard the value bound by `match` or `try`. An
  unguarded read has the full element range. Indices remain unsigned.
- The seeds accept a signed record field but reject a direct signed
  result payload. For `result<i64, u64>`, the lowerer wraps successful
  values in a private one-field record and projects the field wherever
  the success binding is read. This preserves the full `i64` and keeps
  `err(index)` unsigned. The record is distinct from `[i64; 1]`.
  Other signed scalar result and option payloads remain unsupported.

## Checks and limits

- Input is a single self-contained program with `fn main() -> unit`.
  Bundle dependencies first. Imports and models are unsupported. The
  operation names and identifiers beginning with `Oarray` are reserved.
- Each array becomes a concrete record. A constant read projects one
  field or reconstructs a record from its fields. An update helper applies
  a labeled record update to the evaluated base. Dynamic helpers compare
  the index to each valid slot, then return `err(index)` on a miss.
  Generated code needs no workspace storage, slices or native effects.
- The [record and payload limits](../../README.md#implementation-boundaries)
  allow eight words in a record and seven in a result or enum payload.
  A full eight-word array supports `array_with` and, for elements of
  up to seven words, `array_get`. It cannot be returned by `array_set`
  or carried in a result or enum.
  Nested arrays, array fields inside records,
  whole-array equality, generic type arguments containing arrays and
  exported array signatures are unsupported.
- Input and output each fit in 4 MiB. Input has a 262,144-token limit.
  Discovery reserves 24 array types and one signed payload record out
  of 256 nominal slots, leaving 231 slots. Input containing the
  token pairs `option <` or `some (` also reserves 12 option array types
  and three payload records, leaving 216 slots. User records, enums
  and each distinct record array type share the remaining slots.
  The usual 16 flattened argument words, 64 live slots and other
  compiler budgets still apply. Generated declarations count in the
  final check.
- Success exits 0. Usage, input, check and I/O failures exit 2. Source
  diagnostics end with a zero-based byte offset on stderr. For example,
  `a[3]` on a length-three array reports `array index out of bounds` at
  the index. A `lowered Oil:` prefix locates a final-check error in the
  generated program. Both checks finish before the first output byte.
  A write failure can leave partial output.

## How it works

[build.sh](build.sh) uses Bash, the host seed and
[ocheck's extractor](../ocheck/prepare.oil) to build a private copy of
the single-program checker from [the compiler](../../oil.oil). It renames
parser functions and the error reporter in temporary build input.
Only the resulting executable is needed to lower a program. It runs no
subprocesses and never executes submitted code.

[The first pass](arrays.oil) uses the compiler's lexer, scopes, constant
evaluator, expression stack and type checks. Edits use token spans so
the receiver can be any array expression, including a call, match
payload or fold state. The pass allocates nominal slots from the high
end of the table for each new pair of record type and length.
The compiler allocates user declarations from the low end, including
an enum whose variants are still being checked.
After Oil checks an unsigned `let`, the pass evaluates a constant
initializer once and saves its value alongside the declaration token.
The 64 pairs occupy cells 4130604 through 4130731 during discovery.
Only live entries participate in index lookup. Every new binding clears
the entry for its slot, including on a forward-call restart.
Cells 4130732 through 4130734 track the first private result record,
the record array count and the end of the user declaration slots.
The unused upper token table holds edits, record array layouts,
expression starts and helper usage. A fixed record read can insert a
helper prefix at the same token as a literal or update edit.
[The renderer](emit.oil) copies untouched source spans and emits only the
types and helpers the program uses. Comments inside replaced type or
constant-index spans can disappear. [The driver](main.oil) discards the
first pass's compiler state and checks the exact rendered bytes with
the array extensions disabled. Keep the continuation slots and workspace
layout in sync with the compiler when changing the checker.

## Verify

Run `bootstrap/tools/oarray/verify.sh` with Bash and Python 3. It
builds temporary compilers and tools for both Linux targets, checks
byte-for-byte compiler rebuilds and validates ELF layouts. On x64 set
`QEMU_AARCH64` to a local user-mode emulator to run ARM64 as well. On
ARM64 use `QEMU_X86_64`. With an emulator it compares both seeds' images
per target and both tools' output and diagnostics. Otherwise only the
host binaries run.

For the weather station and two generated programs, the fresh compilers
check, build and run both the original program and the lowered records
and helpers. The tests compare stdout with the seed-built lowered program
and independent expected output. They cover all 36 `u64` slots, misses at
the length, 2³², 2⁶³ and the largest `u64`. A nested `array_get` selects
an index while an eight-word receiver is live. Its trace checks evaluation
order, single execution and early exit through `try`. Selected invalid
reads must give the same diagnostic and byte offset on both paths.

[The tests](verify.py) check all 64 ordered pairs of constant operators
with both explicit groupings and with ordinary precedence, using module
constants and local aliases. For each case they compute the slot
independently in Python, run the program and compare its lowered source
byte for byte with the literal version. They exercise chains of 64 local
bindings, slot reuse across scopes, the constant table and nesting
limits, intermediate overflow, and mutations of the weather station frame.
They also cover all 138 slots across 36 scalar and option array types, dynamic
misses at the length and the largest `u64`, evaluation order, immutable
copies, signed limits, guarded matches, folds and resource limits.
For a standalone `result<option<bool>, u64>` they run the native
version and the lowered wrapper with the seeds and fresh compilers.
Each must distinguish `some(false)`, `none` and `err(0)`.
They test all eight presence patterns of three optional booleans inside
an enum in both result arms. They also distinguish a missing value from
zero, false, empty bytes and an invalid index.
For records they compare all fields after updating each of 56 slots
across the 20 possible width and length pairs. They check same-layout
type mismatches, signed and unsigned endpoints, option fields inside
an enum and result, and collisions at the last nominal slot.
The lowered programs pass `--strict-borrows --must-use`. Rejection tests
check the full diagnostic and byte offset, including changes to the
signed example, and require empty stdout.
They also check that the compiler's source passes through byte for byte,
confirm the native compiler rejects the four examples with non-`u64`
elements and force a failure during the final plain Oil check.
