# Checked array updates across Linux, Wasm and Windows

Run from the repository root on Linux x64 or ARM64 with Python 3 and
Node. For a full run on x64, supply QEMU and Wine or put them on PATH.

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine \
    python3 -IB bootstrap/tests/array-set-cross/verify.py --require-all
```

On ARM64 use `QEMU_X86_64`. Without `--require-all`, missing QEMU or
Wine leaves the corresponding target at **built only**. Its rejection
tests still run. Use `--only linux`, `--only wasm` or `--only pe` for
one compiler family.

The host seed builds the [Linux compiler](../../oil.oil) in temporary
storage. That compiler builds the [Wasm](../../targets/wasm/) and
[PE](../../targets/windows/) generators from source. Linux checks and
builds use `--must-use --strict-borrows`. [Node](../portable/run.mjs)
runs standalone and runtime Wasm. Wine uses a fresh temporary prefix.
The suite leaves the tracked seeds untouched.

## Runtime comparisons

Five programs run both directly and after [oarray](../../tools/oarray/)
turns each update into a record helper. Linux uses the seed for these
lowered controls. Every program must exit successfully with the exact
predicted output and no program diagnostics.

* The [matrix](cases.py) covers all 28 slots at lengths 1 through 7.
  Python updates a list copy and predicts every word of the result,
  original and alias. For each length it also checks a zero replacement
  and misses at the length, 2³², 2⁶¹, 2⁶³ plus the last index and 2⁶⁴ − 1.
* The [order trace](order.oil) keeps seven words live across a nested
  read and update. [Expected output](order.out) includes each argument
  once, even for a miss whose result is explicitly discarded.
* The [fold](flow.oil) propagates the first error through later iterations.
  Its [trace](flow.out) also checks `try` between scalar, one-word array
  and three-word array success types, including full-width errors.
* A pair of calls uses all 16 argument words with different result tags.
  The caller holds 64 live slots while evaluating the second update.
  A separate loop takes each of the hit and miss paths over a million times.

The direct programs also check loop transfers, helper precedence before
and after the call, file-private visibility and a local named `array_set`.
Linux adds a callback of the same name. The lowerer reserves the name.

## Rejections

An `@` in [each case](cases.py) marks the diagnostic byte after a UTF-8
comment. Checks cover argument order and types, width eight, invalid
payloads, incompatible result types, missing effects, unchecked arithmetic,
pending operands and the first excess argument word and local slot.
Linux and PE must agree with their own JSON reports. Wasm checks
`--locations` and repeats the exported signature failures with
`--wide-results`. Every failed build must exit 2, emit the exact diagnostic
on stderr, leave stdout empty and create neither an image nor a map.
The lowerer independently checks 29 shared diagnostics.
