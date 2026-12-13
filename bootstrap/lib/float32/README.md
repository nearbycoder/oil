# Binary32 in freestanding Oil

Compile [float32.oil](float32.oil) with the caller. A value is the IEEE 754
binary32 interchange encoding in a `u32`. For example, `F32_ONE` is
1065353216 (`0x3f800000`), while the raw word `1` is the smallest positive
subnormal. Use `f32_from_u64(1)` to convert the integer one.

The base file uses integer operations only. It needs no capabilities,
workspace, allocation or other source files. The compiler checks the
32-bit input and output bounds. All 4,294,967,296 patterns are valid.
Add [native.oil](native.oil) for optional hardware arithmetic or
[exact.oil](exact.oil) for conversions that reject loss of precision.

## Run the example

From the repository root on Linux x64 or ARM64, use a current
[bootstrap seed](../../README.md) with signed integer support.

```sh
cd bootstrap/lib/float32
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d)
"../../seeds/oil-$target" build --strict-borrows --must-use \
    float32.oil example.oil -o "$d/third" --target "$target"
"$d/third"
```

[The example](example.oil) divides one by three. It prints the bits of
the rounded third (1051372203), then the bits of the product with three
(1065353216, exactly one). The last line is the signed integer `-10`
from multiplying the same third by −30 and converting the result.

## Arithmetic and special values

`f32_add(a, b)`, `f32_sub(a, b)`, `f32_mul(a, b)` and `f32_div(a, b)` take
two `u32` words and return a `u32`. Each operation rounds once to nearest,
breaking ties toward the even last bit. Underflow is gradual, including
ties between zero and the smallest subnormal. Overflow rounds to the
appropriately signed infinity.

* `F32_SIGN` is the sign mask and the encoding of negative zero.
  The positive zero encoding is 0. Exact cancellation gives positive
  zero. Adding two negative zeros gives negative zero. Subtraction uses
  the opposite sign of the second numeric operand.
* Products and quotients use the exclusive OR of the signs, including
  for zero and infinity. A nonzero number divided by zero gives signed
  infinity. A finite number divided by infinity gives signed zero.
* Opposite infinities added, equal infinities subtracted, zero times
  infinity, zero divided by zero and infinity divided by infinity give
  `F32_NAN` (`0x7fc00000`). `F32_INFINITY` is positive infinity.
* An input NaN takes precedence over these cases. Arithmetic returns
  the first NaN in argument order with its quiet bit set. The sign and
  remaining payload bits survive, including for the second operand of
  subtraction. Oil exposes no floating-point exception flags or traps.

## Native arithmetic

Pass `float32.oil`, `native.oil` and the caller as separate inputs.
`f32_native_add`, `f32_native_sub`, `f32_native_mul` and `f32_native_div`
have the same signatures and bit-level results as the four operations
above. For example, `f32_native_div(1, 3)` divides two subnormals and
returns `0x3eaaaaab`, the nearest encoding of one third.

The self-hosted [compiler](../../oil.oil) checks each forwarding call,
then compares its declaration, the software functions it uses and their
constants with the known implementation. A match allows a scalar SSE
instruction on x64 or a scalar FP instruction on ARM64. An unordered
result repeats the operation in software to select the specified NaN
bits. This assumes the freestanding process starts in the default
round-to-nearest, ties-to-even mode with gradual underflow and masked
exceptions. Calling this code from a host that changes that environment
is outside this contract.

The forwarders themselves call the integer implementation. This is also
what runs with older seeds, the Windows and Wasm generators, or a changed
implementation that no longer matches. The four original entry points
always use integer arithmetic. No new keyword, builtin or flag is needed.

## Classification, signs and order

| Operation | Answer |
| --- | --- |
| `f32_classify(x)` | One of `F32_ZERO`, `F32_SUBNORMAL`, `F32_NORMAL`, `F32_INFINITE`, `F32_SIGNALING_NAN`, `F32_QUIET_NAN` (class codes 0 through 5) |
| `f32_is_zero(x)`, `f32_is_finite(x)`, `f32_is_infinite(x)`, `f32_is_nan(x)` | Boolean tests independent of sign |
| `f32_sign_bit(x)` | True for every word with bit 31 set, including negative zero and negative NaNs |
| `f32_abs(x)`, `f32_neg(x)`, `f32_copy_sign(x, y)` | Clear, toggle or replace the sign of x with that of y. No other bit changes, even for signaling NaNs. |
| `f32_cmp(a, b)` | `F32_LESS`, `F32_EQUAL`, `F32_GREATER` or `F32_UNORDERED` (codes 0 through 3). The zeros compare equal. Either NaN makes the comparison unordered. |

