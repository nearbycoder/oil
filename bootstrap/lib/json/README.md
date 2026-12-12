# JSON in freestanding Oil

Use [the Linux seed](../../README.md) with these sources before your
caller. Only the compiler's built-in workspace is required. Library calls
on data need `native`. They do no I/O and reserve no global state.
For all operations, compile once in this order.

```text
strings.oil parse.oil navigation.oil values.oil quote.oil format.oil builder.oil
```

The sections below list smaller subsets. Only documented functions are
public. Internal helpers share the same namespace and assume checked inputs.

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
| 4 | Expected a value |
| 5 | Bad literal |
| 6 | Bad number |
| 7 | Expected an object key |
| 8 | Expected a colon |
| 9 | Expected a comma or matching close |
| 10 | Extra data after the root |
| 11 | Token limit reached |
| 12 | Depth limit reached |
| 13 | Invalid token ID |
| 14 | Wrong JSON kind for this operation |
| 15 | Missing name or out-of-range child index |
| 16 | Ambiguous name |
| 17 | Result has a nonzero fractional part at the requested scale |
| 18 | Magnitude exceeds the destination range |
| 19 | Negative nonzero value requested as unsigned |
| 20 | Invalid writer operation or incomplete result |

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

## Parse a document

Load [parse.oil](parse.oil) after strings. Reserve the **cell count**
returned by `json_space(tokens)` starting at cell index `doc`. The size is
10 + 6 × tokens, where tokens may range from 1 to 699,049 before accounting
for the separate input. One token represents each value, including each
container, and one more represents each object key.

`json_parse(doc, tokens, depth, start, size)` checks one complete packed
span, accepts outer JSON whitespace and returns the token count. It rejects
comments, BOMs, trailing commas and extra values. Numeric syntax is strict
and independent of machine range. Duplicate keys are retained. Depth
limits the simultaneous open arrays and objects, so zero permits only a
scalar. The parser is iterative and uses the tokens themselves as its stack.

Keep the document cells and input bytes unchanged while using the result.
A bounds or overlap error leaves any prior document intact. Other parse
errors invalidate the document. Only pass handles from your own allocations.
A successful parse numbers tokens in source order starting at 1 for the
root. The following accessors need `native`.

| Call | Return |
| --- | --- |
| `json_count(doc)` | Token count or 0 after a parse failure |
| `json_kind(doc, id)` | 0 invalid, 1 null, 2 false, 3 true, 4 number, 5 string, 6 array, 7 object, 8 key |
| `json_start(doc, id)` | `ok(absolute_packed_byte)` |
| `json_length(doc, id)` | `ok(byte_count)` |

Spans cover complete values, including string quotes and container
delimiters. The input limit is imposed by free workspace. Parsing is
linear in input size, with constant call depth.

## Navigate values

Add [navigation.oil](navigation.oil) after the parser. The calls below
return `result`. Iterators visit values in source order, skipping nested
subtrees in constant time. They return `ok(0)` at the end.

| Call | Successful payload |
| --- | --- |
| `json_parent(doc, id)` | Enclosing container ID, or 0 for the root |
| `json_children(doc, id)` | Array length or object member count |
| `json_first(doc, id)` | First value ID, or 0 for an empty container |
| `json_next(doc, id)` | Next sibling value ID, or 0 |
| `json_key(doc, id)` | Key ID belonging to an object member value |
| `json_child(doc, id, index)` | Value ID at a zero-based index, linear in that index |
| `json_member(doc, id, name)` | Unique member value ID by Oil `bytes` name |
| `json_member_packed(doc, id, start, size)` | Same for a packed name, including NUL |
| `json_decode(doc, id, dest, capacity)` | UTF-8 byte count written for a string or key |

Name lookup scans all immediate keys and compares decoded UTF-8 bytes
exactly, without allocating a decoded copy. It rejects multiple matching
keys, even if escape spelling differs. Oil names are limited to 4096 bytes
because indexed `byte_or` can make comparison quadratic. Use packed names
for linear comparison or longer strings. Invalid UTF-8 cannot match a key.

### Select object fields from stdin

Run [the example](examples/select.oil) from this directory on Linux.

```sh
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
"$oil" build strings.oil parse.oil navigation.oil examples/select.oil -o "$d/select"
printf '%s' '{"user":{"roles":["reader","author"]}}' | "$d/select" user roles
```

The example prints `["reader","author"]` followed by a newline. Each argument
names one object member. With no arguments it prints the complete root value.
It accepts up to 1 MiB, 65,536 tokens and 256 nested containers. Invalid
input, failed selection or I/O errors produce a diagnostic and exit 2.

## Read exact scalar values

Add [values.oil](values.oil) after the parser. Navigation is optional.

* `json_bool(doc, id)` returns `ok(0)` for false or `ok(1)` for true.
* `json_uint(doc, id)` accepts an exact integer in 0..9223372036854775807,
  the available payload of a bootstrap result. Negative zero becomes zero.
