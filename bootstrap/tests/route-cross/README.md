# Generic routes and wide record layouts across bootstrap targets

Run from the repository root on Linux x64 or ARM64 with Python 3.9+,
Bash, Node, QEMU and Wine. On ARM64 set `QEMU_X86_64` instead.

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine \
    python3 -IB bootstrap/tests/route-cross/verify.py --require-all
```

Use `--only linux`, `--only macos`, `--only wasm` or `--only pe` to select
a compiler family. Use `--controls-only` to run the five equivalent
programs that also work on [v0.2.0](../../../docs/releases/v0.2.0.md).
A missing runner gives **built only** coverage. With `--require-all` every
selected target must execute its programs.

The [runner](verify.py) builds compilers from checkout sources in
temporary storage and reuses the [option array checker](../option-array-cross/verify.py).
It runs each Linux CPU's compiler and ELF images when possible.
The [Darwin adapter](../../targets/macos/verify_shared.py) runs the ARM64
Mach-O compiler and programs on Linux. [Node](../portable/run.mjs) runs
both standalone and runtime Wasm. The [Windows verifier](../../targets/windows/verify.py)
checks PE structure and unwind frames before Wine runs each image in a
temporary prefix. Native Apple silicon and Windows runs remain separate.

## Behavior and controls

Each program must exit zero with empty stderr and exactly the predicted
stdout. [Python](routes.py) computes expected values or reads a fixed
trace. Neither compiler output nor the v0.2 controls supply the oracle.

* The [route template](route.oil.in) splits at `// consumer`. The driver
  receives two ordered source files. The first declares `Route<T>`, reads
  a stop with `array_get`, updates a copy with `array_with` and converts
  an invalid index to `Problem.Past(index)`. The second propagates that
  error, then puts a successful route on the error side of another result.
  This tests a source boundary in one build. Separate package resolution
  and interface version checks belong to the project tooling.
* For each of `u64`, `bool` and `bytes`, the matrix covers all eight masks
  of three optional stops. Each row gets reads at 0, 1, 2, 3, 2³² + 1,
  2⁶³ + 2 and 2⁶⁴ − 1. A dash means absence. `<0>`, `<false>` and `<>`
  denote present values. The output includes the original and its alias.
  Controls replace the array field with three concrete option fields.
* When a route starts with `none` and a later stop is present, the
  constructor infers the payload from that stop. The empty route has
  an explicit type. The [substitution cases](types.oil) also exercise
  all-absent arrays whose type comes from a later field or an update
  base. An unannotated standalone `[none, some(false)]` still fails.
* The [evaluation trace](flow.out) checks [out-of-order labels](flow.oil)
  and once-only evaluation. `RABCD` constructs a route, `IV` evaluates
  the index and replacement even on a miss, and `WJX` evaluates both
  overrides before the base. A failed update skips the checked read
  `K`. A failed read skips `S`. The control passes arrays to concrete
  record helpers in the same order.
* [Layout probes](layout.py) cover every record width from 1 to 16 words.
  The first six wrap unsigned arrays. Larger ones also contain arrays of
  two-word options and a trailing boolean. Distinct high words, option
  tags and scalar neighbors expose swapped fields and unintended padding.
  The control passes the arrays and flag separately.
* At widths 1–15 the probes copy both `ok` and `err` through calls and
  `try`. Width 16 uses a plain record. Each call fills 16 argument words.
  The outer result tag consumes one extra live slot. Copies and scalar
  bindings fill all 64 slots. A second build adds one argument word or
  one live word at each width and must fail at the marked byte. These
  checks establish observable slot counts and copy order. They do not
  require identical register assignments across platforms.
* Two additional direct programs check [four substitutions](types.oil)
  that all change between the result arms and [wide unsigned arrays](words.oil).
  A 65,536-iteration loop moves from a 15-word result payload to a numeric
  result, with failures on both source and destination. An eight-field,
  16-word record puts its only array after an eleven-word prefix.

## Rejections

An `@` in [each negative input](routes.py) marks the exact byte after
adding a UTF-8 comment. Cases cover recursive records at the offending
field name, invalid bounds and substitutions, inference, nominal identity,
mismatched result arms, updates, effects, dropped results and export
restrictions. Non-array records retain their eight-word limit and their
seven-word result payload limit. Arrays, options and enum payloads retain
their earlier restrictions.

A rejected build must exit 2, emit the exact diagnostic on stderr, write
nothing to stdout and leave no image or requested map. Linux, Darwin and
PE checks must also agree on the JSON diagnostic including code, path,
line, column and byte offsets. Linux and Darwin use `--must-use` and
`--strict-borrows`. Wasm uses `--locations` and repeats export failures
with `--wide-results`.

A full run covers 30 controls, 42 direct executions and 731 rejected builds.
