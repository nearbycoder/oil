# Checked unsigned widths

The Linux compiler accepts `u8`, `u16` and `u32` on parameters, return
types, local bindings and record fields. Each uses one full machine word.
The checker proves that the high bits are zero before accepting the
value. A narrower annotation may further restrict the range.

| Type | Equivalent range |
| --- | --- |
| `u8` | `u64[0..=255]` |
| `u16` | `u64[0..=65535]` |
| `u32` | `u64[0..=4294967295]` |

```oil
fn next(x: u8) -> u8 {
    if x < 255 { x + 1 } else { 0 }
}

fn sum(a: u8, b: u8) -> u16 { a + b }

fn quotient(x: u32, d: u8[1..=255]) -> u32 { x / d }
```

Arithmetic follows the existing checked `u64` rules. The sum of two
`u8` inputs may reach 510, so returning it as `u8` fails at compile time.
A guard or an explicit mask such as `x & 255` can establish a smaller
bound. A declaration never inserts a mask or a runtime conversion.

The caller must prove that each argument fits. The callee must prove
that every return path fits. Callers then know the declared return
interval, even for a forward call. A local binding retains stronger
facts from its initializer. For instance, `let d: u8 = 2;` proves
`d` is nonzero. The endpoints of `u8[lo..=hi]` must both fit in `u8`.
The same rule applies at the other widths.

The [range rules](../ranges/) for constrained parameters also apply
here. Exports, deferred handlers and model callbacks need unrestricted
parameters. Narrow parameters and returns share the 8,192 signature
range entries with explicit ranges. Generic type variables and scalar
fold results carry only the full word type. Use a record with a narrow
field to preserve a constraint across a `result` or enum payload.
Direct narrow payload annotations are rejected.

Run `python3 bootstrap/tests/narrow/verify.py` from the repository root.
An optional argument selects a directory of staged Linux compilers.
With `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64, the suite runs
both compilers, compares their outputs for each target and runs both
targets. The [example](widths.oil) and generated arithmetic cases also
compile with explicit ranges to check that the images agree. Negative
cases verify diagnostic locations and the absence of an output file.
