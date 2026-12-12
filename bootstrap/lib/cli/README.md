# Command-line options in freestanding Oil

Build [schema.oil](schema.oil) before the other sources with the
[Linux seed](../../README.md). Only Oil is required by the library.

## Declare options once

`cli_cells(slots)` is pure and returns the required number of workspace
cells, 12 + 33 per slot. Pass 0–256 slots. Reserve this many cells in a
disjoint region and pass the **cell index** to
`cli_new(start, slots) -> result`. The success payload is the parser
handle. No zeroing is needed. Keep the region private until finished.
Handles share state and expire when their region is reused.

`cli_add(c, key, short, name, meta, doc)` returns `ok(key)` on success.
Both creation and registration need `native`. Each registration copies
the definition into its own slot. Failed registration leaves the table
unchanged. Here are two registrations for handle `c`.

```oil
let verbose = cli_add(c, 2, "v", "verbose", "", "show file names");
let limit = cli_add(c, 3, "", "max-count", "N", "limit results");
```

* Supply a unique numeric key from 2 through 9223372036854775807.
* Give a short name, a long name or both, without the leading dashes.
  Names are case sensitive. A short name is one ASCII letter or digit.
  A long name has 1–64 ASCII letters, digits or hyphens, starting with
  a letter or digit. Each spelling must be unique within its kind.
* A nonempty `meta` (up to 32 bytes) names a required value. Empty
  means a flag. The description `doc` can use up to 128 bytes.
  Supply trusted help text. The renderer writes it verbatim.

Add [usage.oil](usage.oil) to render help.
`cli_usage(c, program, operands)` needs `native, stdout`, prints the
synopsis and definitions in declaration order and returns `ok(count)`.
Use an empty operand string when none are accepted.

| Error | Meaning |
| --- | --- |
| 1 | Invalid size, workspace or handle |
| 2 | Invalid option definition |
| 3 | Duplicate key or spelling |
| 4 | No free slot |

## Tests

Run `./verify.sh` from this directory. The Python tests build both Linux
targets and run the native one. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to an absolute user-mode emulator path to run
both. Builds take place in a temporary directory.