* `json_scaled(doc, id, scale, out)` multiplies the value by 10 to the
  power `scale` (0..19). It stores the exact unsigned magnitude, up to
  18446744073709551615, in the single **cell** at index `out`. It returns
  `ok(1)` for a minus sign, including negative zero, or `ok(0)` otherwise.
  The cell must be disjoint from the document and input. Errors leave it
  unchanged. At scale 2, `-91.20` gives sign 1 and magnitude 9120.

Both number readers handle exponent notation and trailing zeroes. Neither
rounds or uses binary floating point. An inexact conversion takes precedence
over overflow. The unsigned reader checks the full magnitude range before
the sign, then applies the 63-bit limit of `json_uint`. Original token spans remain
available for larger values and applications requiring other rounding rules.

## Quote and format

Add [quote.oil](quote.oil) after strings to encode a packed UTF-8 span as
a JSON string. `json_quote_size(start, size)` validates the entire span
and returns its encoded byte count. `json_quote(start, size, dest,
capacity)` includes both quotes and returns the number of bytes written.
It uses short escapes where available and lowercase hexadecimal escapes
for other controls. Non-ASCII characters retain their UTF-8 bytes. NUL
becomes `\u0000`. Malformed UTF-8 produces code 3 at the sequence start.

Load [format.oil](format.oil) after strings, parse and quote for output
of any parsed token. `json_format_size(doc, id, indent)` measures it and
`json_format(doc, id, indent, dest, capacity)` writes it. Both return
the byte count. Zero indentation removes insignificant whitespace.
Values 1..8 select that many spaces per level with LF line breaks. Neither
form adds a final newline. Keys, numbers and string spellings are copied
exactly, including duplicate keys and escape choices. This preserves the
input's representation and does no key sorting or canonicalization.

These operations check output capacity and overlap before writing.
The formatter rejects output larger than the workspace with code 2,
including at measurement time.

## Build a response

Use `strings.oil quote.oil builder.oil` to construct a compact document.
Reserve `json_writer_space(depth)` **cells** (6 + depth) at `writer`, plus a
separate packed output span. `json_writer_init(writer, depth, dest, capacity)`
returns the reserved cell count. Depth 0 permits a scalar only. Reinitialize
the writer to discard the previous result and start a new one.

All operations return `result`. On success they report the total bytes used
so far. Check every operation. A rejected call leaves the state and output
unchanged, so you can supply a different value. Pass the destination to
I/O only after `json_writer_done(writer)` has returned `ok(size)`. It checks
that exactly one complete root has been written. There is no implicit
flush, terminator or trailing newline.

| Call | Operation |
| --- | --- |
| `json_open_object(writer)`, `json_open_array(writer)` | Begin a container |
| `json_end(writer)` | Close the innermost container |
| `json_write_key(writer, text)` | Write a key from an Oil `bytes` string |
| `json_write_string(writer, text)` | Write a string from Oil `bytes` |
| `json_write_key_packed(writer, start, size)` | Write a packed UTF-8 key |
| `json_write_string_packed(writer, start, size)` | Write a packed UTF-8 string |
| `json_write_null(writer)`, `json_write_bool(writer, value)` | Write null or a `bool` |
| `json_write_uint(writer, n)` | Write a full-range unsigned integer |
| `json_write_scaled(writer, negative, magnitude, scale)` | Write a `bool` sign and unsigned magnitude with 0..19 decimal places |

The writer supplies commas and colons. Object members require alternating
keys and values. Key uniqueness belongs to the caller. Both key and string
calls check UTF-8 and escape controls. Oil strings have a 4096-byte limit
and can cost quadratic time. Packed strings support NUL and need separate
storage from both writer allocations. Fixed-scale output preserves all
requested decimal places and a negative sign on zero.

Try [the argument writer](examples/arguments.oil) using the shell variables
from the selection example. It accepts up to 1 MiB of encoded output and
exits 2 on errors.

```sh
"$oil" build strings.oil quote.oil builder.oil examples/arguments.oil -o "$d/arguments"
"$d/arguments" one 'two words'
```

It prints `{"count":2,"items":["one","two words"]}` and a newline.

## Verification

Run `bootstrap/lib/json/verify.sh` from the repository root with Python 3
on Linux. It builds both Linux targets and runs the host binaries. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute emulator
path to execute the other target as well. With both seeds runnable, the
suite compares the integrated executable for each target across compilers.

* String and formatting checks compare output with Python's JSON library,
  round-trip controls and check Unicode rejection and exact offsets.
* Parser tests exercise token and depth budgets, grammar errors, document
  reuse, workspace edges and a 1 MiB input.
* Navigation covers nested iteration, escaped and ambiguous names, NUL
  keys and the selection example.
* Number tests compare integer and fixed-scale operations with Python
  Decimal, covering full-width boundaries, all supported output scales
  and 4096-digit exponents.
* Writer tests check capacity failures, recovery after invalid operations,
  the argument example and parsing a response derived from input values.
