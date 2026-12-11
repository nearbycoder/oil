# Signed fixed-point coordinates in freestanding Oil

Compile [fixed.oil](fixed.oil) before the caller with the
[Linux bootstrap seed](../../README.md). The arithmetic is pure Oil and
uses no globals, workspace cells or heap. It has no native dependencies.

## Representation

A coordinate is a `u64` with a bias of 1,000,000,000,000 and a scale of
1,000,000. This matches Crude's spring **position** encoding. Spring
velocities have a different bias and require conversion first.

| Coordinate | Encoding |
| --- | ---: |
| −1,000,000 | 0 |
| −0.25 | 999,999,750,000 |
| 0 | 1,000,000,000,000 |
| 1 | 1,000,001,000,000 |
| +1,000,000 | 2,000,000,000,000 |

A zero-filled cell therefore means the minimum coordinate. Initialize
a neutral position with `fixed_zero()`. Validate untrusted encodings with
`fixed_valid(x)` before comparing them. Ordinary unsigned comparison
preserves coordinate order. The bootstrap type checker sees a `u64`,
so it cannot distinguish a raw pixel count from an encoded coordinate.

## Construction and arithmetic

`fixed_scale()` returns the number of ticks in one pixel. `fixed_zero()`
and `fixed_one()` return encoded constants. All functions below return
`result`. Error 1 means an invalid coordinate encoding, 2 means the
rounded result exceeds the coordinate range, and 3 means division by zero.
Invalid encodings take priority over arithmetic errors.

| Call | Value in the success arm |
| --- | --- |
| `fixed_from_ticks(negative, n)` | Coordinate with unsigned magnitude `n` millionths and the specified sign |
| `fixed_from_int(negative, n)` | Coordinate with unsigned magnitude `n` pixels and the specified sign |
| `fixed_magnitude(x)` | Unsigned number of millionths in the magnitude of `x` |
| `fixed_neg(x)`, `fixed_abs(x)` | Negated or absolute coordinate |
| `fixed_add(a, b)`, `fixed_sub(a, b)` | Exact sum or difference |
| `fixed_mul(a, b)`, `fixed_div(a, b)` | Product or quotient rounded to a millionth |
| `fixed_round(x)`, `fixed_trunc(x)` | Encoded whole pixels rounded to nearest or toward zero |
| `fixed_floor(x)`, `fixed_ceil(x)` | Encoded whole pixels rounded down or up |

`negative` is a `bool`. Both signs of zero have one representation.
Nearest rounding breaks ties away from zero. For example, −0.5 rounds
to −1 and 0.5 to 1. To avoid a potentially 24-digit intermediate,
multiplication splits one operand into whole and fractional pixels,
then rounds only once. All partial products are bounded by 10¹⁸.

## Sliders and animation

All five calls return a checked, encoded coordinate. Error 4 indicates
an invalid interval or step. Error 5 indicates progress outside the
permitted window.

| Call | Behavior |
| --- | --- |
| `fixed_clamp(x, lo, hi)` | Clip to the closed interval. Reject reversed endpoints. |
| `fixed_snap(x, lo, hi, step)` | Clip and select the closest stop starting at `lo`. Ties go to the higher stop. The encoded step must be positive and divide the span exactly. |
| `fixed_normalize(x, lo, hi)` | Clip and map to the encoded interval [0, 1]. Require `lo < hi`. |
| `fixed_lerp(a, b, t)` | Interpolate in either direction with an encoded fraction `t` from zero to one. |
| `fixed_lerp_ratio(a, b, elapsed, duration)` | Interpolate from raw unsigned counts in matching units. Require `elapsed <= duration`. Zero duration returns error 3. |

For a timeline use `fixed_lerp_ratio` directly, with timestamps or frame
numbers. It rounds the final position once. Even when the span multiplied
by elapsed time exceeds a 64-bit word, it keeps the full precision of the
fraction. The fallback compares two-word products at up to 41 thresholds.
This covers the whole coordinate range and the full unsigned timestamp
range, including reversed timelines and exact half ticks below zero.

## Verification

Run `bootstrap/lib/fixed/verify.sh` from the repository root. Python 3
provides an independent oracle using exact rational numbers, boundary
cross-products and deterministic random values. Both Linux targets are
compiled. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the
second seed and check byte-identical executables for each target.
