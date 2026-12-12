# Optional result successes across bootstrap targets

Run from the repository root on Linux x64 or ARM64 with Python 3.9+.
Install Node, QEMU and Wine or set the runner paths. On ARM64 set
`QEMU_X86_64` for the Linux x64 target.

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine \
    python3 -IB bootstrap/tests/result-option-cross/verify.py --require-all
```

Use `--only linux`, `--only macos`, `--only wasm` or `--only pe` to
select a compiler family. Use `--controls-only` to run the five record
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

* The [lookup](lookup.oil.in) tests all 36 ordered pairs of six keys for
  each of `u64`, `bool` and `bytes`. Keys 0, 2⁶³ and 2⁶⁴ − 1 miss with
  the original key. Key 1 returns `ok(none)`. Keys 2 and 3 return
  present values, including zero, false and empty bytes. Each line
  prints the chosen result and the original binding after the call.
  `L` records each lookup, `V` evaluates a present payload and `A`
  follows the first successful `try`. Only absence triggers a fallback.
  `B` follows a successful fallback, including another absence.
* The [flow control](flow.oil) moves from a numeric result through all
  three optional successes and back to a numeric result. Its [trace](flow.out)
  checks which helper bodies ran after `try`. A fold writes `.` on
  entry and `+` after reading a successful accumulator. Subsequent visits
  must preserve the first error and skip their updates.
* Eight optional successes use 16 argument words and eight outer tags.
  Thirteen more result bindings and one scalar fill all 64 live slots.
  The program reads back the final copy and the other seven arguments.

## Rejections

An `@` in the [negative cases](cases.py) marks the diagnostic byte.
They check payload restrictions, construction and inference, inner and
outer match arms, mismatches at calls and joins, propagation, effects,
dropped results and both slot limits. A wrapped and an unwrapped
success must remain distinct types. Wasm repeats both exported signature
failures with `--wide-results`.

Each rejection must exit 2 with exact stderr, empty stdout and no image.
Linux, Darwin and PE must also produce the expected single JSON diagnostic
with its code, file, line, column and byte offsets. Native checks and builds
enable `--must-use` and `--strict-borrows`. A complete run executes 30
controls and 30 direct programs, then checks 209 rejected builds across
the six targets.
