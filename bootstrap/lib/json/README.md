# JSON in freestanding Oil

Use [the Linux seed](../../README.md) with these sources before your
caller. Only the compiler's built-in workspace is required. Library calls
on data need `native`. They do no I/O and reserve no global state.

## Storage and errors

All numeric arguments are `u64`. Spans use packed byte addresses and
lengths within the 33,554,432-byte workspace. Byte 8 starts cell 1.
Empty spans may begin one past the last byte. Keep source and destination
allocations separate. Output capacities are in bytes and include no
terminator. Checked string writes leave the destination unchanged on
failure.

For functions returning `result`, match `ok(n)` or `err(error)`. Decode
errors with `json_error_code(error)` and `json_error_offset(error)`.
Offsets count bytes from zero in the supplied input. EOF is the input
length. Errors unrelated to input position have offset zero.

| Code | Meaning |
| --- | --- |
| 1 | Invalid bounds, configuration or overlapping allocations |
| 2 | Output capacity too small |
| 3 | Invalid JSON string |

## Decode strings

[strings.oil](strings.oil) works on its own. Supply one complete quoted
token without outer whitespace. `json_string_size(start, size)` checks
it and returns the decoded UTF-8 length. `json_unquote(start, size, dest,
capacity)` writes the decoded bytes and returns their length. Embedded
NULs survive. The decoder accepts all JSON escapes, including paired
UTF-16 surrogate escapes. It requires shortest-form UTF-8 encoding of
Unicode scalar values. There is no normalization or replacement.

A malformed UTF-8 sequence points to its lead byte. An unmatched
surrogate points to its backslash. Invalid escape letters, bad hexadecimal
digits, raw controls and trailing bytes point to the offending byte.

## Verification

Run `bootstrap/lib/json/verify.sh` from the repository root with Python 3
on Linux. It builds both Linux targets and runs the host binaries. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute emulator
path to execute the other target as well. String checks compare decoded
bytes with Python's JSON library and exercise strict Unicode rejection,
offsets, bounds and capacity failures.
