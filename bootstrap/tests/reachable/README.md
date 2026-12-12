# Smaller Linux executables with `build --reachable`

Build the compiler from source first. From the repository root on Linux x64,
run the following commands. On ARM64 use `oil-linux-arm64` as the seed.

```sh
d=$(mktemp -d)
bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o "$d/oil"
"$d/oil" build --reachable --map "$d/app.map" bootstrap/tests/reachable/main.oil -o "$d/app"
"$d/app"
```

The example prints 42 and 7. Pass `--reachable`, `--map FILE`,
`--must-use` and `--strict-borrows` in any order before the inputs. Both Linux targets
support the flag. Plain builds, stdin compilation, `check` and `model`
keep their existing behavior. The `imageBytes` field in `check --json`
still describes an ordinary build.

## What stays in the image

The compiler follows calls from `main` and every `export fn`, including
helpers used only by an export. It keeps named callback targets, handlers
in `defer`, `and_then` and `recover`, and calls in branches that never run.
Even an unexecuted plan retains its handlers. The startup code and builtin
runtime stay intact. A trailing model declaration is validated as usual.
Only the separate `model` command generates a driver for its hooks.

The forward-reference walk visits these roots first. Without forward
edges among retained functions, their original order is preserved.
Otherwise dependency order can change literal padding and callback
distances, so even an all-live image can change size. Maps describe
only the retained functions and statements, using original file locations.

The compiler then checks every remaining function, including types,
effects, ranges, loans and cycles. With `--must-use`, even a discarded
body must consume results on every modeled path. An error prevents creation of the
executable and map. The first reported error can change with visit order.
Each discarded body temporarily uses the free image tail. The retained
image plus the largest discarded body must fit in 16 MiB. All declarations
still count toward the usual source, token, signature, plan and function
limits. Only retained statements consume extra map slots.

## Verification and measurements

```sh
python3 -IB bootstrap/tests/reachable/verify.py
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/reachable/verify.py --bench
```

The [verifier](verify.py) builds temporary compiler stages. It always builds
both targets. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run
both compilers and both targets. It compares default images against the
seed, checks map listings with [oaddr](../../tools/oaddr/), and exercises
all 24 orders of the four build flags, imports, exports, callbacks beyond
1 MiB, wildcard matches, deferred recovery, pixel storage, invalid unused
bodies, all 16,384 function slots and a bundle whose
unpruned image exceeds the size limit.

One run on an AMD Ryzen AI Max+ 395, pinned to CPU 13, gave the following
results. Each pair shows **default / --reachable**. Sizes include the
runtime. Times are native x64 wall-clock medians in milliseconds.

| Program | Functions | x64 bytes | ARM64 bytes | Build ms | Run ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| ofield | 212 / 170 | 83,264 / 69,168 | 90,576 / 74,464 | 2.267 / 2.585 | 4.795 / 4.788 |
| odoc | 339 / 293 | 130,028 / 110,386 | 144,280 / 121,876 | 3.763 / 4.060 | 5.756 / 5.712 |
| osession | 310 / 251 | 113,803 / 92,535 | 126,008 / 101,548 | 3.425 / 3.751 | 12.654 / 12.638 |
| otail | 48 / 48 | 32,675 / 32,675 | 32,740 / 32,740 | 0.742 / 0.830 | 0.117 / 0.116 |
| oil | 350 / 350 | 234,337 / 234,309 | 256,008 / 256,008 | 5.326 / 5.461 | 5.319 / 5.425 |

Each median covers 31 samples after two warmups, alternating order.
Builds include process launch and writing a fresh executable without a map.
Runs include launch and captured output. Each tool reads [oil.oil](../../oil.oil)
to compute a snapshot, describe `main`, query the impact of `read_input`,
read the last five lines or check the compiler itself, respectively.
Every sample's output is compared outside the timed interval.

These builds took longer with the extra graph walk. Runtime differences
were small and went in both directions. Timings on a shared machine are
illustrative and never determine test success. ARM64 ran under QEMU for
correctness only. Adding the option itself grew the ordinary compiler
by 904 bytes on x64 and 1,096 bytes on ARM64 relative to the prior seeds.
