# UTF-8 for freestanding Oil

Start with [codec.oil](codec.oil), [validate.oil](validate.oil) and
[index.oil](index.oil) in that order before the caller. Add the optional
modules below for Unicode 18, editor positions and binary processing.
Production code requires only the [self-hosted compiler](../../README.md).
All scratch space belongs to the caller. Cell operations need `native`.
Operations on Oil `bytes` and individual scalar values are pure.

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
  end is valid. Positions are zero-based and relative to the span except
  for the absolute offsets in [incremental decoding](#incremental-decoding).
* A `bytes` argument is an Oil string and cannot contain NUL. Use cell
  spans for binary input and long text. A single `byte_or` on the bootstrap
  string representation walks from the beginning each time. A full string
  scan may take quadratic time. A full cell scan takes linear time.
* A scalar is a code point from U+0000 to U+10FFFF excluding surrogates.
  Combining marks, variation selectors and joiners count individually.
  The optional grapheme module groups scalars for caret movement.
  Normalization, bidirectional layout and shaping are outside this library.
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

With `utf8_complete_prefix`, retain the last `size - consumed` bytes and put
them at the front of the next chunk. A non-empty tail is at most three bytes and
can still become a valid scalar. An impossible prefix such as `ED A0` fails
immediately. At EOF an unfinished tail is an error at the first pending byte.
For complete inputs use `utf8_validate`.

## Incremental decoding

Build [stream.oil](stream.oil) after `codec.oil buffers.oil`. Keep one
`Utf8Stream` per connection or window. Start at a scalar boundary with
`utf8_stream_start(origin)`, using zero for a new stream or the absolute
byte offset of a region in a larger document. Pass the returned state to
each call. Reuse the input cells immediately, even halfway through a
scalar. Empty chunks leave the state unchanged.

| Call | Successful result |
| --- | --- |
| `utf8_stream_step(s, byte)` | `ok(next)` for one event byte, including a byte from `packed_get` |
| `utf8_stream_validate(s, base, size)` | `ok(next)` after validating a cell span without writing output |
| `utf8_stream_decode(s, base, size, out, capacity)` | `ok(next)` after writing all newly completed scalars |
| `utf8_stream_finish(s)` | `ok(count)` at a scalar boundary, otherwise a truncation error |

The seven-word state holds at most three pending bytes. `offset` is the
absolute position of the next byte, `pending` is the unfinished byte count,
and `count` is the number of completed scalars since the start. After one
successful **step**, `next.pending == 0` means `next.scalar` is ready,
including U+0000. Its lead was at `s.offset - s.pending`. Start, step and
finish are pure. Call finish explicitly at EOF. It checks a snapshot and
can be repeated. Use the returned records unchanged.

Decode writes pairs of cells in input order, **absolute lead offset then
scalar value**. The number of new pairs is the returned `count` minus the
incoming `s.count`, including on error. Reserve a disjoint output span of
`capacity` **cells**. Two cells per input byte guarantee one pass. With
less space the decoder first measures the exact requirement. Both spans
must fit in the 4,194,304-cell workspace. No scratch space is needed.

Errors carry `Utf8StreamError(kind, offset, count)`. Stop on the first
text error. The scalar output up to that point is independent of chunking.

| Kind | Meaning |
| --- | --- |
| `UTF8_STREAM_MALFORMED` | The prefix is already impossible, including a cell above 255. Decode emits the valid prefix. The offset identifies the bad sequence's lead. |
| `UTF8_STREAM_TRUNCATED` | Finish found an incomplete scalar. The offset identifies its lead. |
| `UTF8_STREAM_BOUNDS` | Invalid span, overlap or insufficient output space |
| `UTF8_STREAM_OVERFLOW` | The entire chunk would advance the absolute position beyond `u64` |
| `UTF8_STREAM_STATE` | Inconsistent counters or pending bytes |

The last three errors leave output untouched and report the incoming
offset and count. Bounds and capacity checks take precedence over text
errors. A stream can consume up to `2^64 - 1 - origin` bytes.

The [replay example](examples/chunks.oil) takes one binary file per chunk,
up to 4,096 bytes each. Split a four-byte scalar across files and end with
NUL using the shell variables from [Try it](#try-it).

```sh
"$oil" build codec.oil buffers.oil stream.oil examples/chunks.oil -o "$d/chunks"
printf 'A\360\237' > "$d/first"
printf '\231\202\000' > "$d/second"
"$d/chunks" "$d/first" "$d/second"
```

This prints `0 65`, `1 128578` and `5 0` on separate lines. Passing only
the first file prints `0 65` and reports `truncated UTF-8 at byte 1` on stderr.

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

## Optional modules

The table gives the compile order after `codec.oil validate.oil index.oil`.
Include each source at most once. The standalone classifiers and simple
folds can also be compiled alone. Only the calls documented here form the
public API. Helpers may assume already validated inputs.

| Task | Additional sources in order |
| --- | --- |
| [Incremental decoding](#incremental-decoding) | `buffers.oil stream.oil` |
| Scalar classification | `unicode/classify.oil` |
| Technical predicates and identifiers | `unicode/technical.oil identifier.oil` |
| Category tags and aliases | `alias.oil unicode/category_names.oil unicode/category.oil` |
| Script tags and aliases | `alias.oil unicode/script_names.oil unicode/script.oil` |
| Script extensions | Script tags, then `unicode/extensions.oil` |
| Named query lookup | See [property search](#named-property-search) for compile order |
| Trim and word selection | `unicode/classify.oil ranges.oil word.oil` |
| Grapheme counting | `unicode/grapheme_data.oil grapheme.oil` |
| Caret maps or editing | Grapheme counting, then `caret.oil` or `edit.oil` |
| Simple case fold | `unicode/fold_data.oil` |
| Full case fold | `unicode/fold_data.oil unicode/full_data.oil casefold.oil` |
| Folded text or equality | Full case fold, then `transform.oil` or `compare.oil` |
| UTF-16 positions | `utf16.oil positions.oil` |
| Indexed document positions | UTF-16 positions, then `unicode/classify.oil ranges.oil lines.oil` |
| UTF-16 transcoding | `utf16.oil buffers.oil transcode.oil` |
| Caseless substring search | Full case fold, then `unicode/classify.oil ranges.oil buffers.oil search.oil` |
| Grapheme edit distance | Grapheme counting, then `caret.oil buffers.oil pair.oil distance.oil` |
| Grapheme change spans | Grapheme counting, then `caret.oil buffers.oil pair.oil delta.oil` |
| Batch replacement | Grapheme counting, then `buffers.oil batch.oil` |
| Packed UTF-8 | `packed.oil packed_scan.oil` |
| Lossy recovery | `repair.oil` |

### Whole-grapheme clipping

The [label example](examples/label.oil) trims whitespace before fitting
whole graphemes into a 16-byte field. It accepts up to 4,096 input bytes.
With the variables from the first example, run

```sh
"$oil" build codec.oil validate.oil unicode/classify.oil ranges.oil \
    unicode/grapheme_data.oil grapheme.oil caret.oil examples/label.oil -o "$d/label"
"$d/label" '  家族👨‍👩‍👦  '
```

```text
3 clusters, 24 bytes, showing 6 bytes
家族
```

The family emoji occupies 18 bytes as a single extended grapheme cluster.
Clipping preserves it as a unit. Display width requires a separate renderer.

* `utf8_grapheme_count(base, size)` returns `ok(count)` or the same
  first-error offset and invalid-span sentinel as `utf8_validate`.
* For streaming, pass each scalar into `utf8_grapheme_step(state, scalar)`
  starting with state zero. Pass the new `ok(state)` to
  `utf8_grapheme_start(state)` to test for a break **before** this scalar.
  Carry that same state across chunks. The end is always a boundary.
* `utf8_grapheme_map(base, size, out, capacity)` writes each cluster's byte
  offset followed by the final size, returning `ok(count)`. Reserve at least
  `count + 1` cells disjoint from the input. Failure leaves all cells intact.
  Keep the map and text unchanged between queries.

Pass `out, count` as the first two arguments for these queries. Indices
include the end. Reverse lookups use at most 22 probes.

| Final argument | Successful result |
| --- | --- |
| `utf8_map_byte(out, count, index)` | Byte offset of the given cluster |
| `utf8_map_index(out, count, offset)` | Exact cluster index, or `err(2)` inside a cluster |
| `utf8_map_floor(out, count, budget)` | Number of clusters fitting in the byte budget |
| `utf8_map_prefix(out, count, budget)` | Their combined byte length |
| `utf8_map_next(out, count, offset)` | Next byte boundary from an exact boundary, clamped at the end |
| `utf8_map_previous(out, count, offset)` | Previous boundary, clamped at zero |

### Editing and protocol positions

* `utf8_grapheme_boundary(base, size, offset)` returns `ok(1)` at a
  grapheme boundary or `ok(0)` elsewhere in well-formed input.
* `utf8_splice(base, size, capacity, first, last, source, length)` replaces
  the half-open byte range `[first, last)` and returns the new byte size.
  The two endpoints must be grapheme boundaries. Use equal endpoints to
  insert or zero length to delete. The replacement must be valid UTF-8
  and disjoint from the whole destination capacity. Failure changes
  nothing. Rebuild caret maps after edits since neighboring clusters may
  join. The bytes after the new end are unspecified.
* `utf8_utf16_width(scalar)` returns 1 or 2 code units, or 0 for an invalid
  scalar. `utf8_utf16_index(base, size, offset)` converts a byte offset to
  a UTF-16 unit index. `utf8_utf16_offset(base, size, units)` reverses it.
* `utf8_position(base, size, offset)` returns an opaque `ok(position)`.
  Read its zero-based line and UTF-16 column with
  `utf8_position_line(position)` and `utf8_position_column(position)`.
  `utf8_document_offset(base, size, line, column)` reverses it. Lines end
  at CR, LF or CRLF. A position splitting CRLF, a UTF-8 sequence or a
  surrogate pair gives `err(2)`. Each conversion checks the whole document.

#### Applying a batch of edits

Store four cells per edit in a table, in this order.

| Cell | Meaning |
| --- | --- |
| 0 | First byte offset in the original text |
| 1 | Exclusive end byte offset in the original text |
| 2 | Replacement source cell address |
| 3 | Replacement length in bytes |

`utf8_batch_size(base, size, table, count)` validates a batch and returns
the required byte count. `utf8_batch_into(base, size, table, count, out,
capacity)` validates and writes the complete result, returning its byte
count. Both require ordered, non-overlapping ranges at original grapheme
boundaries and valid UTF-8 throughout. Equal endpoints insert. Empty
replacements delete. Multiple insertions at one offset keep table order.
With no edits, the result is a copy of the input.

For example, given `abc` at cells 0–2, put the following two records
at cells 16–23 to swap the first and last letters.

```text
0 1 2 1
2 3 0 1
```

`utf8_batch_into(0, 3, 16, 2, 32, 3)` returns `ok(3)` and writes `cba`.
Replacement sources may overlap each other or the original. Keep the
table and destination capacity disjoint from one another and all texts.
Faulty spans, ordering, overlap, insufficient capacity or a result over
4,194,304 bytes give `err(1)`. Bad UTF-8 or split clusters give `err(2)`.
No failure modifies any cells. The algorithm uses constant additional
space and linear work in original bytes, edit count and replacement bytes.
Edited neighbors may form new clusters. Rebuild maps on the output.

#### Repeated document lookups

Call `utf8_line_map(base, size, table, capacity)` once after a document
change. It validates the full input and returns `ok(lines)`. Allow one cell
per line, disjoint from the text. Empty input has one line. A trailing
line break creates an empty final line. On failure the table is unchanged.
Keep the table and input intact for all subsequent queries.

* `utf8_line_range(table, lines, line)` returns the line's half-open byte
  range excluding CR, LF or CRLF. Read it with `utf8_range_start` and
  `utf8_range_end`.
* `utf8_indexed_position(base, size, table, lines, offset)` returns the
  same opaque position as `utf8_position`, using at most 22 line probes
  and scanning just the selected line.
* `utf8_indexed_offset(base, size, table, lines, line, column)` looks up
  the selected line directly, then converts its UTF-16 column to a byte
  offset in the document. Both conversions reject split scalar values,
  surrogate pairs and CRLF interiors as above.

For example, with `A\r\n🙂` in cells 10–16, `utf8_line_map(10, 7, 20, 2)`
returns `ok(2)`. Then `utf8_indexed_offset(10, 7, 20, 2, 1, 2)` returns
`ok(7)`. Column 1 on the same line returns `err(2)`.

#### UTF-16 wire formats

Use one cell per **byte**, including on the UTF-16 side. Pass `big` as
`true` for big-endian or `false` for little-endian. U+FEFF is ordinary
content. These functions neither detect byte order nor add a BOM.

| Call | Successful payload |
| --- | --- |
| `utf8_to_utf16_size(base, size)` | Required UTF-16 bytes |
| `utf8_to_utf16(base, size, out, capacity, big)` | UTF-16 bytes written |
| `utf8_from_utf16_size(base, size, big)` | Required UTF-8 bytes |
| `utf8_from_utf16(base, size, out, capacity, big)` | UTF-8 bytes written |

For example, `utf8_to_utf16(0, 4, 4, 4, false)` on `🙂` writes
`3D D8 42 DE`. Odd UTF-16 lengths, unpaired surrogates, non-byte cells
and malformed UTF-8 give `err(2)`. Invalid or overlapping spans and
short destinations give `err(1)`. Both writers preflight before writing.
Output can require twice the UTF-8 size or 1.5 times the UTF-16 size.
The pure `utf8_disjoint(a, n, b, m)` from `buffers.oil` checks that two
spans are in bounds and share no cells. Empty spans never overlap.

### Searching, comparing and trimming

The pure predicates `utf8_is_letter`, `utf8_is_mark`, `utf8_is_decimal`, `utf8_is_greek`,
`utf8_is_whitespace`, `utf8_is_uppercase`, `utf8_is_lowercase`,
`utf8_is_alphabetic` and `utf8_is_word` take a scalar and return a boolean.
Their [Unicode definitions and input files](unicode/README.md) are pinned.

* `utf8_trim(base, size)` returns an opaque byte range excluding leading
  and trailing Unicode White_Space. An all-whitespace input gives the empty
  range at the end.
* `utf8_word_at(base, size, offset)` returns the contiguous regex word
  containing the scalar at this byte offset. At a non-word scalar or the
  end it gives an empty range at the requested position. Both range APIs
  check the whole input. Use `utf8_range_start(span)` and
  `utf8_range_end(span)` on the successful payload for relative half-open
  byte bounds.
* Validate the span once before calling `utf8_regex_boundary(base, size,
  offset)` repeatedly. It checks neighboring scalars and returns `ok(1)`
  when the word predicate changes, otherwise `ok(0)`. Outside the string
  counts as non-word. These regex rules split apostrophes and do not
  implement natural-language word segmentation.
* `utf8_simple_fold(c)` maps to a single scalar, leaving unmapped values
  unchanged. `utf8_fold_count(c)` gives the full default fold length
  in scalars, 1–3, or 0 for invalid input. `utf8_fold_at(c, index)`
  returns one scalar of that full fold.
* `utf8_fold_size(base, size)` gives the folded byte count.
  `utf8_fold_into(base, size, out, capacity)` writes the complete folded
  text into a disjoint destination and returns its byte count. Failure
  leaves the destination untouched.
* `utf8_caseless_equal(left, n, right, m)` compares two fully validated cell
  spans without allocating folded text. It returns `ok(1)` for equality
  and `ok(0)` otherwise. Full default folding equates `Straße` with
  `STRASSE`. No locale tailoring or normalization is applied.

#### Caseless substring search

Use `utf8_pattern_cells(needle, size)` to budget the compiled pattern.
`utf8_compile_pattern(needle, size, table, capacity)` validates the
needle and writes a disjoint table, returning `ok(length)` in **folded
scalars**. A nonempty pattern uses `2 * length + 2` cells. An empty
pattern uses zero. Failure leaves all cells untouched. The original
needle may be discarded after compilation.

Pass the returned length and the same table to
`utf8_caseless_find(base, size, table, length)`. Keep the table disjoint
from the input and unchanged between calls. Searches reuse its scratch
cells, so concurrent callers need separate tables. The result is the
first half-open source byte range or `err(3)` for no match. An empty
needle matches at byte zero. Even an early hit requires valid UTF-8
through the end of the text.

For example, to find `SS` in `Straße`, put the needle at cell 0 and
the text at cell 10. The following returns the byte range [4, 6).

```oil
fn first_hit() -> result needs { native } {
    match utf8_compile_pattern(0, 2, 32, 6) {
        ok(length) { utf8_caseless_find(10, 7, 32, length) }
        err(code) { err(code) }
    }
}
```

Only whole source scalars match. A single `S` never matches half of
`ß`. Matches may split a grapheme. The search uses full default case
folding without normalization or locale tailoring. A KMP prefix table
and a ring of original offsets keep work linear in the folded input
and pattern lengths, including for repetitive text.

#### One replacement between document versions

`utf8_grapheme_delta(a, n, b, m, work, capacity)` compares an old text
and its new version. Reserve `A + B + 2` disjoint scratch cells for A and
B clusters, or use the byte counts as upper bounds. Both texts are
validated before any writes. Read the opaque result's unchanged byte
lengths with `p = utf8_delta_prefix(delta)` and
`s = utf8_delta_suffix(delta)`. The algorithm keeps the longest identical
grapheme prefix and then the longest remaining identical grapheme suffix.
This yields one contiguous change even when several edits occurred.
Identical inputs give `p = n` and `s = 0`.

Replace old bytes `[p, n - s)` with new bytes `[p, m - s)`. For example,
changing `ab` to `áb` replaces the whole first cluster. The combining
mark alone would begin inside a cluster in the new text. To apply the
change with `edit.oil`, use a destination capacity `room` disjoint from
the new version and large enough for both versions.

```oil
fn replay(a: u64, n: u64, room: u64, b: u64, m: u64, delta: u64) -> result needs { native } {
    let p = utf8_delta_prefix(delta);
    let s = utf8_delta_suffix(delta);
    let length = wrap_sub(wrap_sub(m, s), p);
    utf8_splice(a, n, room, p, wrap_sub(n, s), wrap_add(b, p), length)
}
```

`utf8_delta_offset(delta, n, m, offset, right)` translates an old byte
offset. Positions before and after the replacement keep their distance
from the corresponding document edge. Inside the replaced span, including
both endpoints, `right = true` selects the end of the new span and
`false` its start. The pure helper checks numeric bounds only. For caret
positions, pass an existing grapheme boundary.

#### Bounded edit distance

`utf8_grapheme_distance(a, n, b, m, limit, work, capacity)` computes
Levenshtein distance on extended grapheme clusters. Insertions, deletions
and substitutions each cost one. Comparison uses exact bytes. For example,
replacing `👩🏽‍💻` with `🇯🇵` costs one, as does replacing decomposed
`é` with `é`. The return is `ok(distance)` through the inclusive cutoff
and `ok(limit + 1)` above it. A limit of `max(n, m)` always gives the
exact distance.

Both inputs are validated. They may overlap each other. Use disjoint
scratch of `A + B + min(A, B) + 3` cells for inputs with A and B clusters.
Byte counts are safe upper bounds. Zero scratch suffices when a text is
empty or the length difference in clusters exceeds the cutoff. On failure
scratch stays intact. Two caret maps and a single score row let each row
visit at most `2 * limit + 1` cluster pairs. Individual pair comparisons
can scan an entire cluster. Exact distance can still take quadratic time.

### Named property search

The [search example](examples/find.oil) prints one zero-based byte offset
per matching scalar. The file must fit in 4 MiB. It accepts NULs, checks
the full file before printing, and exits 0 on matches, 1 on no matches or
2 on invalid usage, a file error or malformed text. Try it with the
variables from the first example.

```sh
"$oil" build codec.oil validate.oil unicode/classify.oil alias.oil \
    unicode/category_names.oil unicode/script_names.oil unicode/technical.oil \
    unicode/category.oil unicode/script.oil unicode/extensions.oil \
    unicode/query_names.oil property.oil examples/find.oil -o "$d/find"
printf 'Aπ雪アー' > "$d/text"
"$d/find" scx Kana "$d/text"
```

```text
6
9
```

`Script_Extensions=Kana` includes both the Katakana letter and the prolonged
sound mark. `Script=Kana` would match only the letter, at byte 6.

Compile a reusable predicate with `utf8_property(name, value)` using Oil
`bytes` arguments. On `ok(query)`, call `utf8_property_matches(c, query)`
for each decoded scalar. Queries are opaque and local to this library
version. `err(1)` means an unsupported property name and `err(2)` an
unknown value. A single argument can contain at most 128 bytes. The
parser ignores ASCII case differences, spaces, tabs, line breaks,
form feeds, vertical tabs, hyphens and underscores. Parsing is bounded
and checks the complete spelling even after a hash match.

| Name | Accepted values |
| --- | --- |
| `gc` or `General_Category` | [Category aliases](unicode/category.aliases), including `L`, `LC`, `Lu` and `Mark` |
| `sc` or `Script` | [Script aliases](unicode/script.aliases) such as `Grek` or `Greek` |
| `scx` or `Script_Extensions` | The same aliases tested against the complete script set |
| Supported binary property | `Y`, `Yes`, `T`, `True`, `N`, `No`, `F`, `False` |
| Empty name | Infers a category, a primary script or a positive binary property, in that order |

The 13 supported binary properties are Alphabetic, Uppercase, Lowercase,
White_Space, XID_Start, XID_Continue, Default_Ignorable_Code_Point, Math,
Pattern_Syntax, Pattern_White_Space, Join_Control, Emoji and
Extended_Pictographic. Other Unicode properties are outside this query API.

For smaller binaries, include only the category or script source and its
matching names file after `alias.oil`. `utf8_category_id(name)` and
`utf8_script_id(name)` return the ASCII short tag packed in a `u64`,
high byte first, or zero for unknown input. `utf8_general_category(c)`
and `utf8_script(c)` return the corresponding two- or four-letter tag
for a code point, or zero above U+10FFFF. The surrogate range has
category Cs. Use `utf8_category_matches(c, tag)`,
`utf8_script_matches(c, tag)` or `utf8_script_extension_matches(c, tag)`
to test a tag. The extension predicate also needs `unicode/extensions.oil`.

### Identifier checks

`utf8_xid_prefix(base, size)` returns the byte length of the longest prefix
matching `XID_Start XID_Continue*`, including zero when no identifier starts
there. `utf8_xid_identifier(base, size)` returns `ok(1)` for a complete
nonempty match or `ok(0)` for other well-formed input. Both check the entire
span. A leading underscore requires a separate language rule. These helpers
apply no normalization, mixed-script restrictions or language-specific
keyword checks.

### Packed bytes and recovery

`utf8_packed_span`, `utf8_packed_decode`, `utf8_packed_encode` and
`utf8_packed_validate` take the same arguments as their ordinary versions.
All addresses and lengths are **packed byte units** in the 33,554,432-byte
workspace. Cell 1 starts at packed byte 8. Both views share storage.
Packed validation reports `err(33554433)` for invalid bounds. It skips
eight ASCII bytes per full word when possible and reports the first
malformed sequence's exact byte offset.

For intentionally lossy recovery of ordinary cell spans,
`utf8_repair_size(base, size)` predicts the output size and
`utf8_repair_into(base, size, out, capacity)` fills a disjoint buffer.
Both return byte counts. Each maximal malformed subpart becomes one U+FFFD.
For example, `E2 82 41` becomes `�A`, while `C0 80` becomes `��`.
An input cell above 255 is still an error. Insufficient space, invalid
bounds, overlap and out-of-byte cells leave the destination unchanged.

## Verification

Run `./verify.sh` with Python 3.9 or newer. It compares all 1,112,064 scalar
encodings with Python's strict UTF-8 codec and decodes each scalar back
to its original value. It checks first errors and replacement on 109,761
inputs, editor positions, buffer boundaries, examples and the combined
library. It also checks every Unicode table over all 1,114,112 code point
slots, all 179 script tags at the 741 explicit extension code points,
and all 853 [grapheme test cases](unicode/README.md).

Run `python3 -B tests/stream.py` for just the streaming checks. These
compare every two-chunk split of 109,775 inputs and byte-at-a-time events
with Python's strict decoding of each prefix. They check scalar values,
absolute offsets, counts, error timing, finish, buffer reuse, insufficient
space, overlapping spans and arithmetic at the end of the `u64` range.

`./verify.sh` also runs the optional text operations against Python's strict
UTF-16 codecs, full-fold substring comparisons, line/column tables, a
full-matrix distance oracle and edit replay. To run a subset from this
directory, pass one or more names to `python3 -B tests/operations.py`.
Available names are `lines`, `transcode`, `search`, `distance`, `delta` and
`batch`.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the other
architecture through its user-mode emulator. With both seeds running,
the tests compare each target's executable bytes across compilers.

Optionally run `UTF8_RG="$(command -v rg)" ./verify.sh` for 68 property
comparisons with ripgrep on a shared mixed-script fixture. The search
example follows the full pinned Unicode categories and scripts. It accepts
`gc=Cs`, `sc=Unknown` and `scx=Zzzz`, which ripgrep 16.0.0 rejects. These
three cases have separate Oil tests. Well-formed UTF-8 can never match
a surrogate.

Run `python3 tests/benchmark.py` for a native validation microbenchmark.
Pass `--baseline path/to/earlier/validate.oil` for an interleaved comparison
using the same codec and seed. The JSON contains raw wall times and medians
for seven timed runs after one warmup per input and version. Each sample
includes process startup, one roughly 4 MiB file read, four checked scans
and count output. Use the same host and inspect the raw sample spread before
interpreting differences. This measures the validator in isolation from
search, traversal and tool startup costs beyond this test driver.
