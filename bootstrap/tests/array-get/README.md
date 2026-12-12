# Checked array reads on Linux

The [native compiler source](../../oil.oil) accepts `array_get(a, i)` for a
[fixed array](../native-arrays/) of one through eight `u64` words and a
zero-based `u64` index. It returns a plain `result` (`result<u64, u64>`).
A hit gives `ok(value)` and a miss gives `err(i)`, even for a literal index.
Both payloads keep all 64 bits.

```oil
fn main() -> unit needs { stdout } {
    let a = [10, 42];
    for i in range(3) {
        match array_get(a, i) {
            ok(value) { print(value) }
            err(index) { write("missing "); print(index) }
        }
    }
}
```

This prints `10`, `42` and `missing 2` on separate lines. The receiver,
including every array element, runs once before the index runs once.
The read leaves the array and its aliases unchanged. The compiler saves
the array on the expression stack, checks the unsigned index before
scaling it and releases the saved words on both paths.

Use [`try`](../try/) to propagate an error from a result block.
The [usual result checks](../must-use/) apply. A visible function or
callback named `array_get` keeps its meaning, including a function declared
after its caller. Bracket reads `a[K]` and [`array_with(a, K, value)`](../array-with/)
still require an in-bounds constant index.

## Verify

Run from the repository root on Linux. On x64 with an ARM64 emulator, use

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/array-get/verify.py
```

On ARM64 set `QEMU_X86_64` instead. Without an emulator the suite builds
both targets and executes only the host architecture.

Each available seed builds both compilers in temporary storage. Each
compiler rebuilds both images byte for byte with `--must-use` and
`--strict-borrows`. The suite runs ordinary, strict and strict `--reachable`
builds. It compares all 36 positions, out-of-bounds reads through
`18446744073709551615`, the [evaluation trace](read.oil), a counter and
the [weather station](../../tools/oarray/frame.oil) with independent
predictions and [oarray](../../tools/oarray/) output built by the seed.
Other cases exercise nested calls, loop exits, stack use, the 16 argument
word and 64 live slot limits, name resolution and diagnostics. Rejected
builds must leave neither an executable nor a map.
