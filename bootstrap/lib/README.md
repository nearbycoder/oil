# Freestanding Oil libraries

Build with a [Linux seed](../README.md). Each guide lists the source files
to include, the effects required by its operations and how to
run the tests. Libraries that use the workspace document the ranges a
caller must reserve.

| Task | Libraries |
|---|---|
| Decode and classify text | [UTF-8](utf8/), [Unicode properties](utf8/unicode/) |
| Read and write data | [Byte codecs](codec/), [CSV](csv/), [DEFLATE](inflate/), [JSON](json/), [Buffered streams](streams/) |
| Build commands and manage failures | [CLI options](cli/), [Deferred effects and retries](effect/) |
| Track state | [Owned storage and loans](owned/), [Arenas](arena/), [Scoped byte regions](regions/), [Collections and vectors](collections/), [Bit sets](bitset/), [Binary key map](keymap/) |
| Coordinate workers | [Stream reactor](reactor/), [Cooperative tasks](tasks/), [Deadline scheduling](schedule/), [Binary channels](channel/), [UTF-8 workers](../examples/workers/), [Concurrent key/value service](../examples/kv/) |
| Work with numbers and dates | [Checked arithmetic](checked/), [Native signed integers](../tests/signed-native/), [Signed integer helpers](int/), [Signed decimals](decimal-signed/), [Software binary32](float32/), [Signed statistics](statistics/), [Fixed point](fixed/), [Time](time/) |
| Handle requests and filenames | [HTTP](http/), [WebSocket frames](websocket/) and [message reassembly](websocket/session.md), [Paths](path/), [Application files](files/) |
| Draw and exchange pixels | [Checked two-dimensional views](grid/), [Raster operations](raster/), [Images](image/) |
| Simulate movement and input | [Game simulation and navigation](game/) |

## Byte and number helpers

The following functions need no capabilities or workspace cells. Pass the
library sources and the calling program to the [self-hosted compiler](../README.md).
[ascii.oil](ascii.oil) and [hex.oil](hex.oil) each work alone.
[parse.oil](parse.oil) needs `ascii.oil`. All files share one namespace.

## Convert decimal to hexadecimal

Run this example from the repository root on Linux x64 or ARM64. Only
the caller needs permission to read arguments and write output.

```sh
cd bootstrap
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d)
cat >"$d/convert.oil" <<'OIL'
fn main() -> unit needs { args, native, stdout } {
    match parse_decimal(arg(0)) {
        ok(value) {
            for i in range(hex_len(value)) {
                let ignored = emit_byte(hex_byte(value, i));
            };
            print("")
        }
        err(code) { print(code) }
    }
}
OIL
"./seeds/oil-$target" build lib/ascii.oil lib/parse.oil lib/hex.oil \
    "$d/convert.oil" -o "$d/convert" --target "$target"
"$d/convert" 3735928559
```

The program prints `deadbeef`. Use a fresh output path on each build.

## Parsing

`parse_decimal(input: bytes) -> result` accepts one or more ASCII decimal
digits. `parse_hex(input: bytes) -> result` also accepts `a` through `f` and
`A` through `F`. Leading zeros are allowed in either base. Both functions
consume the whole input and report the first error from left to right.
These portable functions keep the maximum of 9223372036854775807
(`7fffffffffffffff`) so their results fit the Wasm single-word ABI.

For the full unsigned range on Linux, include [parse_u64.oil](parse_u64.oil)
alongside `ascii.oil` and use `parse_decimal_u64` or `parse_hex_u64`.
These functions use a separate tag and return the following values.

| Result | Meaning |
| --- | --- |
| `ok(n)` | Unsigned value from 0 through 18446744073709551615 (`ffffffffffffffff` in hex) |
| `err(1)` | Empty input |
| `err(2)` | Invalid digit, including signs, whitespace, separators and the `x` in `0x` |
| `err(3)` | Value exceeds the largest `u64` |

The parser checks each digit against the remaining range before multiplying
and adding. A result-valued fold preserves the first error, even if a later
digit would have caused a different error.

## Hex formatting

`hex_len(n: u64) -> u64` returns the number of digits, from 1 to 16.
`hex_byte(n: u64, index: u64) -> u64` returns the ASCII code at a zero-based
index from the left, or 0 past the end. Formatting covers the full `u64`
range, uses lowercase letters and omits prefixes and padding. Zero formats
as the single byte `48` (`0`). The caller can consume the digits individually
without allocating a new string.

## ASCII

The following predicates take a `u64` and return a `bool`. All reject values
above 127, including the EOF sentinel 256.

| Function | Accepted bytes |
| --- | --- |
| `ascii_is_upper`, `ascii_is_lower` | `A`–`Z`, `a`–`z` respectively |
| `ascii_is_alpha`, `ascii_is_alnum` | Letters, or letters and decimal digits respectively |
| `ascii_is_digit`, `ascii_is_hex_digit` | Decimal or hexadecimal digits respectively |
| `ascii_is_space` | Space and codes 9 through 13, including vertical tab and form feed |

* `ascii_hex_value(c)` maps a hex digit to 0 through 15 and returns 16 for any other input.
* `ascii_to_lower(c)` and `ascii_to_upper(c)` change only ASCII letters.
* `ascii_byte_equal_ignore_case(a, b)` compares two `u64` byte codes.
  `ascii_equal_ignore_case(a, b)` compares two whole `bytes` strings of equal
  length. Both fold ASCII letters only. High bytes must match exactly.

Bootstrap strings cannot contain NUL. Its `byte_or` primitive scans from the
start for each index, so parsing long runs of leading zeros or comparing
long strings with case differences can take quadratic time.

## Verification

From the repository root, run `bootstrap/tests/lib/verify.sh`. The script
checks the seed hashes, rebuilds the compiler for the host, checks the
[tests](../tests/lib/test.oil) with the library, builds both Linux targets
and runs the host executable. To also run the other target, set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the absolute path of the
corresponding user-mode emulator.
