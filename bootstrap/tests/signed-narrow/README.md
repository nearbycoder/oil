# Checked signed widths

The native compiler accepts `i8`, `i16` and `i32` on local bindings,
parameters, returns and record fields. Each value occupies one full
`i64` word. The checker proves the following inclusive bounds at compile
time. The generated code needs no truncation, sign extension or runtime
range check.

| Annotation | Equivalent interval |
| --- | --- |
| `i8` | `i64[-128..=127]` |
| `i16` | `i64[-32768..=32767]` |
| `i32` | `i64[-2147483648..=2147483647]` |

```oil
fn difference(a: i8, b: i8) -> i16 { a - b }

fn negate(x: i8[-127..=127]) -> i8 { -x }

fn clip(x: i16) -> i8 {
    if x < -128 { -128 } else {
        if x > 127 { 127 } else { x }
    }
}
```

Arithmetic follows the [checked i64 rules](../signed-native/). For
example, negating `-128` produces `128`. Returning that value as `i8`
would fail, so `negate` excludes the minimum. An explicit interval can
only narrow a width. Both endpoints must be decimal literals with an
optional minus sign, in ascending order or equal.

The caller proves each argument fits and can rely on the declared return
interval. A local retains stronger facts from its initializer. Direct
guards on an immutable local or field can establish a smaller range.
The [sample program](samples.oil) uses both guard directions to clip a sum
and checks a record update at the upper limit.

Signed and unsigned values cannot mix implicitly. Signed widths do not
enable wrapping operators, signed module constants, exports, callback
signatures, generic type arguments or direct `result`, `option` or enum
payloads. A concrete record can carry signed fields through a result
or enum. Each narrow signed parameter uses one of the 8,192 indexed
parameter entries. Narrow parameters and returns also share the 8,192
signature ranges with other constrained integers.

## Verification

From the repository root run `bootstrap/tests/signed-narrow/verify.sh`
with Python 3 available. It builds temporary compilers from the host
seed and current source. Pass a staged compiler directory as its only
argument to test those compilers directly.

On Linux the suite builds both targets. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to the emulator path to run both compilers and
both sets of executables. The suite checks Python integer results,
compares executable bytes with equivalent explicit `i64` ranges, fills
both signature tables and checks diagnostics and output absence for
rejected builds.
