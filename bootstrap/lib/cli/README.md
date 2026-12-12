# Command-line options in freestanding Oil

Build [schema.oil](schema.oil) before the other sources with the
[Linux seed](../../README.md). Only Oil is required by the library.

## Declare options once

`cli_cells(slots)` is pure and returns the required number of workspace
cells, 17 + 36 per slot. Pass 0–256 slots. Reserve this many cells in a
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

## Scan options and operands

Add [scan.oil](scan.oil). Call `cli_start(c, first, mixed)` after
registering options. `first` is a zero-based index into Oil's arguments
(excluding the program name), from 0 through `argc()`. This allows
skipping a subcommand. Success returns `ok(0)`. Call it again to reset
the same table for a second pass. Both start and scan need `args, native`.

Repeatedly match `cli_next(c)`. Stop on `err(code)` or `ok(0)` (end).
These results repeat until restart. A successful event gives `ok(1)`
for an operand or `ok(key)` for an option.

* With `mixed = true` options and operands occur in input order. With
  `false`, the first operand makes all subsequent words literal.
* A lone `-` and an empty word are operands. In option mode `--`
  switches to literal operands without producing an event.
* Long names require an exact match. Use `--name=value` or
  `--name value`. Only the first equals sign separates the name, so
  `--name=` is an explicit empty value. Flags reject any equals sign.
* Short flags cluster. A value-taking option consumes the entire rest
  of its word, or the next word even if empty, option-like or `--`.
  For example `-abp=x` supplies `=x` to `p` after flags `a` and `b`.
  At most 4096 short option bytes are scanned per cluster because
  bootstrap byte access scans from the beginning each time.

`cli_arg(c)` and `cli_byte(c)` identify the current event or error with
zero-based argument and byte indices. Operands start at byte 0. Short
options point to their letter, long options to their first name byte,
and error 8 to the unexpected equals sign. End points to argument `argc()`.
`cli_value(c)` returns zero for a flag, error or end, otherwise a nonzero
view of the value or operand. These three queries need `native` and
return zero for an invalid handle. A view survives later scans. Its
bytes are the suffix of `arg(cli_index(view))` starting at
`cli_offset(view)`. Both projections are pure.

| Scan error | Meaning |
| --- | --- |
| 5 | Start index out of range or scan not started |
| 6 | Unknown option |
| 7 | Required value missing |
| 8 | Value supplied to a flag |
| 9 | Short option cluster too long |

## Check the complete command line

Use `cli_rule(c, key, low, high, group)` after registration and before
the first start. Call with key 1 for operands. The inclusive occurrence
bounds default to 0 and 9223372036854775807. Options with the same nonzero
group ID exclude one another. An option can repeat within its own limit.
Operands require group zero. Each call replaces that key's rule and
returns `ok(key)`. The first successful start freezes the definitions.

`cli_parse(c, first, mixed)` starts a fresh scan and consumes every
event through end or the first error. Success returns the operand
count. It needs `args, native`. The same checks apply to `cli_next`.
A maximum or exclusion violation points at the offending option or
operand. Minimums are checked at end, operands first and then options in
declaration order.

* `cli_key(c)` gives the current key, including on a scan error where
  the key is known. It returns 0 for an unknown key, end or bad handle.
* `cli_count(c, key)` and `cli_last(c, key)` return the count and last
  value view for that key. Both start at `ok(0)` and reset on restart.
  Flags always have a zero view. Errors preserve results for the
  successfully scanned prefix and exclude the rejected event.
* Rule setup and queries need `native`. Key lookups scan the table.
  For a command that changes behavior based on late options, save
  the query results before restarting to process operands.

| Error | Meaning |
| --- | --- |
| 16 | Unregistered key |
| 17 | Invalid bounds or an operand exclusion group |
| 18 | Too few occurrences |
| 19 | Too many occurrences |
| 20 | Mutually exclusive options |
| 21 | Definition or rule change after start |

## Work with a value

Add [values.oil](values.oil) after the scanner. These operations accept
views from `cli_value`. A whole argument is available as
`arg(cli_index(view))` when the offset is zero. Oil has no conversion
from an attached suffix to a standalone `bytes` string.

* `cli_has_value(view)` recognizes a valid suffix, including an empty
  one. `cli_equal(view, text)` compares a valid view byte for byte.
* `cli_length(view)` gives the byte count. `cli_byte_or(view, i, fallback)`
  reads one byte at a relative index. Invalid views have length zero,
  compare unequal to all strings and return the fallback on every read.
* `cli_copy(view, dest)` copies into a checked packed `slice` with no
  terminator and returns `ok(length)`. An absent or invalid view gives
  error 10, an invalid or short destination error 11. No partial copies.
  Use a destination outside the live parser region.

All need `args`, with `native` also required for copying. Bulk copies and
comparison of attached suffixes can take quadratic time because of Oil's
`byte_or`. Whole-argument equality uses the native linear comparison.

## Validate numeric operands and values

Add [numbers.oil](numbers.oil) after the view helpers.
`cli_number(view, low, high)` accepts one or more ASCII decimal digits,
including leading zeros. It rejects signs, spaces, separators and any
trailing characters. Use `cli_size(view, low, high)` for a byte count
with an optional, case-sensitive suffix.

| Suffix | Multiplier |
| --- | --- |
| None, `B` | 1 |
| `kB`, `MB`, `GB`, `TB`, `PB`, `EB` | Successive powers 1–6 of 1000 |
| `KiB`, `MiB`, `GiB`, `TiB`, `PiB`, `EiB` | Successive powers 1–6 of 1024 |

Both functions need only `args`. They accept option values and operands
alike, return `ok(n)` for an inclusive in-range result and leave scanner
state unchanged. Overflow is checked before multiplication. Bad syntax
takes precedence over overflow. For example `4KiB` gives 4096 while
`4KB` is rejected. Numeric inputs are limited to 4096 bytes including
any suffix because of repeated `byte_or` scans.

| Error | Meaning |
| --- | --- |
| 10 | Absent or invalid view |
| 12 | Reversed bounds or maximum above 9223372036854775807 |
| 13 | Invalid number or suffix |
| 14 | Outside requested range |
| 15 | Numeric input longer than 4096 bytes |

## Tests

Run `./verify.sh` from this directory. The Python tests build both Linux
targets and run the native one. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to an absolute user-mode emulator path to run
both. The scanner is compared with Python’s `getopt` and `gnu_getopt`
on their shared syntax. Numeric tests compare decimal and scaled values
against Python integers at both sides of each limit. Builds take place in a temporary directory.
