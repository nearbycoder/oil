# Immutable array updates on Linux

The [native compiler source](../../oil.oil) accepts `array_with(a, K, value)`
for [fixed arrays](../native-arrays/) of one through eight `u64` words.
The result has the same width as `a`. The original and its aliases keep
all their values.

```oil
const WIDTH: u64 = 3;

fn main() -> unit needs { stdout } {
    let a: [u64; WIDTH] = [10, 20, 30];
    let b = array_with(a, WIDTH - 1, 42);
    print(a[2]);
    print(b[2])
}
```

This prints 30 and 42. The receiver can be any array expression. It runs
once, including the element being replaced, before the replacement runs
once. The compiler saves at most seven unchanged words on the expression
stack. It emits no runtime index or helper call.

As in `a[K]`, the index must be a zero-based [unsigned constant expression](../const/)
less than the length. Named module constants work. Use [oarray](../../tools/oarray/)
for local constant aliases. Use [`array_set`](../array-set/) for dynamic
updates of up to seven unsigned words.
A visible function or callback named `array_with` retains its ordinary
meaning, including a function declared after its caller.

## Verify

Run from the repository root on Linux. On x64 with an ARM64 emulator, use

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/array-with/verify.py
```

On ARM64 set `QEMU_X86_64` instead. Without an emulator the suite builds
both targets and executes only the host architecture.

Each available seed builds both compilers in temporary storage. The new
compilers reproduce both images byte for byte. The suite runs [copy.oil](copy.oil)
and generated programs with ordinary, strict and reachable builds. It
checks every word of the original and updated arrays for all 36 positions,
compares computed and literal index builds, and exercises the 16 argument
word and 64 live slot limits. Rejected builds must report the expected
message and byte offset and leave no executable or map.
