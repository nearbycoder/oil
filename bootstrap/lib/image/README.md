# PNG and QOI assets in freestanding Oil

Load a PNG or QOI file into a [raster surface](../raster/README.md), draw into a view
or transform a sprite, then write either format. Production code consists
entirely of Oil, including [DEFLATE](../inflate/README.md), [checksums](../codec/README.md)
and pixel conversion. There is no image library or external command at runtime.

## Try the asset pipeline

Run in Bash from the repository root on Linux. The first program draws a
32 × 24 transparent game sprite. The second decodes the PNG from stdin,
renders all eight rotations and reflections at four times the original
size on a checkerboard, and emits a 608 × 304 RGB preview.

```bash
cd bootstrap/lib/image
case "$(uname -m)" in
    x86_64) seed=../../seeds/oil-linux-x64 ;;
    aarch64) seed=../../seeds/oil-linux-arm64 ;;
esac
sources=(../raster/{surface,shapes,paint,sprites}.oil
         ../codec/{common,wire,checksum,zlib}.oil ../inflate/inflate.oil
         header.oil chunks.oil passes.oil stream.oil filters.oil decode.oil encode.oil)
d=$(mktemp -d)
"$seed" build "${sources[@]}" examples/courier.oil -o "$d/courier"
"$seed" build "${sources[@]}" examples/sheet.oil -o "$d/sheet"
"$d/courier" >"$d/courier.png"
"$d/sheet" <"$d/courier.png" >"$d/sheet.png"
echo "$d/sheet.png"
```

[The preview program](examples/sheet.oil) accepts other PNGs up to 4 MiB
and 128 pixels on each side. These are example-specific limits.
[The sprite generator](examples/courier.oil) demonstrates writing from a
surface without first reading an image. Replace the example file with
your program and keep the sources in the order above. Only the examples
use the shape, paint and sprite drawing modules. The codec itself only
requires `surface.oil` from the raster library.

### Convert between PNG and QOI

Continue in the same Bash session. [The converter](examples/convert.oil)
reads one file from stdin, detects the signature and writes the other
format to stdout. Its exit code reports the first failure.

```bash
"$seed" build "${sources[@]}" qoi.oil asset.oil qoi_encode.oil indexed.oil \
    examples/convert.oil -o "$d/convert"
"$d/convert" <"$d/courier.png" >"$d/courier.qoi"
"$d/convert" <"$d/courier.qoi" >"$d/small.png"
wc -c "$d/courier.png" "$d/courier.qoi" "$d/small.png"
```

The courier uses 3,164 bytes in RGBA PNG, 310 in QOI and 523 in indexed
PNG. [The conversion tests](tests/convert.py) compare decoded pixels and
exercise every QOI DIFF and LUMA payload. The converter writes four-channel
QOI with colorspace hint 0. For PNG output it checks whether the pixels
require color and alpha, then uses a palette if it gives a smaller file.
It preserves the decoded eight-bit pixels. Conversion drops metadata,
does no color management and rounds 16-bit PNG as described below.

The input limit is 33,552,128 bytes. Input and decoding scratch must fit
together in packed memory. The example reuses the same workspace for the
output file and its own encoding scratch after decoding succeeds.

## Load either format

To use the shared loader, append `qoi.oil asset.oil` to the PNG decoding
sources. Each function returns `result` and requires `needs { native }`.

