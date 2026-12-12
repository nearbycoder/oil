# Native fixed arrays

The [Linux compiler](../../oil.oil) accepts immutable arrays of one
through eight `u64` words. Length is part of the type, including
for a single word. A literal evaluates every element once from left to
right and allows a trailing comma.

```oil
const WIDTH: u64 = 2;

fn main() -> unit needs { stdout } {
    let a: [u64; WIDTH] = [10, 20];
    let b = array_with(a, WIDTH - 1, 42);
    print(a[1]);
    for i in range(WIDTH + 1) {
        match array_get(b, i) {
            ok(x) { print(x) }
            err(index) { write("missing "); print(index) }
        }
    }
}
```

This prints `20`, `10`, `42` and `missing 2` on separate lines.

* `a[K]` reads a word. [`array_with(a, K, x)`](../array-with/) replaces it
  on a copy. Use [constant expressions](../const/) for the length and
  zero-based `K`. Module constants work. The compiler rejects locals,
  parameters and out-of-bounds constants as indices even under a guard.
* [`array_get(a, i)`](../array-get/) accepts any `u64`. Its `result<u64, u64>`
  is `ok(value)` for `i` below the length and `err(i)` otherwise, even for a
  literal. Both payloads preserve all 64 bits. Match both arms or propagate
  the error with [`try`](../try/).
* [`array_set(a, i, x)`](../array-set/) returns `ok(copy)` or `err(i)` for
  up to seven elements. The original array stays unchanged.

Calls evaluate all arguments once in order, including the replacement
on a miss. A read has the full `u64` interval. Bind the value before
guarding it for division or checked arithmetic.

Arrays can cross internal calls, branches, matches and folds. They use
the same word order as positional records and count toward the existing
16 argument words and 64 live slots. They consume no nominal descriptors.
Only `result<[u64; N], u64>` can carry an array as a tagged payload.
Exported array signatures, array fields, nested arrays,
generic substitutions and whole-array comparisons are unsupported.
Use [oarray](../../tools/oarray/) for local constant aliases in fixed
indices or arrays of options or records.

## Verify on Linux

From the repository root, run the suite with Python 3. It builds temporary
compilers from source with the host seed. For example, on x64 with an
ARM64 emulator installed, run

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/native-arrays/verify.py
```

Run the corresponding [update](../array-with/#verify) and
[checked read](../array-get/#verify) suites to test both calls.

Use `QEMU_X86_64` on ARM64. Without an emulator the suite still builds both
targets and runs the native host. Each available compiler rebuilds both
compilers byte for byte and runs [window.oil](window.oil) and two generated
programs with ordinary, strict and reachable builds. All 36 valid slots
are compared against positional records compiled by the seed. Rejections
check the diagnostic byte, message and code and require failed builds to
leave neither executable nor map. A separate detailed call checks the
span of a complete literal after another array argument.
