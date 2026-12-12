# Checked unsigned arithmetic and build-time constants

Compile [checked.oil](checked.oil) with the caller on a
[Linux bootstrap seed](../../README.md). Every library function is pure.
All arguments and successful values use the full `u64` range from 0 to
18,446,744,073,709,551,615. No workspace, capabilities or runtime
dependencies are required. For signed two's-complement arithmetic and
conversions between fixed widths, see [int](../int/).

## Choose how to handle a limit

Use a checked operation for a size, offset or count that must be exact.
Each `checked_*` function returns one of the following results. The
codes agree with the [reference operations](../../../docs/language.md#records-imports-and-results).

| Result | Meaning |
| --- | --- |
| `ok(value)` | Exact integer answer with the specified rounding |
| `err(1)` | Overflow, underflow or answer above an explicit limit |
| `err(2)` | Division, remainder or alignment with a zero divisor |

Use saturation for a display or counter where reaching the limit is
intentional. Saturating operations return a plain `u64`, so the caller
cannot distinguish clipping from an exact fit.

For a counter capped at 255, `checked_add_to(250, 10, 255)` returns
`err(1)` and `sat_add_to(250, 10, 255)` returns 255. The limit is
inclusive and applies to the **answer**. For example,
`checked_sub_to(300, 100, 255)` succeeds with 200. To enforce a
precondition on an input, check it separately.

| Checked call | Saturating call | Mathematical operation |
| --- | --- | --- |
| `checked_add(a, b)` | Built-in `sat_add(a, b)` | Sum |
| `checked_sub(a, b)` | Built-in `sat_sub(a, b)` | Difference |
| `checked_mul(a, b)` | `sat_mul(a, b)` | Product |
| `checked_pow(a, b)` | `sat_pow(a, b)` | Integer power. A zero exponent gives 1, including 0⁰. |
| `checked_add_to(a, b, limit)` | `sat_add_to(a, b, limit)` | Sum within 0 through limit |
| `checked_sub_to(a, b, limit)` | `sat_sub_to(a, b, limit)` | Difference within 0 through limit |
| `checked_mul_to(a, b, limit)` | `sat_mul_to(a, b, limit)` | Product within 0 through limit |

## Sizes and formulas

| Call | Successful value |
| --- | --- |
| `checked_div(n, d)`, `checked_rem(n, d)` | Integer quotient and remainder, respectively |
| `checked_div_ceil(n, d)` | Number of d-sized blocks needed for n items |
| `checked_align_down(n, d)`, `checked_align_up(n, d)` | Multiple of d rounded down or up, including n if already aligned |
| `checked_mul_add(a, b, c)` | a × b + c, useful for a count, element size and header |
| `checked_mul_div(a, b, d)` | Floor of (a × b) / d |
| `checked_mul_div_ceil(a, b, d)` | Ceiling of (a × b) / d |

Alignment accepts any positive multiple. At the maximum `u64`,
`checked_div_ceil(n, 2)` still succeeds, but `checked_align_up(n, 2)`
returns `err(1)` because the next even number is 2⁶⁴.

Scaling checks the **rounded quotient** for overflow. A product that fits
uses ordinary division. For a wider product, split a into its quotient
and remainder on division by d. Multiply the quotient by b, then process
the remainder times b one bit at a time, carrying into the whole part.
Both scaling and exponentiation take at most 64 iterations, even at
the largest inputs. A zero divisor always gives `err(2)` first.

## Example 1. Display progress

[progress.oil](progress.oil) caps the completed count at the total. It
uses `checked_mul_div(done, 100, total)` so even a nearly complete
transfer of 2⁶⁴ − 1 bytes displays 99%. An unknown total produces a
separate message.

From the repository root on Linux x64, run the following. For Linux
ARM64 choose `oil-linux-arm64` instead.

```sh
cd bootstrap/lib/checked
seed=../../seeds/oil-linux-x64
d=$(mktemp -d)
"$seed" build checked.oil progress.oil -o "$d/progress"
"$d/progress"
```

## Example 2. Evaluate dimensions during a build

The bootstrap compiler has no general `constexpr` evaluator. Use a
two-stage build to run the same arithmetic on known inputs before
compiling the application. [layout.oil](layout.oil) calculates an RGB
row size, rounds it to 16 bytes, adds a 64-byte header to the image
and counts 4 KiB pages. It checks the entire formula before writing
any Oil source. Continue in the same shell as above.

```sh
"$seed" build checked.oil ../ascii.oil ../parse_u64.oil layout.oil -o "$d/layout"
"$d/layout" 641 480 >"$d/values.oil" &&
    "$seed" build "$d/values.oil" image.oil -o "$d/image" &&
    "$d/image"
```

```text
row bytes 1936
pixel bytes 929280
pages including header 227
```

The generator emits a function for each constant with its exact return
range, such as `fn image_size() -> u64[929344..=929344] { 929344 }`.
The checker can then prove `image_size() - 64` in [image.oil](image.oil)
is safe. Only the generated values and the consumer go into the second
build. Rebuild the generated source when the inputs change. A malformed,
zero or overflowing dimension exits 2 with a diagnostic and no source.

## Verification

Run `bootstrap/lib/checked/verify.sh` from the repository root. It
builds both Linux targets and runs the host examples, generator failure
checks and [differential tests](tests/oracle.py). Python 3 supplies
arbitrary-precision answers for edge cases and repeatable random data,
including a quotient that fits exactly at the maximum when rounded down
and overflows when rounded up. Only the tests require Python.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the absolute
path of a user-mode emulator to run the other target and compare the
executables produced by both seeds byte for byte.
