# Native constant folding and range precision

Run from the repository root on Linux with Bash and Python 3.8 or newer.
The default compilers are the [checked-in seeds](../../seeds/). No compiler
build or package installation is part of the test.

```sh
# On x64, require the ARM64 compiler and run ARM64 images under QEMU.
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/constant-folding/verify.sh --both

# On ARM64, require the x64 compiler instead.
QEMU_X86_64=/usr/bin/qemu-x86_64 bootstrap/tests/constant-folding/verify.sh --both
```

Without an emulator, run `bootstrap/tests/constant-folding/verify.sh`.
This builds both Linux targets with the local compiler and runs the local
images. An optional directory argument selects staged `oil-linux-x64` and
`oil-linux-arm64` executables. Use `--graph-seed 42` to try another
reproducible graph. The script writes to a temporary directory.

## What the checker compares

[The generator](cases.py) parses its unsigned expressions with Python's
`ast` and evaluates the eight [Oil operators](../const/) using integers.
It checks every intermediate, uses integer division for `/` and locates
the first invalid operation in the original expression. Known answers
check precedence, full-width division, masked overflow and diagnostic
positions before the compilers run.

[The runner](verify.py) checks seven program pairs. The literal version
substitutes decimal values for constant reads and computed bounds. It
preserves ordinary runtime arithmetic. For each target, the complete
executables must match across versions and compiler hosts. Each run must
also produce the expected stdout, exit successfully and leave stderr
empty. The two-host run builds and executes 56 images, with 1,848 expected
output lines per version, host and target.

| Program | Independent check |
| --- | --- |
| Shared graph | Four modules share powers of two through a repeated import and a diamond. The 512 constants include two chains of word rotations mixed with earlier values. Python shifts and masks check the arithmetic spellings generated with seed `0xC0FFEE`. Parameter and return bounds put the computed endpoint on opposite sides of the known value. |
| Small operands | All eight operators on both operands from 0 through 7 give 468 valid expressions and 44 invalid ones. Each valid expression must work in a constant initializer, both return bounds and an ordinary function body with the exact return value predicted by Python. |
| Signed edges | Of 240 combinations of operands and `+ - * / %`, 196 fit and 44 overflow. The oracle truncates toward zero, checks the remainder sign and excludes the minimum paired with `-1` for both division and remainder. Padded signed decimal bounds, including `-0`, must match canonical decimals. |
| Controls | A valid expression exercises the same six sites used for imported arithmetic failures. They cover an initializer and bounds on a constant, field, parameter, forward return and local. |
| Runtime operands | Two calls with singleton return ranges print markers before returning full-width operands. The markers check evaluation order and count. A local and a parameter carry the proof through `%`, `&`, `^` and `\|`. |
| Deep dependencies | Each of 2,047 steps reads its predecessor twice. Modular exponentiation predicts the last value, 57,671. Mixed nesting in an initializer and two endpoints reaches 512 pending entries. |
| Flat expression | A left-associated sum with 524,226 additions returns 524,227. The 23 other source tokens, 100 builtin slots and EOF bring this program to exactly 1,048,576 token slots. |

Both seeds accept 2,048 constants and reject the next declaration.
An operator or opening parenthesis at entry 513 fails. A division by
zero at entry 512 still reports the division. Adding one more `+1` to
the flat case exceeds the token budget. That count depends on the
surrounding program and the number of builtins.

Each of the 280 rejection cases requires exit status 2, a single exact
`check --json` diagnostic and the corresponding `build --map` error for
both targets. The checks include the code, message, file, local and
combined byte offsets, line and column. A rejected build must leave
neither executable nor map. The imported cases include a multibyte
comment and CRLF before the failing expression.

## Exact unsigned results

When both operands have a single possible value, the checker uses the
same arithmetic as a constant initializer to infer the exact result.
For example, both divisions below have a divisor of one.

```oil
const N: u64 = 3 % 2;
fn named() -> u64 { 1 / N }
fn inline() -> u64 { 1 / (3 % 2) }
```

The Linux seeds at `b1a49514` proved only 297 of the 468 inline returns.
The suite now requires all 468, including the previously missed cases
for `%`, `&`, `^` and `|`. It also checks that a varying operand on either
side can prevent an exact proof. For `x: u8[1..=3]`, `1 / (x % 2)` must
fail because `x` can be two. Zero divisors and overflowing intermediate
results still fail even when a later operation would hide the error.

Two diagnostic details matter when reproducing the results.

* [Signed bounds](../signed-native/) take decimal literals only. Module
  constants require `u64`. Neither `<<` nor `>>` is a native operator.
  Counts 0, 63, 64 and -1 all fail. Constants report
  `expected unsigned constant operator` at the first character or `)`
  inside parentheses. Function bodies report `expected expression` at
  the second character. The graph exercises multiplication, division and
  remainder by every power of two from 1 through 2⁶³.
* In `const X:u64=18446744073709551616;`, `integer overflow` points to
  the first digit at byte 12. In `fn f()->u64{18446744073709551616}` it
  points to the closing brace at byte 32. These are zero-based offsets.
  The rejection cases record the current locations so a diagnostic fix
  will require updating the corresponding marker.
