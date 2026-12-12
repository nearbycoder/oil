# Signed decimals in freestanding Oil

Use `Decimal` for amounts and display values with an explicit number of
decimal places. Parsing, comparison and addition are exact. The caller
chooses when and how to round. All calculations use integers.

## Run the invoice

From the repository root on Linux x64 or ARM64, build [example.oil](example.oil)
with the [bootstrap seed](../../README.md).

```sh
cd bootstrap/lib/decimal
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d)
"../../seeds/oil-$target" build ../checked/checked.oil ../int/core.oil decimal.oil \
    ../int/decimal.oil text.oil sum.oil example.oil -o "$d/invoice"
"$d/invoice"
```

The example adds `19.95`, `-2.50` and `0.675` before rounding to cents.
The tie goes to the even cent.

```text
exact 18.125
payable 18.12
```

## Representation and construction

[decimal.oil](decimal.oil) uses [checked arithmetic](../checked/checked.oil)
and [signed integers](../int/core.oil). A `Decimal(units, scale)` represents
the signed integer in `units` divided by 10 raised to `scale`. The coefficient
is a 64-bit two's-complement word, from −9,223,372,036,854,775,808 through
9,223,372,036,854,775,807. The compiler restricts `scale` to 0 through 18.
For example, `Decimal(1200, 2)` displays as `12.00`. At scale 18 the range
is −9.223372036854775808 through 9.223372036854775807.

Fallible calls return `result<Decimal, DecimalError>` unless stated otherwise.
Only `decimal_sum` and `decimal_format` need `native`. Functions with names
starting with `_decimal_` and the `DecimalTotal` accumulator are internal.

* `decimal_from_units(word, scale)` checks a dynamic scale. Every raw word
  is valid, including 18446744073709551615 for −1 unit.
* `decimal_from_parts(negative, magnitude, scale)` checks the scale and
  signed range. Both signs of zero have the same encoding at a given scale.
* `decimal_negative(x)` returns a `bool`. `decimal_magnitude(x)` returns
  unsigned units, including 9223372036854775808 for the signed minimum.

## Text

Add [../int/decimal.oil](../int/decimal.oil) and [text.oil](text.oil).

* `decimal_parse(text)` consumes the entire NUL-free `bytes` string.
  The grammar is `[+-]?[0-9]+(\.[0-9]+)?` in ASCII. Leading zeros are
  allowed. The fractional digit count sets the scale, including trailing
  zeros. Even a nineteenth zero is an error. The 64-byte limit bounds
  repeated scans by `byte_or`. The parser checks length, syntax, scale
  and coefficient range in that order.
* `decimal_len(x)` gives the exact output width from 1 to
  `DECIMAL_MAX_WIDTH` (21). `decimal_format(x, start, capacity)` returns
  `result<u64, DecimalError>`. On success it writes that many ASCII bytes,
  one per workspace cell, and returns the count. There is no terminator.
  The full declared span must fit the 4,194,304-cell workspace. Failure
  leaves the destination unchanged. Unused capacity stays untouched.
* Output preserves the scale and omits redundant leading zeros and plus
  signs. For compact display, `decimal_trim(x)` returns a `Decimal` with
  redundant fractional zeros removed. For example, parsing `-000.0400`
  gives `-0.0400` and trimming it gives `-0.04`.

## Comparison and sums

Add [sum.oil](sum.oil). The operands can have different scales.

| Call | Meaning |
| --- | --- |
| `decimal_cmp(a, b)` | Returns 0 for less, 1 for equal, 2 for greater. For example, `1.20` and `1.2` compare equal. |
| `decimal_add(a, b)`, `decimal_sub(a, b)` | Exact sum or difference at the larger scale |
| `decimal_sum(start, count)` | Read `count` consecutive pairs of cells, each containing `units` then `scale`. Return the exact sum at the largest scale. An empty sum gives `Decimal(0, 0)`. |

The sum reads up to 2,097,152 pairs at cell zero. It checks the full span
first, then each scale in input order. It leaves all input cells intact.
The accumulator keeps a signed two-word whole part and a nonnegative
18-place fraction. This allows large subtotals to cancel. Only the final
coefficient must fit. For example, adding `0.0` to `9223372036854775807`
overflows at scale 1 even though the original integer fits at scale 0.

## Rounding

`decimal_round(x, scale, mode)` returns a value at exactly the requested
scale. Increasing the scale appends zeros and can overflow. Reducing the
scale considers all discarded digits in a single step.

| Mode | Rule | −1.225 at scale 2 | 1.225 at scale 2 |
| --- | --- | --- | --- |
| `DECIMAL_EXACT` | Reject any nonzero discarded digit | `Inexact(2)` | `Inexact(2)` |
| `DECIMAL_TRUNC` | Toward zero | −1.22 | 1.22 |
| `DECIMAL_FLOOR` | Toward negative infinity | −1.23 | 1.22 |
| `DECIMAL_CEIL` | Toward positive infinity | −1.22 | 1.23 |
| `DECIMAL_HALF_AWAY` | Nearest, ties away from zero | −1.23 | 1.23 |
| `DECIMAL_HALF_EVEN` | Nearest, ties to an even last retained digit | −1.22 | 1.22 |

For an exact cents input, parse first and apply `DECIMAL_EXACT` at scale 2.
This accepts `1.230` and rejects `1.231`.

```oil
fn cents(text: bytes) -> result<Decimal, DecimalError> {
    let amount = try decimal_parse(text);
    decimal_round(amount, 2, DECIMAL_EXACT)
}
```

## UI coordinates

Add [../fixed/fixed.oil](../fixed/fixed.oil) and [coordinates.oil](coordinates.oil).
`decimal_from_fixed(code)` checks the biased [fixed coordinate](../fixed/)
and returns a scale-6 decimal. `decimal_to_fixed(x, mode)` returns
`result<u64, DecimalError>`. It rounds to millionths with the selected mode,
then checks the inclusive range from −1,000,000 to 1,000,000. For example,
`-0.0000005` maps to zero with half-even and to −0.000001 with half-away.

## Errors

| `DecimalError` variant | Payload |
| --- | --- |
| `TooLong(n)` | Input length in bytes |
| `Syntax(offset)` | Zero-based byte position, or the input length for a missing final digit |
| `Scale(scale)` | Unsupported number of decimal places |
| `Overflow(scale)` | Required result scale, including 6 for a coordinate outside its range |
| `Inexact(scale)` | Requested scale would lose nonzero digits in exact mode |
| `Rounding(mode)` | Invalid mode number. The six modes above are numbered 0 through 5 in order. Scale is checked first. |
| `Workspace(start)` | Invalid span or insufficient output capacity |
| `InvalidFixed(code)` | Invalid input coordinate encoding |

## Verification

Run `bootstrap/lib/decimal/verify.sh` from the repository root. It checks
seed hashes, rejects an invalid record scale, builds both Linux targets
and runs the invoice, [workspace tests](tests/contracts.oil) and
[differential tests](tests/oracle.py) on the host. The Python 3 oracle
uses 100-digit `decimal.Decimal` arithmetic, deterministic random inputs
and all source and target scale pairs. The [probe](tests/probe.oil)
also parses every successful formatting result back to its original
coefficient and scale.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the absolute path
of a local user-mode emulator to run the second suite and compare both
seeds' executables byte for byte for each target.
