# Checked i64 conversions for decimals and fixed point

Use [signed.oil](signed.oil) to move between native [`i64`](../../tests/signed-native/)
and [`Decimal`](../decimal/). Add [fixed.oil](fixed.oil) for [fixed-point
coordinates](../fixed/). All conversions are pure Oil. They need no effects,
workspace, text formatting, parsing or casts.

## Run the examples

From the repository root on Linux x64 or ARM64, use Bash and a fresh output
directory.

```bash
cd bootstrap/lib/decimal-signed
case "$(uname -m)" in
    x86_64) seed=../../seeds/oil-linux-x64 ;;
    aarch64) seed=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
core=(../checked/checked.oil ../int/core.oil ../decimal/decimal.oil ../decimal/sum.oil signed.oil)
"$seed" build "${core[@]}" ../int/decimal.oil ../decimal/text.oil examples/refund.oil -o "$d/refund"
"$seed" build "${core[@]}" ../fixed/fixed.oil ../decimal/coordinates.oil fixed.oil \
    examples/position.oil -o "$d/position"
"$d/refund"
"$d/position"
```

[The refund](examples/refund.oil) adds a fee of 0.125 to a credit of −1,995
cents. The exact sum of −19.825 lies halfway between cents. Half-even picks
−19.82 and leaves −0.005 to reconcile.

```text
posted cents -1982
unposted thousandths -5
```

[The position](examples/position.oil) snaps a sensor reading of −1.2500005
pixels to the nearest even tick. Flooring the snapped position gives the
pixel's left edge. The remainder gives the offset from that edge.

```text
signed ticks -1250000
unused tenths of a tick -5
pixel -2
offset in ticks 750000
```

## Decimal amounts

A signed coefficient `n` at scale `s` represents `n / 10^s`. Scales run
from 0 through 18. Each fallible call returns `result<T, DecimalError>`
with the success type shown below. The two direct calls cannot fail.

| Call | Return or success type | Meaning |
| --- | --- | --- |
| `decimal_from_i64(n)` | `Decimal` directly | Whole signed integer at scale 0 |
| `decimal_from_i64_units(n, scale)` | `Decimal` | Attach a scale to a signed coefficient |
| `decimal_i64_units(x)` | `i64` directly | Read the exact signed coefficient at `x.scale` |
| `decimal_to_i64_units(x, scale, mode)` | `SignedUnits` | Convert to signed units of the requested scale |
| `decimal_to_i64(x, mode)` | `SignedUnits` | Convert to a whole integer at scale 0 |

For example, `decimal_from_i64_units(-125, 2)` gives −1.25. Reading its
coefficient returns −125. Requesting whole units with `DECIMAL_EXACT`
returns `DecimalError.Inexact(0)`. Exact mode accepts redundant zeros,
so −1.00 converts to −1 with zero remainder.

Every coefficient from −9223372036854775808 through 9223372036854775807
round-trips at every valid scale. Increasing the scale of an existing
amount multiplies its coefficient and can overflow. For example, writing
the largest whole integer at scale 1 fails with `DecimalError.Overflow(1)`.

## Rounding and loss

`SignedUnits(value: i64, remainder: i64)` carries the answer in destination
units and the signed difference **input minus answer in source units**.
A zero remainder indicates exact conversion. For a conversion from
scale `s` to a smaller scale `t`, the following identity holds in
mathematical integers.

```text
input coefficient = value * 10^(s - t) + remainder
```

The product alone can exceed the signed range at either endpoint. The
library uses [wide decimal subtraction](../decimal/sum.oil) to preserve
the difference. Its magnitude is always below 10¹⁸. These are the six
[decimal modes](../decimal/#rounding) applied to −1.25 at scale 1.

| Mode | Value in tenths | Remainder in hundredths |
| --- | ---: | ---: |
| `DECIMAL_EXACT` | `Inexact(1)` | — |
| `DECIMAL_TRUNC` | −12 | −5 |
| `DECIMAL_FLOOR` | −13 | +5 |
| `DECIMAL_CEIL` | −12 | −5 |
| `DECIMAL_HALF_AWAY` | −13 | +5 |
| `DECIMAL_HALF_EVEN` | −12 | −5 |

## Fixed coordinates

One tick is 10⁻⁶ pixels. The unsigned code is 10¹² plus the signed tick
count. Codes from 0 through 2 × 10¹² represent positions from −1,000,000
through +1,000,000 pixels. Use `fixed_zero()` for the origin.

| Call | Success type | Meaning |
| --- | --- | --- |
| `fixed_from_i64(n)` | `u64` | Exact coordinate code for whole pixels |
| `fixed_from_i64_units(n, scale, mode)` | `SignedFixed` | Signed coefficient to coordinate |
| `decimal_to_fixed_with_remainder(x, mode)` | `SignedFixed` | Decimal to coordinate with loss in `x.scale` units |
| `fixed_to_i64_units(code, scale, mode)` | `SignedUnits` | Coordinate to signed units, with remainder in ticks |
| `fixed_to_i64(code, mode)` | `SignedUnits` | Coordinate to whole pixels, with remainder in ticks |

`SignedFixed(code: u64, remainder: i64)` carries the biased coordinate
and the signed difference in the input's units. To transfer signed ticks
exactly in either direction, pass scale 6 and `DECIMAL_EXACT`. At scale 7,
−5 input units are halfway between zero and −1 tick. Half-even returns
the origin with remainder −5. Half-away returns −1 tick with remainder +5.

## Errors and implementation limits

* Invalid codes return `InvalidFixed(code)` before target scale or mode
  checks. Invalid scales return `Scale(scale)` before `Rounding(mode)`
  for a mode outside 0 through 5.
* Each conversion rounds once. Exact mode rejects nonzero loss with
  `Inexact(target)`. A destination coefficient outside the signed range
  returns `Overflow(target)`. For coordinates the target is 6 and the
  coordinate range is checked after rounding.
* The compiler accepts signed fields in concrete records. The library
  uses those fields for typed results. Each transfer between a native
  integer and a decimal word takes 63 bounded steps. For a negative
  input, `-1 - n` complements its bits and maps the minimum to the maximum.
  This avoids ever negating the minimum. `DecimalBits` and
  `_decimal_i64_word` are internal.

## Verification

Run `bootstrap/lib/decimal-signed/verify.sh` from the repository root.
The script checks the seed hashes, builds both Linux targets with
`--must-use --strict-borrows`, checks six compile-time rejections and
runs both examples and the [probe](tests/probe.oil) on the host.
The [Python 3 oracle](tests/oracle.py) generates native Oil literals and
uses exact rational arithmetic for all 361 scale pairs, both signs around
ties, signed endpoints, fixed bounds, overflow and error precedence.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the local emulator
path to run the second architecture and compare both seeds' executables
byte for byte for each target.
