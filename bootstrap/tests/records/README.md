# Checked records on Linux

Run the suite from the repository root with Python 3 on Linux x64 or
ARM64. It includes the [shuttle booking example](../../examples/records/).

```sh
bootstrap/tests/records/verify.sh
OIL_SEED=./out/oil bootstrap/tests/records/verify.sh
OIL_REF=./target/release/oil bootstrap/tests/records/verify.sh --reference-only
```

The default compiler comes from [the Linux seeds](../../seeds/). Set
`OIL_SEED` to a record-capable host executable to test a local build, or
to a directory containing `oil-linux-x64` and `oil-linux-arm64`. Older
seeds that reject record declarations will fail the positive tests.

Both Linux targets build on every native run. To execute the second
target, set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the
absolute path of the user-mode emulator. With a pair of compilers the
suite also runs the second compiler under QEMU and compares the images
for each target byte for byte.

With `OIL_REF` set or `target/release/oil` present, the suite builds the
programs with the Rust reference and Clang, checks their output against
the expected bytes, then compares the Linux programs with those runs.
Otherwise the Linux programs use the expected bytes directly.
`--reference-only` requires the Rust toolchain's `oil` executable and skips
the Linux compilers. All builds go into a temporary directory.

## Coverage

* [Positive programs](positive/) exercise the [record grammar](../../../docs/language.md#records-imports-and-results),
  layouts from one to eight fields, inclusive bounds, immutable copies, calls,
  branches, folds and sibling imports. Each `main.oil` has an exact
  `stdout` file. Programs must exit zero with empty stderr.
* [Effect traces](positive/effects/) expose duplicated, skipped or
  reordered evaluations. [Calling convention tests](positive/abi/) pass
  16 flattened words and keep eight-field results live across other calls.
* [Invalid programs](negative/) must fail checking and building. Each
  Linux build must exit 2, report the checker's diagnostic and leave
  the destination absent. Nested records and whole-record comparisons
  are among the rejected cases.
* [Bootstrap limits](limits/) separate valid reference programs that
  exceed eight fields or 16 argument slots. The [runner](verify.py)
  also generates inputs at and just beyond 256 record definitions and
  8,192 record parameters across all functions.

The suite covers the shared scalar-field subset with a unit `main`.
It exercises trailing commas in record declarations, calls and parameter
lists. The native run adds tagged values, every supported enum width,
argument and return layouts, scope, effect and exhaustiveness checks,
mixed imports, full-width payloads and rejection of overflowing arithmetic.
The reference-only pass runs the shared record fixtures and capacity cases.
For additional reference enum checks, run `cargo test --test variants`.
