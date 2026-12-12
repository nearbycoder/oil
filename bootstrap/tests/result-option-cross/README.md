# Optional result successes across bootstrap targets

Run from the repository root on Linux x64 or ARM64 with Python 3.9+.
Install Node, QEMU and Wine or set the runner paths. On ARM64 set
`QEMU_X86_64` for the Linux x64 target.

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine \
    python3 -IB bootstrap/tests/result-option-cross/verify.py --require-all
```

Use `--only linux`, `--only macos`, `--only wasm` or `--only pe` to
select a compiler family. Use `--controls-only` to run the eight record
programs on a revision that predates direct option successes. The full
suite requires the direct programs to compile before testing rejections.
A missing runner gives **built only** coverage and fails `--require-all`.

The [runner](verify.py) rebuilds the compilers in temporary storage.
Linux runs each CPU's own compiler and ELF programs when possible.
The [Darwin adapter](../../targets/macos/verify_shared.py) runs the
ARM64 Mach-O compiler and programs on Linux. [Node](../portable/run.mjs)
executes standalone and runtime Wasm. The [PE verifier](../../targets/windows/verify.py)
checks the Windows x64 images and Wine executes them in a fresh prefix.
The adapter and Wine runs leave native Apple silicon and Windows testing
to their platform suites.

## Executable controls

Each control uses a concrete record with one `option<T>` field.
The [generator](cases.py) removes the declaration, constructors and
projections to give `result<option<T>, u64>` in the direct program.
Both programs must exit zero with the independently predicted stdout
and empty program stderr. Wasm also requires identical module bytes.
Native and PE record construction can emit different instructions.

* The [lookup](lookup.oil.in) tests all 100 ordered pairs of ten keys for
  each of `u64`, `bool` and `bytes`. Key 1 returns `ok(none)`. Keys 2
  and 3 return present values, including zero, false and empty bytes.
  The other keys must return the original word in `err`, including 0,
  2⁶³ − 1, 2⁶³ and 2⁶⁴ − 1. Truncating 2³² + 1, 2⁶³ + 2 or 2⁶³ + 3
  to 32 bits would turn a miss into one of the three valid keys. Each line
  prints the chosen result and the original binding after the call.
  `L` records each lookup, `V` evaluates a present payload and `A`
  follows the first successful `try`. Only absence triggers a fallback.
  `B` follows a successful fallback, including another absence.
* The [flow control](flow.oil) moves from a numeric result through all
  three optional successes and back to a numeric result. Its [trace](flow.out)
  checks which helper bodies ran after `try`. A fold writes `.` on
  entry and `+` after reading a successful accumulator. Subsequent visits
  must preserve the first error and skip their updates.
* In [branches](branches.oil), a missing selector reads neither row.
  A present `false` at key 2 reads the left row and `true` at key 3
  reads the right. The [trace](branches.out) shows the selected index,
  `✓` after a successful read, and `=` after the branch. A failed row
  skips only `✓`. A failed selector skips the entire match and `=`.
  Both branches return absence, empty bytes, nonempty bytes and errors.
* For each payload type, eight results use 16 argument words and eight
  outer tags. One scalar and thirteen copies fill all 64 live slots.
  Eight calls rotate every input through every position. The final copy
  must distinguish `err(0)`, high errors, `ok(none)` and present values
  while preserving the other seven arguments and the scalar.

## Rejections

An `@` in the [negative cases](cases.py) marks the diagnostic byte.
They check payload restrictions, construction and inference, inner and
outer match arms, mismatches at calls and joins, propagation, effects,
dropped results and both slot limits. A wrapped and an unwrapped
success must remain distinct types. The branch cases change the guard,
the types at both joins and the payloads in each arm. The payload errors
follow a three-byte `✓` on the same line to check UTF-8 byte columns.
Each payload type also exceeds the argument and local limits by one.
Wasm repeats both exported signature failures with `--wide-results`.

Each rejection must exit 2 with exact stderr, empty stdout and no image.
Linux, Darwin and PE must also produce the expected single JSON diagnostic
with its code, file, line, column and byte offsets. Native checks and builds
enable `--must-use` and `--strict-borrows`. A complete run executes 48
controls and 48 direct programs, then checks 263 rejected builds across
the six targets.
