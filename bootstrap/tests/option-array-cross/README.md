# Fixed arrays of scalar options across bootstrap targets

Run from the repository root on Linux x64 or ARM64 with Python 3.9+,
Bash, Node, QEMU and Wine. On ARM64 set `QEMU_X86_64` instead.

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine \
    python3 -IB bootstrap/tests/option-array-cross/verify.py --require-all
```

Use `--only linux`, `--only macos`, `--only wasm` or `--only pe` to select
a compiler family. On a revision with [oarray](../../tools/oarray/) but
without native option arrays, use `--controls-only` to run the lowered
programs and the lowerer's shared rejection cases. Missing runners leave
**built only** coverage and fail `--require-all` for the selected targets.

The [runner](verify.py) builds compilers and oarray from source in
temporary storage. Linux executes each CPU's compiler and programs
when available. The [Darwin adapter](../../targets/macos/verify_shared.py)
runs the ARM64 Mach-O compiler and its programs on Linux.
[Node](../portable/run.mjs) runs standalone and runtime Wasm. The
[PE verifier](../../targets/windows/verify.py) checks each x64 image
before Wine executes it in a fresh prefix. Native Apple silicon and
Windows execution remain separate platform checks.

## Expected output

Each of six programs runs directly and after lowering to ordinary
records and helpers. Each execution must exit zero with empty program
stderr and exactly the independently predicted stdout.

* Three [generated matrices](cases.py) cover all 30 presence patterns
  across lengths 1 through 4 for each of `u64`, `bool` and `bytes`.
  Every slot gets a constant read, two `array_with` copies and a dynamic
  `array_get`. Lengths 1 through 3 also get two `array_set` attempts at
  each index. Python copies lists and predicts each result, the original
  row and its alias. A dash means absence, angle brackets enclose a
  present value (including `<0>`, `<false>` and `<>`), and `!` precedes
  the full error index. Misses include the length, 2³², 2⁶¹, 2⁶³ plus
  the last valid index and 2⁶⁴ − 1.
* The [flow program](flow.oil) tests contextual `none`, ordinary locals
  named `none` and `some`, and nested updates. Its [trace](flow.out)
  records the receiver and each element (`RABC`), index calls (`I`),
  replacement evaluation even on misses and which steps follow `try`.
  A fold must retain the first error across later iterations.
* The [slot program](slots.oil) fills all 16 argument words and 64 live
  slots, first with eight-word arrays and then with two six-word array
  results and plain unsigned words. Only the live slot count includes
  the outer result tags. Its [output](slots.out) checks copies, both
  result arms and seven- and eight-element `u64` operations.
* A [loop](cases.py) repeats hits, absence, present zero and misses
  over 1,048,576 iterations to expose unbalanced stack operations.

The direct suite also checks calls before and after helper declarations,
file-private visibility across separate inputs, and native callbacks.
The lowerer reserves the operation names.

## Rejection checks

An `@` in [each rejection](cases.py) marks the exact byte after a UTF-8
comment has been added. Cases include checked arithmetic, one-past
indices, lengths outside 1–4, an eight-word update result, type mismatches
between equal-sized values, missing context, generic function option
binders, nested options, option errors, effects, dropped results and the
first word beyond each slot budget. The lowerer independently checks 87
shared failures. It accepts local constant aliases for fixed indices
and additional result shapes through generated records.

A rejected build must exit 2 with exact stderr, empty stdout and no
image or requested map. Linux, Darwin and PE checks require the matching
single JSON diagnostic including code, path, line, column and byte offsets.
Linux and Darwin use `--must-use --strict-borrows`. Wasm uses `--locations`
and repeats export failures with `--wide-results`.

A complete run executes 36 controls and 57 direct programs, and checks
682 rejected builds across the six targets.
