# oarray

`oarray` is an opt-in, freestanding Oil-to-Oil prototype for short,
fixed-size value arrays. It reads one program on stdin, checks it, and
writes ordinary Oil to stdout. **The checked-in seeds do not parse the
array syntax.** Compile the lowered source with an existing Linux seed.

## Try the channel example

Run from the repository root with Bash on Linux x64. Set `target=linux-arm64`
on Linux ARM64. The temporary directory supplies new output paths.

```bash
set -euo pipefail
target=linux-x64
tmp=$(mktemp -d)
dir=bootstrap/tools/oarray
"$dir/build.sh" "$tmp/oarray" "$target"
"$tmp/oarray" < "$dir/example.oil" > "$tmp/channels.oil"
"bootstrap/seeds/oil-$target" check "$tmp/channels.oil"
"bootstrap/seeds/oil-$target" build "$tmp/channels.oil" -o "$tmp/channels"
"$tmp/channels"
```

[The program](example.oil) folds seven routed samples into four totals.
First it disables channel 2 on a copy of the mask. Reusing the original
mask restores that channel. An invalid final route propagates through
`try` and the caller reports it.

```text
11 15 0 2
11 15 65 2
invalid channel 4
```

## Array expressions

```oil
const SIZE: u64 = 3;

fn revise(a: [u64; SIZE], i: u64) -> result<[u64; SIZE], u64> {
    let old = try array_get(a, i);
    array_set(a, i, sat_add(old, 1))
}

fn main() -> unit needs { stdout } {
    let a = [10, 20, 30];
    let b = array_with(a, SIZE - 1, 40);
    print(a[2]);
    match revise(b, 2) {
        ok(next) { print(next[2]) }
        err(index) { print(index) }
    }
}
```

This prints `30` and `41`. The length and element type are both part of
the value's type. Arrays can cross internal calls, return from branches,
be copied into new bindings, and accumulate in a fold. A literal infers
its type and length from its expressions. Every element must have the
same scalar type. A final comma is allowed.

| Form | Result | Check |
| --- | --- | --- |
| `[T; N]` | Array type | `T` is `u64`, `i64` or `bool`, `N` is 1 through 8 |
| `[x, y, z]` | `[T; 3]` | One to eight homogeneous elements |
| `a[K]` | `T` | Constant `K` must be less than `N` |
| `array_with(a, K, x)` | `[T; N]` | Same bound, replacement must have type `T` |
| `array_get(a, i)` | `result<T, u64>` | `ok(value)` or `err(i)` |
| `array_set(a, i, x)` | `result<[T; N], u64>` | `ok(copy)` or `err(i)`, for lengths 1 through 7 |

Indices are zero-based. Sizes and constant indices use Oil's
[checked unsigned constant expressions](../../tests/const/), including
module constants, parentheses and arithmetic. Overflow, underflow and
zero divisors are errors. A local binding, even one initialized with a
literal, requires the dynamic form. Dynamic indices use the full `u64`
range. An out-of-bounds dynamic access returns the offending index even
if the caller supplied a literal.

Both updates leave the original unchanged. Literal elements and call
arguments run once in source order. This includes the replacement value
on a failed dynamic update. Use `match` or `try` to handle a dynamic result.
The prototype adds no implicit fallback or mutation.

## Signed elements

[The signed example](signed.oil) moves a sensor reading one step toward
zero on a copy and returns the new reading. Use `signed.oil` in place of
`example.oil` in the commands above. Both signed limits fit in one word.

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
- Each array becomes a concrete record with one field per element.
  A constant read becomes a field projection. An update helper applies
  a labeled record update to the evaluated base. Dynamic helpers compare
  the index to each valid slot, then return `err(index)` on a miss.
  Generated code needs no workspace storage, slices or native effects.
- The [record and payload limits](../../README.md#records-and-tagged-values)
  apply. Eight elements fit a record, but a result or enum payload can
  hold only seven words alongside its tag. Length eight supports
  `array_get` and `array_with`. Nested arrays, array fields inside records,
  whole-array equality, generic type arguments containing arrays and
  exported array signatures are unsupported.
- Input and output each fit in 4 MiB. Input has a 262,144-token limit.
  Discovery reserves 24 array types and one signed payload record out
  of 256 nominal slots, leaving 231 user types.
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
evaluator, expression stack and type checks. It records edits by token
span, using a fixed nominal slot per array type. This lets the receiver
be any array expression, including a call, match payload or fold state.
[The renderer](emit.oil) copies untouched source spans and emits only the
types and helpers the program uses. Comments inside replaced type or
constant-index spans can disappear. [The driver](main.oil) discards the
first pass's compiler state and checks the exact rendered bytes with
the array extensions disabled. Keep the continuation slots and workspace
layout in sync with the compiler when changing the checker.

## Verify

Run `bootstrap/tools/oarray/verify.sh` with Bash and Python 3. It
builds both Linux targets, compares the tool images from the seed and
a fresh compiler build, checks ELF layouts, and builds and runs the
examples. On x64 set `QEMU_AARCH64` to a local user-mode emulator to run
ARM64 as well. On ARM64 use `QEMU_X86_64`. With an emulator it compares
both seeds' images for each target and both tools' output and diagnostics.

[The tests](verify.py) cover all 108 slots across 24 array types, dynamic
misses at the length and the largest `u64`, evaluation order, immutable
copies, signed limits, guarded matches, folds and resource limits.
The lowered programs pass `--strict-borrows --must-use`. Rejection tests
check the full diagnostic and byte offset, including changes to the
signed example, and require empty stdout.
They also check that the compiler's source passes through byte for byte,
confirm the raw examples are rejected by the seeds and force a failure
during the final plain Oil check.
