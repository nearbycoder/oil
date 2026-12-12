# Checked signed integers in freestanding Oil

[core.oil](core.oil) and the optional modules below run on the
[self-hosted Linux compiler](../../README.md). Signed values are ordinary
`u64` words with a width supplied at each call. The library adds no compiler
types and reserves no global workspace.

## Run the example

From the repository root on Linux x64 or ARM64, build [example.oil](example.oil)
with a fresh output path.

```sh
cd bootstrap/lib/int
case "$(uname -m)" in
    x86_64) seed=../../seeds/oil-linux-x64 ;;
    aarch64) seed=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
"$seed" build core.oil arithmetic.oil division.oil bits.oil decimal.oil endian.oil \
    example.oil -o "$d/average"
"$d/average"
```

The example widens two 16-bit readings before adding them. Their sum,
−32,769, would overflow at the original width. Dividing by two gives
−16,384 while shifting right gives −16,385. The program sends the first
answer through a two-byte big-endian field, then demonstrates a failed
negation of the 64-bit minimum. See [the expected output](example.expected).

## Words, limits and results

The low `w` bits hold a two's complement value. Every higher bit must be
zero. At width 8 the word 255 represents −1, 128 represents −128, and 256
is invalid. At width 64 every `u64` is a valid encoding. The sign bit is
part of the value.

| Width in bits | Signed minimum | Signed maximum | Longest decimal in cells |
| ---: | ---: | ---: | ---: |
| 8 | −128 | 127 | 4 |
| 16 | −32768 | 32767 | 6 |
| 32 | −2147483648 | 2147483647 | 11 |
| 64 | −9223372036854775808 | 9223372036854775807 | 20 |

All numeric arguments are `u64`. Every call with an `out` argument needs
`native` and returns a `result`. On success it writes the entire word to
one caller-owned cell and returns `ok(out)`. This keeps all 64 bits intact
even though a bootstrap `result` can carry only 63 bits. Use `cell(out)` to
read the word. Cell indices run from 0 through 4,194,303.

Inputs are passed by value, so an operation may replace its own input.
For example, this function uses one cell to compute and print −42.

```oil
fn double_sample() -> result needs { native, stdout } {
    let p = try int_parse(64, "-21", 0);
    let q = try int_mul(64, cell(p), 2, p);
    int_print(64, cell(q))
}
```

Checked errors leave the destination unchanged. Width and operand checks
come first, then destination and span checks, then operation-specific errors.

| Result | Meaning |
| --- | --- |
| `err(1)` | Unsupported width or nonzero bits above the operand width |
| `err(2)` | Signed overflow, including a lossy checked cast |
| `err(3)` | Division or remainder by zero |
| `err(4)` | Shift count at least as large as the width |
| `err(5)` | Malformed decimal |
| `err(6)` | Invalid output cell, out-of-bounds span or insufficient capacity |

## Comparison and conversion

Compile [core.oil](core.oil) once with the caller and any required modules.
Each optional module depends only on the core. These queries are pure.

| Call | Answer |
| --- | --- |
| `int_width(w)` | True for widths 8, 16, 32 and 64 |
| `int_valid(w, x)` | True if the width is supported and the word fits in `w` bits |
| `int_min(w)`, `int_max(w)` | Encoded minimum and maximum. The minimum is also the sign bit. |
| `int_mask(w)` | All low `w` bits set, the encoding of −1 |
| `int_negative(w, x)` | True for a value below zero |
| `int_magnitude(w, x)` | Unsigned magnitude, including the magnitude of the minimum |
| `int_cmp(w, a, b)` | `ok(0)` for less, `ok(1)` for equal, `ok(2)` for greater, or `err(1)` |

The raw boolean and `u64` queries return false or zero on invalid inputs.
Use `int_valid` to distinguish an invalid word from zero. The following
conversions use the checked output-cell convention.

* `int_from_magnitude(w, negative, m, out)` takes a boolean sign and an
  unsigned magnitude. Both signs of zero produce zero. At width 64 the
  magnitude 9223372036854775808 fits only with `negative` set to `true`.
