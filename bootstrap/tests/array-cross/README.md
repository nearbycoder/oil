# Fixed arrays across Linux and WebAssembly

Run from the repository root on Linux with Python 3 and Node. On x64,
use the following command to require ARM64 execution under QEMU.

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/array-cross/verify.py --require-all
```

On ARM64 set `QEMU_X86_64` instead. The runner also looks on PATH.
Without QEMU, omit `--require-all` to build both Linux targets, run the
host executables and run both Wasm modes. The runner reports the skip.

Each available Linux host starts with its own seed and builds the
[native compiler](../../oil.oil) and [Wasm generator](../../targets/wasm/)
in temporary storage. Each compiler host builds both Linux targets and
both Wasm modes. QEMU runs the guest tools and guest executables.
[Node](../portable/run.mjs) instantiates each module on the physical
host and calls `main` with output captured through `oil.emit_byte`.

## What the suite checks

* The [matrix](cases.py) covers all 36 positions across widths 1 through
  8 using numeric indexes, constant expressions and positional records.
  Python predicts the unsigned values, including wraparound, and every
  printed effect. The bound cases read locals after calls and folds.
  The direct cases read literals and call results immediately. Each
  literal prints every element once in source order, including the
  elements on either side of the selected word.
* Numeric and computed indexes and widths must generate identical images.
  Equivalent records must also match byte for byte for bound reads on
  every target and direct reads on Linux. For direct reads, Wasm can use
  `select` for arrays and a temporary for records. Both programs must
  produce the same exact output. Equal layouts do not allow implicit
  conversions between arrays and records.
* [The flow example](flow.oil) checks nested literals, both match arms,
  a guarded divisor and the original binding against [a fixed trace](flow.out).
  Another program reads an eight-word literal with all 16 argument words
  and 64 local slots in use.
* The update matrix applies `array_with` at all 36 positions to both a
  binding and a call result. Python predicts every word of the original,
  its alias and both copies. The call prints every element once,
  including the overwritten word, before the replacement prints once.
  Literal and computed update indexes must produce identical images.
  A separate control constructs each copy from ordinary reads and a new
  array literal. It must print the same trace regardless of code generation.
* [Nested updates](updates.oil) check the [exact order of effects](updates.out)
  when a read discards both replacements, a fold updates its accumulator
  and one update supplies another's replacement. The loop uses `continue`
  in the receiver and `break` in the replacement for a one-word array.
* The 94 rejections include one-past indexes on reads and updates at
  every width, width mismatches, invalid constants, unchecked arithmetic,
  missing effects and the first excess argument and local. An update
  index cannot come from a parameter, a local alias or a call, even
  under a guard or inside arithmetic. A jump cannot leave the replacement
  for a multiword array. An `@` marks the expected byte. A UTF-8 comment
  precedes each test. For a second index on `[1][0]`, Linux reports `}` and
  Wasm reports `expected an array` at the same opening bracket.

Native checks and builds enable `--must-use` and `--strict-borrows`.
The suite verifies native JSON diagnostics and Wasm `--locations`.
Every failed build must exit 2 with empty stdout, the exact diagnostic
on stderr and no output file or map. The checks remain active under
`python3 -O`.

A full run executes 12 programs on each of 4 targets from both compiler
hosts, checks 752 rejected builds and compares all 48 images across hosts.
