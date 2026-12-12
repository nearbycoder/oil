# Binary codecs in freestanding Oil

Compile [common.oil](common.oil) first. Codecs use **byte offsets** in
the seed's 32 MiB packed workspace. All declared source and destination
ranges must fit. Adjacent ranges and zero-length ranges are valid.
Nonempty ranges must be disjoint, including any unused output capacity.
No global scratch space is reserved.

Byte transforms return `ok(number_of_output_bytes)`. Integer readers
that write an eight-byte word return the count of input bytes consumed.
On a checked error the destination remains unchanged.

| Code | Meaning |
| --- | --- |
| 1 | Invalid span |
| 2 | Output capacity too small |
| 3 | Overlapping buffers |
| 4 | Malformed input |
| 5 | Noncanonical representation |
| 6 | Numeric overflow |
| 7 | Incomplete input |

Run `./verify.sh` from this directory. On Linux x64, set
`QEMU_AARCH64` to the emulator path to run the ARM64 tests too.
Both seeds must generate identical images for each requested target.
The tests use Python 3.10 or newer. Production code uses only the Oil seed.

Run `./verify.sh --stress` for a 33 MiB Base64 stream plus two trailing
bytes, exact and over-capacity zlib inputs, and an optional FFmpeg
round trip through three PNG sizes up to 1920 × 1080.

## Hex

[hex.oil](hex.oil) exposes `codec_hex_encode(src, n, dst, cap, upper)` and
`codec_hex_decode(src, n, dst, cap)`. The boolean selects uppercase letters.
The decoder accepts mixed case and requires complete pairs without
whitespace, prefixes or separators. All byte transforms in this library
use `u64` positions and lengths, return a `result` and need `native`.

## UUID text and GUID bytes

Compile [hex.oil](hex.oil) before [uuid.oil](uuid.oil). Use
`codec_uuid_encode(src, n, dst, cap, guid, compact)` on exactly 16 bytes
and `codec_uuid_decode(src, n, dst, cap, guid, compact)` on one complete
ASCII field. With both flags false, the binary form uses network order
and the text form uses 36 characters grouped as `8-4-4-4-12`.
Set `compact` for exactly 32 hex digits with no separators. Output is
lowercase and input accepts either case. Short fields return code 7.
Extra bytes, misplaced hyphens and non-hex digits return code 4.

Set `guid` for Microsoft GUID memory order. The first three fields
use little-endian order and the last eight bytes keep their order.
For example, `00112233-4455-6677-8899-aabbccddeeff` starts with binary
bytes `33 22 11 00 55 44 77 66` in this mode. All 128 bits are preserved
regardless of UUID variant or version. These routines only convert
representations and accept nil and all-ones UUIDs.

## Base64

[base64.oil](base64.oil) provides `codec_base64_encode(src, n, dst, cap, url, pad)`.
Set `url` to `true` for `-_` or `false` for `+/`. Set `pad` to `true`
to include trailing `=` bytes. Output contains no line breaks. The pure
`codec_base64_encoded_size(n, pad)` returns the exact required length for
any input that fits the workspace. The length may exceed available space.

`codec_base64_decoded_size(src, n, url, pad)` checks the entire input before
returning its decoded size. `codec_base64_decode(src, n, dst, cap, url, pad)`
also validates before writing. Both reject whitespace, mixed alphabets,
misplaced padding and nonzero unused bits. Padded mode requires `=` for
short final groups. Raw mode rejects all padding.

For larger inputs compile [base64-table.oil](base64-table.oil) after
the regular Base64 file. `codec_base64_encode_fast(src, n, dst, cap, url,
pad, work)` adds a 64-byte writable alphabet at byte offset `work`. This
scratch range must be separate from both buffers. Inputs under 192 bytes
use the direct encoder after range checks. The stream filter selects this
entry point automatically.

`codec_base64_decode_fast(src, n, dst, cap, url, pad, work)` uses 256
scratch bytes and selects the direct decoder below 512 input bytes.
A malformed input may change scratch, while the output stays untouched.
Both decoders use the same validation for padding and unused tail bits.

## Base85

[base85.oil](base85.oil) implements the unpadded variant used by Python's
`base64.b85encode`. Each big-endian four-byte group encodes to five digits
of the RFC 1924 alphabet. A short final group of 1–3 bytes uses 2–4 digits.
The format excludes framing, whitespace and Ascii85 abbreviations.

Use `codec_base85_encode(src, n, dst, cap)` and
`codec_base85_decode(src, n, dst, cap)`. The pure
`codec_base85_encoded_size(n)` returns the exact output length.
`codec_base85_decoded_size(src, n)` validates the same conditions as the
decoder. A lone trailing digit is incomplete (7), a group exceeding 32
bits overflows (6), and a short tail that would change when re-encoded
is noncanonical (5).

