# Native arrays of optional values

The [native compiler](../../oil.oil) accepts `[option<T>; N]` for concrete
`u64`, `bool` and `bytes` elements. Each slot has a payload and a presence
tag, so four elements fill the eight-word value budget.

```oil
let labels: [option<bytes>; 3] = [none, some(""), some("ready")];
let copy = array_with(labels, 2, none);
let read: result<option<bytes>, u64> = array_get(copy, 1);
```

This read returns `ok(some(""))`. Reading slot 2 returns `ok(none)` and
reading slot 3 returns `err(3)`. The original still holds `some("ready")`.
See [labels.oil](labels.oil) for a complete example with both `match`
and `try`. The same distinction holds for zero and false.

| Operation | Length | Result |
| --- | --- | --- |
| `a[K]` | 1–4 | `option<T>` |
| `array_with(a, K, item)` | 1–4 | `[option<T>; N]` |
| `array_get(a, i)` | 1–4 | `result<option<T>, u64>` |
| `array_set(a, i, item)` | 1–3 | `result<[option<T>; N], u64>` |

Lengths and fixed indices use [checked unsigned constants](../const/).
Use module constants in fixed positions. Local constant aliases still
require [oarray](../../tools/oarray/). A fixed index outside the array is
a compile error. A dynamic miss preserves all 64 bits of the index.
[The trace](order.oil) shows each operand running once from left to right,
including the replacement on a miss. Both update operations return copies.
A visible function or callback with the same name takes precedence.

The first element sets the literal type. Write `[some(false), none]` to
infer it. A leading bare `none` needs context from an annotation, function
parameter or return type. Updates take the replacement type from the
receiver. A result tag leaves seven payload words, so a four-element
array cannot appear inside a result. Nested options, option errors and
function parameters of type `option<T>` with a type variable remain
unsupported.

## Verify

Run from the repository root. On Linux x64 with an ARM64 emulator, use

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/option-arrays/verify.sh --both
```

On Linux ARM64 set `QEMU_X86_64`. Without an emulator omit `--both`.
Each available Linux seed and fresh compiler builds both targets with
`--must-use --strict-borrows`. The suite compares the images byte for
byte and runs programs on each available host in ordinary, strict and
strict `--reachable` modes. To reuse staged compilers, pass a directory
containing `oil-linux-x64` and `oil-linux-arm64`.

The tests cover every slot, compare five programs with seed-built
`oarray` output and check the calling convention against equivalent
option fields in records. They fill the 16 argument words, 64 live
slots, 256 nominal types and 8,192 indexed parameters. Rejections check
diagnostic offsets and absence of an image or map. Separate cases cover
detailed types and recovery after a failed forward declaration.

On Apple silicon run `bootstrap/tests/option-arrays/verify.sh` to build and
execute locally. On Linux, check Mach-O images, signatures and diagnostics
without executing the Apple silicon programs with

```sh
work=$(mktemp -d)
bootstrap/targets/macos/rebuild.sh "$work/mac"
bootstrap/tests/option-arrays/verify.sh --darwin "$work/mac/oil-cross"
```
