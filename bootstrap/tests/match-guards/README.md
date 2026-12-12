# Match guards on enum variants

A guard is a boolean expression between the payload binding and the arm
body. The binding is visible in both. For example, the direct comparison
below proves that `n` is a safe divisor inside the first arm.

```oil
enum Value { Number(u64), Flag(bool) }

fn score(value: Value) -> u64 {
    match value {
        Value.Number(n) if n != 0 { 84 / n }
        Value.Flag(b) if b { 1 }
        Value.Number(n) { 0 }
        Value.Flag(b) { 0 }
    }
}
```

Oil evaluates the subject once. Only guards for the selected variant run,
in source order, until the first true guard or the unconditional arm.
Every variant needs exactly one unconditional arm after its guards, even
if a guard is `true`. The checker verifies the effects and result types of
all arms. Direct comparisons narrow integer bounds inside the selected
body only. A failed guard contributes no proof to a later arm. The built-in
`ok` and `err` result arms keep their existing syntax.

Run `bootstrap/tests/match-guards/verify.sh` with Python 3 on Linux. It
builds temporary compilers from the current source. To test compilers
you already built, pass a directory containing `oil-linux-x64` and
`oil-linux-arm64`. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64
to the other target's emulator to run both compilers, compare their
images per target and execute both sets of programs.

The [effect trace](pass/order.oil) checks evaluation order and short
circuiting. The [loop test](pass/loops.oil) transfers control out of
guards and bodies. The [generated program](verify.py) interleaves all
eight tags with seven-field payloads at the 64-slot limit. Each
[invalid program](fail/expected.tsv) must fail both `check --json` and
`build` with the expected diagnostic and leave no executable.