The [binary filter](examples/base85.oil) reads up to 8 MiB per invocation
and adds no newline. Run from this directory with a new output path.

```sh
../../seeds/oil-linux-x64 build common.oil base85.oil examples/bounded.oil \
  examples/base85.oil -o ./base85
printf 'hello' | ./base85 encode | ./base85 decode
```

## Base32

[base32.oil](base32.oil) provides `codec_base32_encode(src, n, dst, cap, hex, pad)`.
Set `hex` to `true` for Base32hex (`0–9 A–V`) or `false` for standard
Base32 (`A–Z 2–7`). The `pad` flag controls trailing equals signs.
Use the pure `codec_base32_encoded_size(n, pad)` to plan the output size.

`codec_base32_decoded_size(src, n, hex, pad)` validates the selected
uppercase alphabet and checks tail widths and unused bits.
`codec_base32_decode(src, n, dst, cap, hex, pad)` follows the same strict
padding policy as the Base64 decoder. Neither alphabet substitutes lookalike
digits for letters.

## Crockford Base32 identifiers

[crockford.oil](crockford.oil) handles unsigned 64-bit numbers. The pure
`codec_crockford_width(value, check)` gives the exact size in bytes.
`codec_crockford_write(value, dst, cap, check)` emits the shortest
uppercase representation, including a single digit for zero. Set
`check = true` to append a check symbol for the value modulo 37. For
example, 32 becomes `10*`. Encodings occupy at most 13 digits plus the
optional symbol.

`codec_crockford_read(src, n, dst, check)` reads the entire field, writes
eight little-endian bytes for `packed_word(dst)` and returns `ok(n)`.
It ignores hyphens, accepts leading zeros and both cases, and maps O to
zero and I or L to one. The symbols `*~$=U` are valid only in the check
position. Missing symbols fail with code 7, invalid digits or a wrong
check symbol with code 4, and values above 64 bits with code 6.

## URI components and form fields

Compile [hex.oil](hex.oil) before [percent.oil](percent.oil).
`codec_percent_encode(src, n, dst, cap, form)` escapes all bytes except
ASCII alphanumerics and `-._~`. In form mode `*` replaces `~` in the
safe set, spaces become `+`, and a literal `+` becomes `%2B`.
`codec_percent_decode(src, n, dst, cap, form)` decodes each escape once.
It rejects malformed escapes and treats `+` as space only in form mode.
Other bytes pass through unchanged. Split query fields before decoding
and handle character encoding separately. Plan with
`codec_percent_encoded_size(src, n, form)` and
`codec_percent_decoded_size(src, n)`.

## MIME quoted-printable

Combine [hex.oil](hex.oil) and [quoted-printable.oil](quoted-printable.oil)
after the common declarations. `codec_qp_encode(src, n, dst, cap)` treats
input as binary. It quotes controls, spaces, tabs, `=`, all high bytes
and even CR and LF using uppercase hex. Physical lines carry up to 75
payload characters and an optional `=` before a soft CRLF break. The
encoder adds no final line break. Use `codec_qp_encoded_size(src, n)`
to plan exact storage, including any breaks.

`codec_qp_decode(src, n, dst, cap)` removes soft breaks, preserves hard
CRLF pairs and accepts either hex case. It also accepts internal spaces
and tabs. It rejects literal trailing whitespace, bare line endings,
raw non-ASCII bytes, malformed escapes and lines over 76 characters.
`codec_qp_decoded_size(src, n)` validates before returning a length.
These operations handle MIME bodies. Header encoded words and charset
conversion require separate handling.

## Unsigned varints

[varint.oil](varint.oil) uses canonical unsigned LEB128. The pure
`codec_varint_width(value)` is 1–10. `codec_varint_write(value, dst, cap)`
writes one value. `codec_varint_size(src, n)` validates the first encoded
value and returns its width. `codec_varint_read(src, n, dst)` writes
exactly eight bytes to the destination and returns the number of source
bytes consumed. Retrieve the full unsigned integer with `packed_word(dst)`.
Trailing source bytes belong to subsequent fields. A redundant final zero,
overflow in the tenth byte and an incomplete prefix produce distinct errors.

To store signed values, call `codec_zigzag(value)` before writing and
`codec_unzigzag(packed_word(dst))` after a successful read. Both are
pure. The signed input and output are 64-bit two's-complement bit patterns
in a `u64`, including the minimum signed integer.

## Signed LEB128

