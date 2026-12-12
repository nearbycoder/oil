# Signed integers in binary packets

Pass [wire.oil](wire.oil) and your program to the [Oil compiler](../../README.md).
The library uses only Oil and the existing checked slice operations. All
public calls require `native`. They reserve no workspace and perform no I/O.

## Interface

Offsets count bytes from the start of the supplied slice. A field may
start at any alignment. The representation is two's complement. One byte
has the same representation in both orders.

| Signed type | Order | Read | Write | Bytes |
| --- | --- | --- | --- | --- |
| `i8` | Either | `wire_read_i8` | `wire_write_i8` | 1 |
| `i16` | Little | `wire_read_i16_le` | `wire_write_i16_le` | 2 |
| `i16` | Big | `wire_read_i16_be` | `wire_write_i16_be` | 2 |
| `i32` | Little | `wire_read_i32_le` | `wire_write_i32_le` | 4 |
| `i32` | Big | `wire_read_i32_be` | `wire_write_i32_be` | 4 |

* Readers take `(borrow data: slice, at: u64)`. Each returns a typed
  result such as `result<WireI16, u64>`. The record's `.value` field has
  the exact signed type in the table. Oil requires a concrete record to
  carry a [signed width](../../tests/signed-narrow/) through a result.
* Writers take `(data: slice, at: u64, value: i16)` for a 16-bit field,
  with `i8` or `i32` for the other widths. The compiler must prove the
  value fits. Success returns `ok(bytes_written)` and changes only the
  field. There is no implicit conversion of unsigned variables.
* Both directions return `err(22)` for an invalid slice and `err(34)` if
  the field extends outside a valid slice, including an empty view or an
  offset of `18446744073709551615`. Failed writes leave all bytes intact.

This helper reads a big-endian field and rewrites it in little-endian
order in the same buffer. The reader's loan ends at the call.

```oil
fn reverse_field(data: slice, at: u64) -> result needs { native } {
    let n = try wire_read_i16_be(data, at);
    wire_write_i16_le(data, at, n.value)
}
```

## Weather station packet

The [gateway](examples/packet.oil) adds an eight-byte network-order
header to a six-byte little-endian sensor payload. It checks capacity
before writing the first field. The decoder accepts a longer buffer,
reads only the first 14 bytes and returns `err(71)` for an unknown version.

| Offset | Field | Encoding | [Example](examples/main.oil) value | Hex bytes |
| --- | --- | --- | --- | --- |
| 0 | Version | `u8` | 1 | `01` |
| 1 | Signal in dBm | `i8` | −73 | `b7` |
| 2 | Local UTC offset in minutes | `i16` big | −360 | `fe 98` |
| 4 | Unix time in seconds | `i32` big | 1700000000 | `65 53 f1 00` |
| 8 | Temperature in hundredths of °C | `i16` little | −525 | `f3 fd` |
| 10 | Elevation in millimetres | `i32` little | 1234567 | `87 d6 12 00` |

From this directory on Linux x64, build and print the decoded example.
Use `oil-linux-arm64` on Linux ARM64.

```sh
d=$(mktemp -d)
../../seeds/oil-linux-x64 build --must-use --strict-borrows \
    wire.oil examples/packet.oil examples/main.oil -o "$d/weather"
"$d/weather"
```

The example checks field widths and version only. Its signed 32-bit
timestamp ends at 2147483647 seconds. Applications must check any
physical limits or additional protocol rules.

## Bounds and limitations

Multi-byte operations first narrow the caller's slice to the whole
field with `subslice`. All subsequent indices are small and relative
to that field. Reads sign-extend the high byte and combine the remaining
bytes as nonnegative digits. For a negative input, adding 2³² in signed
64-bit arithmetic gives a nonnegative value with the required low bytes.
Oil lacks a signed-to-unsigned cast, so conversion uses eight bit steps
per byte. The underscore helpers and `WireOctet` are implementation details.

A read returns a copy. Writes are visible through overlapping views.
[Strict borrowing](../../tests/exclusive/) tracks related descriptors,
but separately created slices can still overlap. Callers must coordinate
access. Multi-byte writes are separate stores. The bounds check covers
one field per call, so preflight the complete packet if a short buffer
must leave every field unchanged.

## Verification

Run `bootstrap/lib/wire/verify.sh` from the repository root. It checks
seed hashes, checks and builds with `--must-use --strict-borrows` and runs
the host binaries. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
the emulator executable to run both targets and compare the images from
both seeds for each target. Without an emulator the guest is build-only.

The [Oil vectors](tests/vectors.oil) cover every `i8` and `i16`, 65,536
paired high and low halves for `i32`, and 14 fixed 32-bit cases including
both endpoints. Reads use independently populated bytes. Writes start
with complemented bytes and check the exact result and adjacent guards.
[Bounds tests](tests/bounds.oil) cover unaligned views, every truncated
field length, invalid spans, aliases and the workspace ends. The
[packet tests](tests/packet.oil) check the bytes above and every shorter
prefix. The shell driver also checks compiler diagnostics for invalid
arguments, discarded results and writes during loans.
