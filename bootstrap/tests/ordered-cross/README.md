# Ordered unsigned subtraction across bootstrap compilers

Run on Linux x64 or ARM64 with Python 3 and Node. From the repository root run

```sh
bootstrap/tests/ordered-cross/verify.py
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine bootstrap/tests/ordered-cross/verify.py --require-all
```

The runner looks for QEMU and Wine on PATH. Use `QEMU_X86_64` on ARM64.
Without QEMU, the native host still builds both Linux targets. Without
Wine, the [PE verifier](../../targets/windows/verify.py) still checks
the images. The runner reports skipped execution. Use `--require-all`
to fail if either tool is missing.

Each host rebuilds [the native compiler](../../oil.oil) from its seed,
then builds the Wasm and PE generators from source. It runs its own Linux
executables, both Wasm modes through [Node](../portable/run.mjs) and
Windows x64 images through Wine in a temporary prefix. QEMU runs the
other Linux compiler, generators and Linux outputs. Node and Wine stay
on the physical host. Wine does not verify execution on Windows hardware.

## What the 64 programs test

* The [matrix](cases.py) takes all 36 pairs from `0`, `1`, the two
  neighbors across the sign bit, `u64::MAX - 1` and `u64::MAX`. Each pair
  goes through four comparisons in both operand orders. Python predicts
  the selected arm and absolute difference independently. The arm marker
  makes equality observable. All 288 results use locals copied from
  record fields and reuse the last of 64 live slots.
* [The effect trace](effects.oil) checks labeled argument evaluation
  order, one call in the selected arm, the enclosing proof after a nested
  guard and the next statement's reversed comparison. A small overlapping
  `u8` example checks the upper bound in both arms.
* 52 shared rejections cover reversed operands in either arm, division
  when equality is possible, unrelated fields, copies, updates, effectful
  calls and stale proofs after joins or reuse of a frame, slot or name.
  Each build must exit 2 with empty stdout, the exact diagnostic and byte
  offset, and no image. Native and PE `check` must agree with `build`.
  Wasm calls underflow `possible subtraction underflow`. Native and PE
  use `possible underflow`. PE also reports file, line and column.
* Nine small programs track eight differences and one shared proof. Each accepting compiler
  must produce the expected stdout and exit zero. A change in acceptance
  or diagnostic location fails the test. In the generated cases `@` marks
  the expected byte and `~` marks a target-specific alternative.

| Guarded operation | Native | Wasm | Wasm runtime | PE |
| --- | --- | --- | --- | --- |
| `p.x - p.y` under `p.x > p.y` | Reject | Reject | Reject | Run |
| `p.x - b` in the else arm of `b > p.x` | Reject | Reject | Reject | Run |
| `42 / (a - b)` in the else arm of `a <= b` | Run | Run | Run | Run |
| `a - 1 - b` under `a > b` | Reject | Run | Run | Reject |
| Guarded enum payload minus a local | Reject | Run | Run | Run |
| Guarded fold accumulator minus a local | Reject | Run | Run | Run |
| Difference inside `while a > b` | Reject | Requires runtime | Run | Run |
| Unreachable strict arm, ranges touch | Run | Run | Run | Reject |
| Unreachable strict arm, disjoint ranges | Reject | Run | Run | Reject |

The last two cases reduce to `if a>b {a-b} else {b-a}` with `a` in
`0..=1` and `b` in either `1..=3` or `2..=3`. The strict arm is unreachable
in both. [Native](../../oil.oil) requires a nonnegative upper bound for
the difference. [PE](../../targets/windows/expressions.oil) requires a
positive upper bound in that arm. [Wasm](../../targets/wasm/compile.oil)
accepts the order proof and saturates both inferred bounds at zero.
These cases exercise the reachable else arm at runtime.

A complete two-host run compares all 38 images byte for byte across
hosts, executes 66 programs and checks 564 rejected builds. The counts
include both Linux targets and both Wasm modes.
