# Freestanding oawk numbers

[The number module](../number.oil) implements the finite binary64 operations used by [oawk's general interpreter](../README.md). It builds with the Linux Oil seeds for x64 and ARM64. Its production code uses Oil integer operations and workspace cells. It requires no C compiler, math library, subprocess or runtime file.

To calculate 7 divided by 4 and print two decimal places, use this caller.

~~~oil
fn main() -> unit needs { native, stdout } {
    let quotient = an_binary(47, an_uint(7), an_uint(4));
    if an_error() != 0 { let bad = fault("divide", an_error()); };
    let size = an_render(quotient, 0, 102, 2);
    if an_error() != 0 { let bad = fault("render", an_error()); };
    let written = write_cells(0, size);
    let newline = emit_byte(10);
}
~~~

Save the caller as `ratio.oil`. From the repository root, build with the seed matching your CPU.

~~~sh
./bootstrap/seeds/oil-linux-x64 build --must-use --strict-borrows \
    bootstrap/tools/oawk/number.oil ratio.oil -o ./ratio
./ratio
~~~

The output is 1.75 followed by a newline.

## Calling convention

Treat a numeric word as opaque. It is a `u64` containing a binary64 bit pattern. The word zero represents positive zero. Use `an_uint` for any other unsigned integer. Every input must be finite. Use `an_cmp` to compare numbers so that signed zero compares equal to positive zero.

| Pure function | Result |
| --- | --- |
| `an_uint(n)` | Numeric word rounded from an unsigned integer |
| `an_abs(v)`, `an_neg(v)` | Magnitude or sign reversal |
| `an_int(v)` | Numeric word truncated toward zero |
| `an_index(v)` | Unsigned integer truncated and clamped to the range of `u64` |
| `an_cmp(a, b)` | 0 for less, 1 for equal, 2 for greater |
| `an_bit_result(word)` | Numeric word after dropping high bits as GNU awk does |

The following functions require the `native` effect. Arithmetic operators, function selectors and format kinds are ASCII codes. The example uses 47 for slash and 102 for lowercase f.

| Function | Contract |
| --- | --- |
| `an_parse(first, length)` | Convert a decimal prefix with optional whitespace, sign, point and exponent. A missing prefix yields zero. |
| `an_strnum()` | True if the last `an_parse` consumed a numeric string with optional surrounding whitespace. Check this immediately after parsing. |
| `an_strtonum(first, length)` | Apply GNU awk's decimal, octal and hexadecimal string conversion. Numeric and `strnum` operands bypass this call in the evaluator. |
| `an_binary(op, a, b)` | Addition (+), subtraction (-), multiplication (*), division (/), remainder (%) and exponentiation (^) |
| `an_math(kind, v)` | int (i), sqrt (q), log (l), exp (e), sin (s), cos (c) |
| `an_atan2(y, x)` | Signed angle in radians |
| `an_bits(kind, a, b)` | and (&), or (ASCII 124), xor (^), lshift (<), rshift (>) and unary compl (~). The latter ignores b. |
| `an_format(v, first)` | Default print conversion. Integers use full decimal digits and fractions use six significant digits. |
| `an_render(v, first, kind, precision)` | `d i u o x X f F e E g G a A` conversions |
| `an_render_alt(v, first, kind, precision)` | Alternate form of the floating conversions for a `#` flag |
| `an_error()` | Status of the last checked operation |

All text uses one byte per cell. Renderers return the length and write no terminator. Provide **384 writable cells** at the destination. Prepend signs for positive numbers, integer radix prefixes and field padding in the caller. Negative decimal signs and both hexadecimal floating-point prefixes are already included. Precision is between 0 and 18. For `a` and `A` only, 19 requests the default exact representation with no unnecessary trailing zeroes.

The module reserves **3400000 through 3409999 inclusive** in the 4194304-cell workspace. Nonempty input and output spans must stay outside that range. Scratch and status are shared by sequential operations. Each conversion, renderer and checked arithmetic operation resets the error before computing. On failure it returns zero. Read `an_error` before starting another operation.

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Zero divisor, zero modulus or zero raised to a negative power |
| 2 | Numeric range overflow |
| 3 | Domain error, unsupported operation, invalid hex fraction or excessive precision |
| 4 | Invalid workspace span |

## Numerical limits

The module implements finite normal and subnormal numbers, signed zero and round-to-nearest with ties to even. Decimal conversion keeps up to 800 significant digits and tracks discarded nonzero digits to decide ties. The formatter expands fractions exactly before decimal rounding. Square root uses integer digit extraction. The trigonometric functions reduce angles with a 1280-bit constant.

NaNs, infinities, locale-sensitive numeric text and arbitrary-precision arithmetic are outside this interface. Transcendental functions and real powers are approximations. Host math libraries can produce different final digits. The arithmetic used by the separate optimized column-total path has its own limits.

## Reproduce the checks

Run the verification script from the repository root. The test harness uses Bash, Python 3.10 or newer, GNU awk in the C locale and the checked-in seeds. On an x64 machine with an ARM64 emulator, run both executables with the following command.

~~~sh
QEMU_AARCH64="$(command -v qemu-aarch64)" bootstrap/tools/oawk/number/verify.sh
~~~

On ARM64, set `QEMU_X86_64` to the x64 emulator. With no emulator configured the script compiles both targets and runs only the host executable. With an emulator it also rebuilds the other executable using the other seed and compares the two images byte for byte.

[Test generation](test.py) covers arithmetic bit patterns, GNU awk output and type flags, signed zero, subnormals, buffer limits, decimal round trips and invalid arguments. Elementary functions are compared at ten significant digits. The tests regenerate the angle-reduction constant independently. GNU awk and Python are test oracles only.

[Parsing](parse_bench.oil) and [formatting](format_bench.oil) each process one million unsigned values. Time the generated executable separately from the compiler and check the printed checksums. These workloads isolate number handling and omit file reading, field splitting and interpreter overhead.

~~~sh
dir=$(mktemp -d)
for name in parse format; do
    ./bootstrap/seeds/oil-linux-x64 build --must-use --strict-borrows \
        bootstrap/tools/oawk/number.oil "bootstrap/tools/oawk/number/$name"_bench.oil -o "$dir/$name"
    time "$dir/$name"
done
~~~

The parsing checksum is 11431138452847993. The formatting checksum is 58888885.
