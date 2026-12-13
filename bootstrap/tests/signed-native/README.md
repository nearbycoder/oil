# Checked native `i64`

The full range of the native signed word runs from `-9223372036854775808`
through `9223372036854775807` inclusive. An `i64` occupies one word.
[`i8`, `i16` and `i32`](../signed-narrow/) use the same storage with
narrower compile-time bounds.
Parameters, return values, local bindings and concrete record fields can
also specify an inclusive interval such as `i64[-500..=500]`. The endpoints
are decimal literals with an optional minus sign. The
[temperature example](temperature.oil) checks corrections and clips the
result to the allowed interval.

```oil
fn adjust(x: i64[-500..=500], delta: i64[-20..=20]) -> i64[-520..=520] {
    x + delta
}

fn increment(x: i64) -> i64 {
    if x < 9223372036854775807 { x + 1 } else { x }
}
```

## Rotate a point in two cells

[coordinates.oil](coordinates.oil) stores `(-12, 7)`, takes a quarter
turn to `(-7, -12)` and prints the new coordinates. The function reads
both inputs before writing and refuses to negate the minimum signed word.
The two cells stay intact on failure. Run it from a 0.4.1 checkout on Linux x64.

```sh
work=$(mktemp -d)
oil=bootstrap/seeds/oil-linux-x64
source_file=bootstrap/tests/signed-native/coordinates.oil
"$oil" check --json --checked "$source_file"
"$oil" build --checked "$source_file" -o "$work/turn"
"$work/turn"
```

The [interactive version](https://nearbycoder.github.io/oil/lab/?example=turn)
uses signed reads and writes with the Wasm compiler. All self-hosted
targets use [the same storage](../../README.md#signed-workspace-cells).
For example, `let n: i8 = put_cell_i64(0, 1 - 3);` proves the result is
`-2`. A subsequent `cell_i64(0)` requires a fresh range check before use
as an `i8` because other writes can change the bits.

## Literals and control flow

* A minus sign followed by decimal digits produces an `i64`, including
  `-0`. The compiler checks the magnitude before forming a negative value.
  The minimum fits even though its positive magnitude exceeds `i64`.
* A nonnegative decimal defaults to `u64`. An `i64` annotation, function
  parameter, return type, record field or signed left operand supplies
  signed context. A bare decimal on the left can also take its type from
  the right, as in `0 > x` or `2 * x`. A named unsigned constant, unsigned
  local or computed unsigned expression never converts implicitly.
* Both arms of `if` accept the declared result type. Without an annotation,
  a signed first arm gives the second arm signed context. A bare decimal
  ending the first arm can take its type from a signed second arm. For
  compound expressions, specify the type before the first operation.
  For example, `let n: i64 = 1 - 2;` succeeds and `let n = 1 - 2;` fails
  the unsigned underflow check.
* The six comparisons `==`, `!=`, `<`, `<=`, `>` and `>=` return `bool`.
  A direct comparison between an immutable local or its field and a
  decimal literal refines both branches, including reversed operands.
  The same proof works in a `while` body or a guarded enum arm. Compound
  predicates give no refinement. Each join keeps the enclosing interval
  of all possible results. A changing `fold` accumulator starts each
  iteration with the full type range.
* `print` and `write` support signed decimal output, including the minimum,
  with the existing `stdout` effect and capture behavior.

## Arithmetic and limits

The checker must prove every intermediate fits. Unary negation rejects
an operand that may be the minimum. Addition, subtraction, multiplication
and division check the endpoint combinations of the operand intervals.
A function such as `fn add(x:i64,y:i64)->i64{x+y}` fails at compile time.
Use narrower input intervals or a guard to establish the required bounds.

Division truncates toward zero. A nonzero remainder has the dividend's
sign. Both `/` and `%` reject possible division by zero and the pair
`-9223372036854775808`, `-1`. Remainder bounds are exact for two known
values. Otherwise the magnitude cannot exceed either the dividend's
magnitude or the largest divisor magnitude minus one. The checker uses
one interval per value, so `d != 0` alone cannot split a full signed
interval into its negative and positive parts. Use separate `d < 0` and
`d > 0` branches and exclude any overflowing quotient.

Signed bitwise operators, casts, signed module
constants and signed inputs to unsigned builtins such as `wrap_add`
are unsupported. The checker rejects direct `i64` generic type arguments,
`result`, `option` and enum payloads, callback signatures and exports.
A concrete record with a signed field can carry that field through a
typed result or enum. Each signed parameter uses one of the 8,192
indexed parameter entries. Restricted parameters and returns also use
the existing table of 8,192 range pairs. No new workspace is required.

## Verification

Run `python3 -IB bootstrap/tests/signed-native/verify.py` from the
repository root on Linux. The suite builds the current compiler from
the checked-in seed. An optional directory argument selects staged
`oil-linux-x64` and `oil-linux-arm64` compilers instead.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator path
to use both seeds, compare generated images for each target and execute
both architectures. The suite checks Python integer results, both
operand orders at signed guard boundaries, error locations, call type
diagnostics and the absence of executables after rejected builds.
The cell tests check raw bit patterns against Python integers, packed byte
aliases, evaluation order, both endpoints, half-open byte overlaps through
helpers, oversized indices and the failed turn at minimum `i64`.
It combines [strict borrows](../exclusive/) and [result checks](../must-use/)
with guarded [wildcards](../wildcards/), compares output images and checks
that a rejected mapped build also leaves the map absent.