## Integer conversions

`f32_from_u64(n)` and `f32_from_i64(n)` accept the entire corresponding
integer range. Both round to nearest with ties to even. For example,
16,777,217 rounds down to 16,777,216 and 16,777,219 rounds up to
16,777,220. The unsigned maximum rounds to 2⁶⁴, outside the range of
the reverse conversion.

| Integer destination | Truncate toward zero | Round to nearest, ties to even | Return type |
| --- | --- | --- | --- |
| Unsigned | `f32_to_u64(x)` | `f32_round_to_u64(x)` | `result` |
| Signed | `f32_to_i64(x)` | `f32_round_to_i64(x)` | `result<F32Int, u64>` |

On signed success read `n.value` from `ok(n)`. A record carries the native
`i64` because the bootstrap compiler cannot use it directly as a result
payload. The conversion checks range **after** truncating or rounding.
Both signs of zero convert to 0. Converting −0.5 to unsigned succeeds in
either mode, while −0.75 succeeds only with truncation. Errors are
`F32_NONFINITE` (1) for infinity or NaN and `F32_RANGE` (2) for an integer
outside the destination range.

### Exact conversions

Add `exact.oil` when rounding would lose data. The checked calls return
`err(F32_INEXACT)` (3) if the value cannot be represented exactly.

| Call | Success | Example |
| --- | --- | --- |
| `f32_exact_from_u64(n)`, `f32_exact_from_i64(n)` | `ok(bits)` in a plain `result` | 16,777,216 succeeds, 16,777,217 fails |
| `f32_exact_to_u64(x)` | `ok(n)` in a plain `result` | Both zeros give 0, −1 gives `F32_RANGE` |
| `f32_exact_to_i64(x)` | `ok(F32Int(n))` | −2⁶³ succeeds, +2⁶³ gives `F32_RANGE` |

Going to an integer first applies the truncating conversion's nonfinite
and range checks. A remaining fractional part gives `F32_INEXACT`,
including −0.5 going to unsigned. In the other direction every integer
fits the exponent range. An integer that rounds just beyond its own
type's maximum therefore gives `F32_INEXACT`.

## How rounding works

Finite magnitudes use an integer significand of up to 24 bits. Subnormals
omit the leading one and share the smallest normal exponent.

* Addition and subtraction align exactly through an exponent difference
  of 25. At a larger difference the smaller operand cannot reach the
  nearest midpoint, even immediately below a power of two.
* Multiplication retains the full 48-bit product. Division scales the
  numerator to 50 bits, giving at least 26 quotient bits. Any nonzero
  remainder sets the low bit, which is below the rounding bit.
* The packer computes the final spacing from the leading bit, with a
  minimum spacing of 2⁻¹⁴⁹. It compares all discarded bits with half a
  step. This avoids a second rounding when a result becomes subnormal.

Names starting with `_f32_`, constants starting with `_F32_` and the
`F32Digits` record are internal. This library covers binary32 only.
It does not parse or format floating-point text, implement directed
arithmetic rounding modes, or add a compiler type.

## Verification

Run `bootstrap/lib/float32/verify.sh` from the repository root with Python
3.8 or newer. The script checks seed hashes and uses `--strict-borrows`
and `--must-use`. It checks rejection of a 33-bit input, builds both Linux
targets, then runs the example, [fixed boundaries](tests/boundaries.oil)
and [differential tests](tests/verify.py) on the host. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to the absolute path of the guest emulator
to run the same suite there and compare both seeds' binaries per target.

The [independent oracle](tests/oracle.py) represents every finite input as
an unbounded integer multiple of 2⁻¹⁴⁹. It evaluates exact ratios, searches
the ordered positive encodings for the two neighbors and compares distances
by cross multiplication. Integer conversions use exact Python fractions.
No host floating-point rounding is involved. Cases include both signs,
all 65,536 ordered exponent pairs, NaN payloads, cancellation, midpoint neighbors,
integer extrema and deterministic random inputs. The suite samples operand
pairs and does not exhaust the 2⁶⁴ possible pairs.

Run [the numeric core suite](../../tests/numeric-core/) for the native
instructions, edited implementations, exact conversions, signed boundaries
and portable fallback. It builds temporary compilers from source by default.