| Call | Success |
| --- | --- |
| `image_format(src, n)` | 1 for the PNG signature, 2 for QOI. Checks only signature bytes. |
| `image_probe(src, n)` | Tightly packed layout after validating the selected format's header |
| `image_decode_size(src, n, work)` | Scratch size after structural validation. The query uses 2,304 aligned bytes for PNG and ignores `work` for QOI. |
| `image_decode(src, n, dst, work, cap)` | Number of pixels loaded into a matching surface or view |
| `image_decode_region(src, n, left, top, dst, work, cap)` | Number of pixels in the selected [rectangle](#load-one-rectangle) |

The selected codec's storage rules and errors apply. An unrecognized
signature returns 5. A truncated signature returns 6. A successful
format or size query cannot guarantee successful pixel decoding.

## Decode PNG

All arguments are `u64`. Offsets and capacities are **packed bytes** in
the 33,554,432-byte workspace. The application owns the input slice
`[src, src + n)` and the scratch slice beginning at `work`. Use an
eight-byte-aligned scratch offset. The full declared ranges must fit and
be disjoint. The pixel buffer is separate.

Each call below returns `result` and requires `needs { native }`.
Only the listed entry points validate untrusted inputs. Other functions
in these files are internal helpers relying on the validated frame.

| Call | Success |
| --- | --- |
| `png_probe(src, n)` | A tightly packed surface layout with base pixel 0. Checks the signature, IHDR and its CRC. Requires no scratch. |
| `png_validate(src, n, work)` | The same layout after checking chunk framing, order, lengths, names, CRCs, palette and transparency rules. Uses 2,304 scratch bytes and leaves the compressed image unexpanded. |
| `png_decode_size(src, n, work)` | The exact scratch size for decoding. Includes structural validation with the same 2,304-byte minimum. |
| `png_decode(src, n, dst, work, cap)` | The pixel count after full validation and conversion into `dst`. The input remains unchanged. On error every destination pixel remains unchanged. |

Use the layout from `png_probe` directly as `dst` when base pixel 0 is
available. Otherwise pass a valid `raster_surface` or `raster_view` of the
same dimensions. The destination may have row padding. Use
`raster_width(layout)` and `raster_height(layout)` to inspect the returned
dimensions. A successful probe never reserves pixel storage.

Dimensions are 1–8192 per axis with at most 16,777,216 pixels.
The exact scratch requirement can exceed the workspace even for a legal
surface. It is 33,024 bytes plus the filtered scanlines, plus the total
compressed payload when the file has multiple IDAT chunks. A single
IDAT is read directly. The inflater is bounded by the exact row sizes,
including all nonempty Adam7 passes. Scratch contents are temporary on
both success and failure.

### Pixel format

The decoder supports all 15 type and depth combinations in
[the PNG specification](https://www.w3.org/TR/png-3/#11IHDR).
It handles noninterlaced and Adam7 images, row filters 0–4, and zlib
streams with stored, fixed or dynamic Huffman blocks.

| PNG color type | Bits per sample or index |
| --- | --- |
| 0, grayscale | 1, 2, 4, 8, 16 |
| 2, RGB | 8, 16 |
| 3, indexed | 1, 2, 4, 8 |
| 4, grayscale with alpha | 8, 16 |
| 6, RGBA | 8, 16 |

Output is straight-alpha AARRGGBB. A 16-bit sample is rounded to the
nearest 8-bit value. Color-key transparency compares the original
sample values first, masking unused upper bits as specified for
[tRNS](https://www.w3.org/TR/png-3/#11tRNS). Missing alpha entries in a
palette are opaque. Fully transparent pixels keep their stored RGB.

This is a **single-image** decoder. It rejects APNG controls, unknown
critical chunks, invalid reserved name bits and data following IEND.
Other ancillary chunks are CRC-checked and skipped. Their internal
payloads, ordering and metadata are outside the validation contract.
Color profiles, gamma correction and orientation metadata are ignored.

## Encode PNG

`png_encode_size(s, mode)` and `png_encode_work(s, mode)` are pure and
return the exact file and scratch lengths respectively. These queries
check the surface layout and mode. The caller must still ensure the two
regions fit together in the workspace.

`png_encode(s, mode, filter, dst, cap, work, space) -> result needs { native }`
writes into the packed slice beginning at `dst`. Supply the full
destination capacity in `cap` and scratch capacity in `space`. Scratch
must be eight-byte aligned and disjoint from the destination. The
function returns `ok(file_length)`. It checks discarded color and alpha
channels across the whole image before writing any output.

* Select mode 6 to preserve every 8-bit ARGB value. Mode 2 requires
  opaque pixels. Mode 4 requires equal RGB components. Mode 0 requires
  both equal RGB components and full opacity.
* Filter 0 emits unfiltered rows. Values 1–4 select Sub, Up, Average
  and Paeth respectively for the entire image.
* Output uses 8-bit noninterlaced samples and a single IDAT with
  stored DEFLATE blocks. The encoded length is deterministic. The writer
  performs no entropy compression, so changing the filter does not
  reduce the file size. Filters also require no extra scratch rows.

### Lossless indexed PNG

Add [indexed.oil](indexed.oil) after `encode.oil`. The writer builds a
[PLTE palette](https://www.w3.org/TR/png-3/#11PLTE) in first-appearance
order. Up to 256 distinct ARGB values fit. Equal RGB with different alpha
stays distinct, and RGB under transparent pixels survives. A
[tRNS chunk](https://www.w3.org/TR/png-3/#11tRNS) extends through the
last nonopaque entry. All-opaque images omit it. The writer uses the
smallest possible index depth (1, 2, 4 or 8) and zeros row padding.

| Call | Result |
| --- | --- |
| `png_indexed_size(s, work)` | Exact file length for the current pixels |
| `png_indexed_work(s, work)` | Exact scratch length for the current pixels |
| `png_indexed_encode(s, filter, dst, cap, work, space)` | File length in the output span |

Each call requires `needs { native }` and returns error 15 on a 257th
color. No quantization is performed. Each sizing call uses 6,176 bytes
of aligned scratch. Encoding needs that amount plus the filtered rows,
each one byte followed by ceil(width × depth / 8) bytes. Choose filter
0–4 as above. As for `png_encode`, the full output and scratch spans
must fit together without overlap, and failure preserves the output.
Use `png_encode_size` to compare costs for small images where the palette
may outweigh the savings. [Indexed tests](tests/indexed.py) check the
framing, CRCs, alpha table, packed samples and filters with Python zlib.

## Errors

| Code | Cause |
| --- | --- |
| 1 | Invalid packed span or scratch alignment |
| 2 | Insufficient output or scratch capacity |
| 3 | Overlap between declared packed regions |
| 4 | Unsupported dimensions or invalid or mismatched surface |
| 5 | PNG signature mismatch |
| 6 | Truncated header or chunk |
| 7 | Malformed chunk type, framing, sequence or trailing bytes |
| 8 | CRC mismatch |
| 9 | Unsupported color type, depth or image method |
| 10 | Missing, malformed or misplaced palette |
| 11 | Invalid or misplaced transparency chunk |
| 12 | Expanded image length differs from its declared geometry |
| 13 | Unknown row filter |
| 14 | Pixel index outside the palette |
| 15 | Requested encoding would lose color or alpha |
| 16 | Animation or unknown critical chunk |
| 100 + code | [Inflater error](../inflate/README.md), including checksum and stream failures |

## Quite OK Image (QOI)

For [QOI 1.0](https://qoiformat.org/qoi-specification.pdf) alone, build
`../raster/surface.oil ../codec/common.oil ../codec/wire.oil qoi.oil`
and your application. Offsets and lengths are packed bytes as for PNG.

* `qoi_probe(src, n)` reads only the 14-byte header, checks the magic,
  dimensions, channel count (3 or 4) and colorspace (0 or 1), and returns
  the same tightly packed layout as `png_probe`. Limits are 8192 per axis
  and 16,777,216 pixels. The two hints are at offsets 12 and 13.
* `qoi_validate(src, n)` also verifies the exact end marker, opcode lengths
  and pixel count, rejecting adjacent INDEX opcodes for the same slot.
  It returns the layout without allocating scratch or touching pixels.
  QOI has no checksum. A valid structure cannot detect every corruption.

Both return `result` and require `needs { native }`. Error codes match the
PNG categories above. QOI uses 5 for bad magic, 6 for truncation, 7 for
invalid framing or repeated INDEX, 9 for invalid hints and 12 for a
pixel count mismatch or extra opcodes. [Wire tests](tests/qoi.py) include
a file independently generated by both FFmpeg and ImageMagick.

`qoi_decode(src, n, dst, work, cap)` returns the pixel count. Use the layout
returned by the probe or a valid surface or view of matching dimensions.
Supply at least 536 bytes of eight-byte-aligned packed scratch, disjoint
from the full input span. The scratch size is independent of dimensions.
All opcodes, including runs across row boundaries, produce straight-alpha
AARRGGBB. The channel hint never discards alpha. No colorspace conversion
is performed. Any failure leaves all destination pixels unchanged.

Add `qoi_encode.oil` after `qoi.oil` to write QOI. Choose 3 channels for
opaque images (error 15 on alpha loss) or 4 for arbitrary surfaces.
Colorspace 0 tags sRGB with linear alpha and 1 tags linear channels.
The encoder does not change the color values.

| Call | Result |
| --- | --- |
| `qoi_encode_bound(s, channels)` | Pure bound of 22 + (channels + 1) × pixel count |
| `qoi_encode_size(s, channels, work, available)` | Exact size based on the current pixels |
| `qoi_encode(s, channels, space, dst, cap, work, available)` | File length in the destination span |

Sizing and encoding both need the same aligned 536-byte scratch area as
decoding. The full declared destination and scratch spans must be disjoint.
An exact size or bound can exceed packed capacity. Errors leave the
destination unchanged. Four-channel encoding with room for the upper
bound skips the sizing pass. Smaller buffers work whenever the actual
file fits. Set `QOI_MAGICK` to an ImageMagick executable with QOI support
to check both directions in [verify.sh](verify.sh).

## Load one rectangle

`png_decode_region(src, n, left, top, dst, work, cap)` and
`qoi_decode_region(src, n, left, top, dst, work, cap)` select a rectangle
starting at the given zero-based source coordinates, with the width and
height of `dst`. The whole rectangle must fit (error 4). For example, use
a 16 × 16 destination and offsets 32 and 16 to load the third tile from
the second row of a tightly arranged sprite sheet. Each call returns the
number of destination pixels and preserves row padding.

Only the selected pixels need raster storage. Scratch requirements and
source geometry limits are unchanged. Both readers validate the complete
file before touching the destination, including indices outside the crop.
PNG still inflates every row and QOI still visits the full pixel stream.
[Region tests](tests/region.py) cover all PNG color types and depths,
Adam7 passes, packed samples at odd offsets and QOI runs across rows.

## Verify

Run [verify.sh](verify.sh) from this directory. The test harness uses
Python 3 and ordinary shell utilities. Set `QEMU_AARCH64` on Linux x64,
or `QEMU_X86_64` on Linux ARM64, to the absolute path of the guest
emulator. Both seeds then build each executable for both architectures,
compare binaries and run the same tests. Set `PNG_MAGICK` to the path of
an ImageMagick 7 executable for an optional two-way interoperability test.

[The independent oracle](tests/check.py) constructs scanlines and filters,
compares decoded pixels, checks encoded files with Python zlib and exercises
malformed inputs. [Boundary tests](tests/bounds.oil) cover overlapping ranges,
exact capacities and both workspace endpoints. [The sprite check](tests/sheet.py)
independently verifies all eight orientations and alpha blending.
[The round-trip workload](tests/roundtrip.oil) runs six encodes and decodes
of a 512 × 256 padded surface, checks every final pixel, and prints the
expected file size and CRC, 524652 and 1518087960.
