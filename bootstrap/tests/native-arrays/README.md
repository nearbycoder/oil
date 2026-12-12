# Native fixed arrays

The [bootstrap compiler source](../../oil.oil) accepts immutable arrays of
one through eight unsigned words. Length is part of the type, including
for a single word. A literal evaluates every element once from left to
right and allows a trailing comma.

```oil
const WIDTH: u64 = 3;

fn rotate(a: [u64; WIDTH]) -> [u64; WIDTH] {
    [a[WIDTH - 1], a[0], a[1]]
}

fn main() -> unit needs { stdout } {
    let a = [10, 20, 30];
    print(rotate(a)[0]);
    print(a[0])
}
```

This prints 30 and 10. Lengths and zero-based indices use the
[unsigned constant evaluator](../const/), including module constants,
parentheses and checked arithmetic. A local or parameter cannot select a
slot, even under a guard. A read has the full `u64` interval. Bind the
read to a local before guarding it for division or checked arithmetic.

Arrays can cross internal calls, branches, matches and folds. They use
the same word order as positional records and count toward the existing
16 argument words and 64 live slots. They consume no nominal descriptors.
Exported array signatures, array fields, nested arrays, tagged payloads,
generic substitutions and whole-array comparisons are unsupported.
The separate [oarray tool](../../tools/oarray/) supports additional forms
including local constant aliases, updates and dynamic access.

## Verify on Linux

From the repository root, run the suite with Python 3. It builds temporary
compilers from source with the host seed. For example, on x64 with an
ARM64 emulator installed, run

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/native-arrays/verify.py
```

Use `QEMU_X86_64` on ARM64. Without an emulator the suite still builds both
targets and runs the native host. Each available compiler rebuilds both
compilers byte for byte and runs [window.oil](window.oil) and two generated
programs with ordinary, strict and reachable builds. All 36 valid slots
are compared against positional records compiled by the seed. Rejections
check the diagnostic byte, message and code and require failed builds to
leave neither executable nor map. A separate detailed call checks the
span of a complete literal after another array argument.