Use the same [varint.oil](varint.oil) for canonical signed LEB128 fields
such as DWARF signed operands. `codec_sleb_width(value)`,
`codec_sleb_write(value, dst, cap)`, `codec_sleb_size(src, n)` and
`codec_sleb_read(src, n, dst)` follow the unsigned API and use 64-bit
two's-complement patterns directly. For example, −1 encodes as `7f` and
64 as `c0 00`. Read sign-extends into eight little-endian bytes. Redundant
sign bytes fail with code 5, even in formats that permit padded encodings.
The tenth byte must be `00` or `7f`, or the value overflows (code 6).

## Checksums

[checksum.oil](checksum.oil) provides `codec_adler32(src, n, previous)`.
Start with `previous = 1`. Each successful call returns `ok(checksum)`,
which can seed the next block. Both 16-bit sums must be below 65,521.

`codec_crc32(src, n, previous)` implements the IEEE CRC used by PNG and
gzip. `codec_crc32c(src, n, previous)` uses the Castagnoli polynomial.
Both start with `previous = 0` and accept any prior unsigned 32-bit
checksum. The table-free implementations reserve no workspace.

For larger blocks, `codec_crc32_fast(src, n, previous, work)` and
`codec_crc32c_fast(src, n, previous, work)` accept an additional
**byte offset** to 2,048 writable scratch bytes. This offset must be
a multiple of eight. An invalid or misaligned span returns `err(1)`.
The scratch range must be disjoint from input. Each call generates its
own table for blocks of at least 256 bytes.

Run `python3 -B tests/timing.py` for a local comparison on the current
machine. It compares CRC-32 and Base64 encoding and decoding to independent
reference results, discards a warm-up and times 21 shuffled rounds
including startup, regular file input, table generation and output.

## Stream binary input

The [Base64 filter](examples/base64.oil) uses fixed-size buffers and one
lookahead byte, regardless of input length. From this directory on x64,
choose a new output path and run

```sh
../../seeds/oil-linux-x64 build common.oil base64.oil base64-table.oil examples/base64.oil -o ./base64
printf 'hello' | ./base64 encode
printf 'aGVsbG8=' | ./base64 decode
```

Use `encode-url` and `decode-url` for the unpadded URL alphabet.
The filter adds no newline. On malformed data it exits 2 and reports
a numeric codec error to stderr. Output already written by earlier
pages cannot be recalled. A padded group that is followed by another
page fails validation even when it lands exactly at a page boundary.

## Fixed-width wire fields

[wire.oil](wire.oil) reads and writes unsigned fields of 1–4 bytes,
including 24-bit values at unaligned offsets. Use
`codec_u32_read(src, width, big)` to return the value and
`codec_u32_write(value, dst, width, big)` to write exactly `width` bytes.
Set `big` for big-endian order. Widths outside 1–4 fail with code 1.
Values too wide for the requested field fail with code 6 without writing.

For any width from 1 to 8 bytes, use
`codec_int_write(value, dst, width, big, signed)` and
`codec_int_read(src, width, big, signed, dst)`. Both return the number
of wire bytes on success. Use `signed = true` for two's-complement
values represented as 64-bit patterns. The read operation sign-extends
or zero-extends into **eight** separate destination bytes. Recover all
64 bits with `packed_word(dst)`. Writes check the selected signed or
unsigned range before changing the destination. For example, a signed
one-byte field accepts 127 and the bit pattern for −128, but rejects 128.

## Stored zlib streams

Combine [wire.oil](wire.oil), [checksum.oil](checksum.oil) and
[zlib.oil](zlib.oil) after the common declarations. Use
`codec_zlib_stored_size(n)` to plan space, then
`codec_zlib_store(src, n, dst, cap)` to create a complete zlib stream.
It uses uncompressed DEFLATE blocks of at most 65,535 bytes and appends
an Adler-32 trailer. The [stdin example](examples/zlib.oil) accepts up to
8 MiB.

```sh
../../seeds/oil-linux-x64 build common.oil wire.oil checksum.oil zlib.oil \
  examples/bounded.oil examples/zlib.oil -o ./zlib-store
printf 'hello' | ./zlib-store > hello.zlib
```

## RGB24 to PNG

The [PNG example](examples/png.oil) reads a tightly packed RGB24 raster
in top-to-bottom row order, verifies the pixel count and writes an 8-bit
truecolor PNG. Each dimension must be 1–65,535 and the raw raster must
fit 8 MiB. The output uses filter 0, stored DEFLATE blocks, one IDAT chunk
and no interlacing.

```sh
../../seeds/oil-linux-x64 build ../ascii.oil ../parse.oil common.oil wire.oil \
  checksum.oil zlib.oil examples/bounded.oil examples/png.oil -o ./rgb-png
./rgb-png 496 368 < frame.rgb > frame.png
```

Tests check signature, dimensions, chunk lengths, checksums and deflated
scanlines including a 496 × 368 frame and both sides of a block boundary.