* `int_cast(from, to, x, out)` preserves the signed value or reports overflow.
* `int_trunc(from, to, x, out)` keeps the low bits on narrowing. Both
  conversions sign-extend when widening, so 255 at width 8 becomes 65535
  at width 16.

## Arithmetic and division

[arithmetic.oil](arithmetic.oil) provides `int_add(w, a, b, out)`,
`int_sub(w, a, b, out)`, `int_mul(w, a, b, out)`, `int_neg(w, x, out)`
and `int_abs(w, x, out)`. All five check signed overflow. Negation and
absolute value both fail on the minimum.

[division.oil](division.oil) provides `int_div(w, a, b, out)` and
`int_rem(w, a, b, out)`. The quotient truncates toward zero. A nonzero
remainder has the dividend's sign. Both calls reject the minimum divided
by −1 because the quotient overflows, even when requesting the remainder.

## Bits

[bits.oil](bits.oil) works inside the selected width. Counts `k` are
unsigned. A shift rejects `k >= w` and a rotation reduces `k` modulo `w`.

| Call | Operation |
| --- | --- |
| `int_not(w, x, out)` | Complement the low `w` bits |
| `int_and(w, a, b, out)`, `int_or(w, a, b, out)`, `int_xor(w, a, b, out)` | Bitwise AND, OR and XOR |
| `int_shl(w, x, k, out)` | Shift left, discarding high bits |
| `int_shr(w, x, k, out)`, `int_sar(w, x, k, out)` | Shift right, filling with zero or the sign bit respectively |
| `int_rotl(w, x, k, out)`, `int_rotr(w, x, k, out)` | Rotate left or right |

The pure functions `int_count_ones(w, x)`, `int_leading_zeros(w, x)`
and `int_trailing_zeros(w, x)` return `ok(count)` or `err(1)`. For a zero
word both zero counts equal `w`.

## Decimal text

[decimal.oil](decimal.oil) handles the full signed range.

* `int_parse(w, text, out)` accepts a `bytes` string of ASCII digits with an
  optional leading `+` or `-`. At least one digit is required. Leading zeros
  are allowed. The first syntax error or overflow wins, scanning from the
  left. Bootstrap strings cannot contain NUL. Very long runs of leading
  zeros take quadratic time because `byte_or` rescans from the beginning.
* `int_format(w, x, start, capacity)` needs `native`. It writes one ASCII
  byte per **cell** and returns `ok(length)`, with no terminator, leading
  zeros or redundant sign. The entire declared cell span must fit. Extra
  capacity stays untouched.
* `int_print(w, x)` needs only `stdout`. It prints the same spelling followed
  by a newline and returns `ok(length)` excluding the newline. Invalid
  inputs print nothing. A system write failure exits with status 2,
  as with the bootstrap `print` primitive.

## Binary fields

[endian.oil](endian.oil) uses packed **byte** offsets and lengths. Set the
boolean `big` to `true` for big-endian or `false` for little-endian. Both
calls need `native`. The entire declared span must fit in the 33,554,432-byte
workspace and contain at least `w / 8` bytes. Any alignment works.

* `int_load(w, src, n, big, out)` reads the first `w / 8` bytes before
  writing the result cell. The result may overlap the field.
* `int_store(w, x, dst, cap, big)` writes the first `w / 8` bytes and
  returns `ok(w / 8)`. Excess capacity stays untouched.

Packed bytes and cells share storage. Cell `i` covers packed offsets
`8 * i` through `8 * i + 7`. Reserve disjoint ranges to keep both copies.

## Verification

Run [verify.sh](verify.sh) from the repository root with
`bootstrap/lib/int/verify.sh`. The script checks the seed hashes, builds
both Linux targets, compares the example output and runs deterministic
Python 3.8+ differential tests on the host. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to the absolute user-mode emulator path to run
both seeds, compare their executables byte for byte per target and run
the same suite on the other architecture.

The tests cover all 65,536 pairs of 8-bit operands for comparison and
binary arithmetic, all width conversions, multiplication thresholds, bit
positions and shift counts, signed extrema, malformed text, unaligned and
overlapping loads, workspace boundaries and unchanged cells after errors.
