# Freestanding Oil libraries

Use the [Linux seed](../README.md) for your host CPU. Pass the sources
listed in each guide and your caller as separate files in the same order
to `check` and `build`. A leading [`use name;`](../tests/imports/) loads a
sibling `name.oil`. Ordinary declarations share a namespace. A `private fn`
is local to its file. For other targets, check the
[platform matrix](../../docs/platform-bootstrap.md) before using OS effects.

| Task | Libraries |
|---|---|
| Decode and classify text | [ASCII](#ascii), [UTF-8](utf8/), [Unicode properties](utf8/unicode/) |
| Read and write data | [Byte codecs](codec/), [CSV](csv/), [DEFLATE](inflate/), [JSON](json/), [Buffered streams](streams/) |
| Process binary packets | [Length-prefixed frames](frames/), [Signed fields](wire/), [Immutable binary snapshots](snapshot/) |
| Search and transform values | [Option helpers, slice searches and folds](iter/) |
| Build commands and manage failures | [CLI options](cli/), [Deferred effects and retries](effect/) |
| Track state | [Owned storage and loans](owned/), [Arenas](arena/), [Scoped byte regions](regions/), [Collections and vectors](collections/), [Bit sets](bitset/), [Binary key map](keymap/) |
| Serve requests and cache data on main after 0.3.0 | [HTTP client](web/client/), [HTTP router and loopback pool](web/#serve-eight-loopback-clients), [RESP2 cache](web/#connect-a-redis-client), [PostgreSQL and MySQL transactions](web/#reuse-a-session) |
| Serve concurrent requests on Linux | [Nonblocking SQL pool](web/async/), [WebSockets and server-sent events](web/live/), [Generated typed API](../tools/oapi/) |
| Accept local edits | [Bearer keys](web/#local-account-keys), [File uploads](web/uploads/), [Relay team board](../examples/relay/) |
| Persist small applications | [Single-writer key/value store](store/), [Notebook service with revision checks](../examples/notebook/), [Typed SQL migrations](../tools/oschema/) |
| Coordinate workers | [Stream reactor](reactor/), [Cooperative tasks](tasks/), [Binary channels](channel/), [One local request and reply](session/), [UTF-8 workers](../examples/workers/), [Concurrent key/value service](../examples/kv/) |
| Track time and schedule work | [Dates and times](time/), [Monotonic deadlines](deadline/), [Task scheduling](schedule/), [Persistent jobs](jobs/) |
| Work with integers | [Unsigned parsing](#parsing), [Checked arithmetic](checked/), [Native signed integers](../tests/signed-native/), [Signed arithmetic on bit patterns](int/), [Signed statistics](statistics/) |
| Work with fractions | [Exact decimals and rounding](decimal/), [Fixed point](fixed/), [Conversions to and from `i64`](decimal-signed/), [Software binary32](float32/) |
| Handle requests and filenames | [HTTP](http/), [WebSocket frames](websocket/) and [message reassembly](websocket/session.md), [Paths](path/), [Application files](files/) |
| Draw and exchange pixels | [Checked two-dimensional views](grid/), [Raster operations](raster/), [Images](image/) |
| Simulate movement and input | [Game simulation and navigation](game/) |

## Read signed fields in binary frames

The [framed sensor](../examples/framed-sensor/) builds with
[`wire/wire.oil`](wire/wire.oil), [`frames/frames.oil`](frames/frames.oil)
and [`main.oil`](../examples/framed-sensor/main.oil), in that order.
`main.oil` loads its sibling `sensor.oil`. Both libraries work independently
on [checked slices](../README.md#checked-slices). Reads and writes need
`native`. The caller handles I/O.

1. Pass only initialized bytes to `frame_read(data, at, limit)`. The four-byte
   big-endian length counts payload bytes. On `err(problem)`, match
   `problem` and retain partial input for `FrameError.Incomplete(n)`.
   On `ok(span)`, bind `payload` to `subslice(data, span.payload, span.size)`.
   The next frame starts at `span.next`.
2. Read [`i8`, `i16` or `i32` fields](../tests/signed-narrow/) at byte offsets
   relative to the payload.
   For example, `wire_read_i16_le(payload, 5)` returns `result<WireI16, u64>`.
   On `ok(field)`, `field.value` is an `i16`. Construct the same record with
   a [field label](../tests/labeled/), as in `WireI16(value: -2)`.
3. Write signed fields with the required byte order. The sensor uses
   `wire_write_i32_be` for its reply. Use `frame_write` for disjoint slices
   and `frame_write_within` for overlapping data. Independent slices can
   alias even with [strict borrow checks](../tests/exclusive/).

For fields addressed by absolute packed byte offsets, include
[`codec/common.oil`](codec/common.oil) and [`codec/wire.oil`](codec/wire.oil).
These [codecs](codec/#fixed-width-wire-fields) handle one to eight bytes
as integer bit patterns. Packed bytes and cells share storage. Cell `i`
covers bytes `8 * i` through `8 * i + 7`. Reserve scratch space accordingly.

## Byte and number helpers

The following functions need no capabilities or workspace cells.
[ascii.oil](ascii.oil) and [hex.oil](hex.oil) each work alone.
Include `ascii.oil` before [parse.oil](parse.oil) or [parse_u64.oil](parse_u64.oil).

## Convert decimal to hexadecimal

Run this example from the repository root on Linux x64 or ARM64. Only
the caller needs permission to read arguments and write output.

```sh
(
set -eu
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    Linux-aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
    *) exit 1 ;;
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
set -- bootstrap/lib/ascii.oil bootstrap/lib/parse.oil bootstrap/lib/hex.oil \
    "$d/convert.oil"
"$oil" check --json --all --must-use --strict-borrows "$@"
"$oil" build --must-use --strict-borrows "$@" -o "$d/convert"
"$d/convert" 3735928559
)
```

Expect a successful JSON report and then `deadbeef`. Use a fresh output
path on each build.

## Parsing

`parse_decimal(input: bytes) -> result` accepts one or more ASCII decimal
digits. `parse_hex(input: bytes) -> result` also accepts `a` through `f` and
`A` through `F`. Leading zeros are allowed in either base. All four parsers
consume the whole input and report the first error from left to right.

| Include after `ascii.oil` | Decimal | Hex | Maximum value |
| --- | --- | --- | --- |
| `parse.oil` | `parse_decimal` | `parse_hex` | 9223372036854775807 (`7fffffffffffffff`) |
| `parse_u64.oil` | `parse_decimal_u64` | `parse_hex_u64` | 18446744073709551615 (`ffffffffffffffff`) |

| Result | Meaning |
| --- | --- |
| `ok(n)` | Unsigned value from 0 through the selected maximum |
| `err(1)` | Empty input |
| `err(2)` | Invalid digit, including signs, whitespace, separators and the `x` in `0x` |
| `err(3)` | Value exceeds the selected maximum |

Use [`--wide-results`](../targets/wasm/README.md#result-abi) when exporting
full-width results to a Wasm host. A payload above the 63-bit limit traps
at the default packed export boundary. The flag leaves the 63-bit limit
in `parse.oil` unchanged.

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

Native Oil strings cannot contain NUL. The native `byte_or` primitive scans
from the start for each index, so parsing long runs of leading zeros or
comparing long strings with case differences can take quadratic time.

## Verification

For the ASCII, parsing and hex helpers, run `bootstrap/tests/lib/verify.sh`
from the repository root. It checks the seed hashes, rebuilds the
compiler for the host, checks the [tests](../tests/lib/test.oil) with
the library, builds both Linux targets and runs the host executable.
To also run the other target, set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the absolute path of the
corresponding user-mode emulator. Each library directory has its own
verification instructions.
