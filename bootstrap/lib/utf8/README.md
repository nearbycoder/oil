# UTF-8 for freestanding Oil

Compile [codec.oil](codec.oil), [validate.oil](validate.oil) and
[index.oil](index.oil) in that order before the caller. Each file uses
only the [self-hosted compiler](../../README.md) and the preceding files.
The library has no global scratch cells or allocation. Cell operations
need `native`. Operations on Oil `bytes` and individual scalar values are pure.

## Try it

Run from this directory on Linux x64 or ARM64.

```sh
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
"$oil" build codec.oil validate.oil examples/count.oil -o "$d/count"
printf 'Aé雪🙂' | "$d/count"
"$oil" build codec.oil validate.oil examples/cursor.oil -o "$d/cursor"
"$d/cursor" 'Aé雪🙂'
```

The [counter](examples/count.oil) prints `4`. The [label example](examples/cursor.oil)
reports the scalar index, byte offset and decimal scalar value, followed
by the end position.

```text
0 0 65
1 1 233
2 3 38634
3 6 128578
4 10 end
```

The label example accepts up to 4,096 bytes. The counter reads a stream of
any length up to the `u64` byte limit in 4,103 cells, including up to three
bytes of unfinished input. It prints a diagnostic with the first invalid
sequence's absolute byte offset to stderr and exits 2 on malformed input.

## Input and errors

* A cell span is a pair of `u64` values, `base` and `size`. Each cell holds
  one byte in 0–255, including NUL. A larger cell value is malformed data.
  A span must fit in the 4,194,304-cell workspace. An empty span at the
  end is valid. All positions are zero-based and relative to the span.
* A `bytes` argument is an Oil string and cannot contain NUL. Use cell
  spans for binary input and long text. A single `byte_or` on the bootstrap
  string representation walks from the beginning each time. A full string
  scan may take quadratic time. A full cell scan takes linear time.
* A scalar is a code point from U+0000 to U+10FFFF excluding surrogates.
  Combining marks, variation selectors and joiners count individually.
  Grapheme segmentation, normalization, bidirectional layout and shaping
  are outside this library.
* The decoder rejects overlong forms, lone continuations, truncation,
  surrogates and out-of-range code points. It preserves noncharacters
  and counts a byte order mark as U+FEFF.

## Validation

These three functions return `result`. On malformed data, `err(offset)`
identifies the first byte of the first malformed sequence. For cell spans,
`err(4194305)` denotes invalid workspace bounds.

| Call | Successful payload |
| --- | --- |
| `utf8_validate(base, size)` | Number of scalars, including NULs |
| `utf8_validate_bytes(text)` | Number of scalars in the whole string |
| `utf8_complete_prefix(base, size)` | Number of complete bytes in a non-final stream chunk |

For chunked input, retain the last `size - consumed` bytes and put them at
the front of the next chunk. A non-empty tail is at most three bytes and
can still become a valid scalar. An impossible prefix such as `ED A0` fails
immediately. At EOF an unfinished tail is an error at the first pending byte.
For complete inputs use `utf8_validate`.

## Scalar and position operations

For the remaining `result` functions, `err(1)` means invalid bounds,
out-of-range index or insufficient capacity. `err(2)` means an invalid
scalar, malformed encoding or a position inside a scalar. Use validation
first when the exact error location matters. Numeric arguments are `u64`.

| Call | Return value |
| --- | --- |
| `utf8_span(base, size)` | Boolean workspace bounds check |
| `utf8_width(scalar)` | Byte length 1–4, or 0 for an invalid scalar |
| `utf8_continuation(byte)` | True for bytes 128–191 |
| `utf8_encoded_byte(scalar, i)` | `ok(byte)` at index `i` of the scalar's encoding |
| `utf8_encode(base, capacity, scalar)` | `ok(bytes_written)`, leaves cells untouched on failure |
| `utf8_decode(base, size, offset)` | `ok(scalar)` for one sequence at the byte offset |
| `utf8_byte_offset(base, size, index)` | `ok(offset)` for a scalar position, including the end |
| `utf8_scalar_index(base, size, offset)` | `ok(index)` for a byte boundary, including the end |
| `utf8_at(base, size, index)` | `ok(scalar)` for the scalar at the given index |
| `utf8_prefix(base, size, budget)` | `ok(byte_count)` for the longest whole-scalar prefix within the byte budget |

The final five calls have pure string equivalents with `text: bytes`
replacing `base, size` and `_bytes` appended to the function name.
For example, `utf8_byte_offset_bytes("Aé雪🙂", 3)` yields `ok(6)`.
Decode checks one scalar. The other four check the entire input,
including any suffix after the desired position.

## Caret navigation

Validate the span once and keep its cells unchanged. The following
operations take constant time. All accept `(base, size, offset)`.

| Call | Behavior |
| --- | --- |
| `utf8_is_boundary` | True at a scalar start or the end position |
| `utf8_floor` | Returns the preceding or current boundary in `ok` |
| `utf8_previous` | Steps back from a boundary, stopping at zero |
| `utf8_next` | Steps forward from a boundary, stopping at the end |

## Verification

Run `./verify.sh` with Python 3. It compares all 1,112,064 scalar encodings
with Python's strict UTF-8 codec and decodes each scalar back to its original
value. It checks first-error offsets, chunk tails, position conversions,
navigation, short output buffers, oversized arguments and both examples.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the other
architecture through its user-mode emulator. With both seeds running,
the tests also compare each target's executable bytes across compilers.
