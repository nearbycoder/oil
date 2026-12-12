# Final wildcards in native enum matches

Use `_ { ... }` as the last arm to handle every variant that still needs
an unconditional arm.

```oil
enum Reading { Count(u64), Label(bytes), Missing(bool) }

fn score(value: Reading) -> u64 {
    match value {
        Reading.Count(n) if n > 0 { 84 / n }
        Reading.Label(s) { len(s) }
        _ { 0 }
    }
}
```

Both `Count(0)` and `Missing` reach the wildcard. Oil evaluates the
subject once and runs guards for its tag in source order. The first
successful arm wins. Guard proofs apply only inside that arm. The
wildcard binds no payload and can be the only arm.

A wildcard cannot have a guard, take a payload, follow complete
unconditional coverage or precede another arm. Without a wildcard,
each tag still needs an unconditional arm. Even `if true` counts as a
guard. Matches on `result` and `option` still require both named arms.

## Verification

Run `bootstrap/tests/wildcards/verify.sh` from the repository root with
Python 3 on Linux. It rebuilds temporary compilers from the current
source. An optional argument selects a directory of rebuilt compilers.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run both
compilers and compare their output byte for byte per target.

The [examples](pass/) check effects, nested matches, range proofs and
loop exits. The [runner](verify.py) exercises zero through eight open
guard chains, payloads up to seven words, all 64 live local slots and
slice origins under `--strict-borrows`. Each [rejection](fail/expected.tsv)
must fail both `check --json` and `build` without creating an executable.

With both strict modes enabled, the suite also checks 32 combinations
of guard reads, skipped tags and reads in a final wildcard. Every open
path into the wildcard contributes its outstanding result obligations.
