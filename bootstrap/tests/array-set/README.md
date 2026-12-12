# Checked immutable array updates on Linux

The [native compiler](../../oil.oil) accepts `array_set(a, i, x)` for a
[u64 array](../native-arrays/) of length 1 through 7. The index and
replacement are both `u64`. The call evaluates the array, then the
index, then the replacement, once each, even on a miss.

```oil
fn revise(a: [u64; 2], i: u64) -> result<[u64; 2], u64> {
    let b = try array_set(a, i, 42);
    ok(b)
}

fn main() -> unit needs { stdout } {
    let a = [10, 20];
    for i in range(3) {
        match revise(a, i) {
            ok(b) { write(b[0]); write(" "); print(b[1]) }
            err(index) { write("missing "); print(index) }
        }
    };
    print(a[1])
}
```

This prints `42 20`, `10 42`, `missing 2` and `20` on separate lines.
A hit returns a copy with only slot `i` changed. A miss returns the
original index, including all 64 bits. The receiver and its aliases
keep their values.

The [result](../typed/) type is exactly `result<[u64; N], u64>`.
Internal functions can take and return it. Use `match` to handle
both outcomes or [try](../try/) to propagate the index. One of the
eight return registers holds the tag, leaving seven for the array.
For length eight, [array_get](../array-get/) still accepts a dynamic
index and [array_with](../array-with/) accepts a constant index.

A visible function or callback named `array_set` takes precedence,
including a function declared after the caller.

## Verify

Run from the repository root on Linux x64 with an ARM64 emulator.

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/array-set/verify.py
```

On Linux ARM64 set `QEMU_X86_64` instead. Without an emulator the
suite builds both targets and runs only the host architecture.

Each available seed builds both Linux compilers. Each compiler rebuilds
both images byte for byte under `--must-use --strict-borrows`. The suite
checks plain, strict and strict `--reachable` builds against predicted
output. It also compares all 28 positions, the [evaluation trace](update.oil),
a counter, a fold and a full argument frame against [oarray](../../tools/oarray/)
lowering compiled by the seed. Rejections check diagnostics and byte
offsets and require that neither an executable nor a map was written.
