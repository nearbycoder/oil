# Streaming CSV and TSV in freestanding Oil

Read, convert and select columns from delimited data using only the
[self-hosted Oil compiler](../../README.md) and a Linux kernel. The parser
keeps one decoded record, so input can exceed the 32 MiB workspace. Field
spans preserve arbitrary bytes, including NUL and invalid UTF-8.

## Run the examples

Use Bash from the repository root. The compiler creates each executable
at a fresh path.

```bash
cd bootstrap/lib/csv
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
lib=(core.oil reader.oil writer.oil rows.oil stream.oil sink.oil)
"$oil" build "${lib[@]}" examples/io.oil examples/convert.oil -o "$d/convert"
"$oil" build "${lib[@]}" sniff.oil paged.oil examples/io.oil examples/detect.oil -o "$d/detect"
"$oil" build "${lib[@]}" builder.oil paged.oil examples/io.oil examples/number.oil -o "$d/number"
"$oil" build "${lib[@]}" columns.oil project.oil examples/io.oil examples/select.oil -o "$d/select"

printf 'name,qty\r\n"green,blue",3\r\n' | "$d/convert" csv tsv
printf 'name,qty\n"green,blue",3\n' | "$d/select" qty name
```

The first command writes two tab-separated columns. The second writes

```csv
qty,name
3,"green,blue"
```

* [convert](examples/convert.oil) takes positional arguments for input
  delimiter, output delimiter, line ending and quoting. Defaults are
  `csv csv lf minimal`. Both delimiters accept `csv`, `tsv` or one literal
  byte. Use `crlf` for CRLF endings and `all` to quote every field.
* [select](examples/select.oil) takes 1–4096 exact header names in output
  order. It writes a CSV header and the selected fields. Repeated requests
  repeat a field. A missing or ambiguous name, missing selected value in
  a short row or an empty input stream fails with status 2. Longer rows
  are valid.
* [detect](examples/detect.oil) samples up to 64 KiB of stdin to choose
  among comma, tab, pipe and semicolon. It skips a leading UTF-8 signature
  and converts the entire input to CSV. For example,
  `printf 'id;label\n7;"a,b"\n' | "$d/detect"` emits `id,label` and
  `7,"a,b"`. Detection requires two consistent nonblank records and
  rejects ambiguous samples. Use `convert` for a known delimiter.
* [number](examples/number.oil) adds a one-based `row_number` column.
  It skips an optional leading UTF-8 signature and requires a nonblank
  header with matching data widths. For example,
  `printf 'fruit,qty\napple,2\n' | "$d/number"` emits
  `fruit,qty,row_number` and `apple,2,1`. Including the added column,
  its limit is 4097 fields and 1 MiB plus 20 decoded bytes per row.
* All examples read stdin and write stdout. The converter, detector and
  selector accept up to 4096 fields and 1 MiB of decoded data per input
  or projected row. Parse errors flush prior complete rows and report a
  zero-based input byte on stderr. Detection errors report a code before
  writing any rows. Failure returns status 2. A failed OS write may leave
  a partial output record.

## Data rules

The delimiter is one byte other than double quote, CR or LF. A quoted
field must start with `"` and use `""` for embedded double quotes.
CR and LF inside quotes are preserved. Outside quotes CR, LF and CRLF
all end a row. CR delivers the row immediately and an optional LF is
consumed on the next input span. Whitespace is data, including leading
spaces. A quote in an unquoted field or text after a closing quote is
invalid. The default parser preserves any BOM. The library performs no
encoding conversion, comment handling or spreadsheet formula escaping.

Blank lines have zero fields. A row containing only `""` has one empty
field. A trailing delimiter adds an empty field. The final row may omit
its line ending. Empty input yields zero rows. Record widths can vary.

## Library

Pass sources before your caller in dependency order. All indices and
counts are `u64`. Workspace access needs `native`. Functions returning
`result` use `ok(n)` for success and `err(code)` for failure. Predicates
return `bool` and counters return `u64`.

### Allocation and ownership

[core.oil](core.oil) provides `csv_space(fields, bytes_limit)` and
`csv_page_space(capacity)`. Each returns the required **cell count**.
A reader occupies 16 header cells, one cell per permitted field and
enough cells to hold its packed byte limit. A stream or sink occupies
eight header cells and its packed page. Page capacity must be positive.

Handles are zero-based **cell indices** into caller-reserved contiguous
storage. Keep each allocation separate and unchanged, including its
padding, until its last use. Input, output and decoded field spans use
**packed byte offsets** in the same workspace. Byte 8 starts cell 1.
Validation checks spans and common aliasing errors. Callers must protect
the allocations against unrelated writes or fabricated handles. Internal
helpers share the bootstrap namespace. Use the interfaces described here.

### Feeding input pages

Load [reader.oil](reader.oil) after core.

1. Call `csv_init(reader, separator, fields, bytes_limit)`. It returns
   the allocated cell count. Reserve at least one field. Zero byte
   capacity accepts rows of empty fields.
2. Call `csv_feed(reader, start, size, final)`. It returns the number of
   bytes consumed from the packed span and stops after **one** complete
   row. Keep any remaining suffix for the next call.
3. If `csv_ready(reader)`, inspect the record before feeding again.
   `csv_fields(reader)` gives the width. `csv_start(reader, i)` and
   `csv_length(reader, i)` return the packed location and decoded size
   of zero-based column `i`. These spans belong to the reader. Use
   `packed_copy` for data that must survive the next call.
4. To finish, pass `true` for the last span and feed an empty final span
   until `csv_finished(reader)`. This can deliver one last record even
   when zero bytes were consumed by that call. Empty final input after
   EOF is idempotent. `csv_reset(reader)` starts a new stream with the
   same limits and returns its cell count.

Use `csv_init_bom(reader, separator, fields, bytes_limit)` in place of
`csv_init` to skip one leading UTF-8 signature (`EF BB BF`) before parsing,
including across page boundaries. A partial or mismatched prefix remains
data. This does not validate UTF-8. Input offsets include the signature,
so the first record starts at byte 3 when it was present. Signature-only
input has no records. Reset retains this option.

`csv_rows(reader)` counts complete records. `csv_row_offset(reader)`
reports the current record start. `csv_offset(reader)` is the next source
byte, the first rejected byte, or the EOF position for an unclosed
quote. Positions saturate at the maximum `u64`. On parse failure,
`csv_error_column(reader)` returns the zero-based active field and
`csv_error_field_offset(reader)` gives its opening input position.
A delimiter exceeding the field limit is rejected at the end of the
last permitted field. Parse failures persist until reset. A rejected
input span leaves an existing complete record intact.

To enforce a schema, call `csv_set_width(reader, width)` before the first
feed or while a row is ready. It returns the configured width. For example,
pass `csv_fields(reader)` after a nonempty header to require the same width
on all subsequent records. A positive width must fit the field limit.
Zero or a reset restores variable widths. Blank lines count as zero fields.
A short row fails at its terminator or EOF. A long row fails at the first
excess delimiter. Both errors preserve the last active field position,
exclude the rejected row from the row count and persist until reset.

For stdin, add [stream.oil](stream.oil). Immediately after initializing
the reader, call `csv_attach(stream, reader, capacity)` to reserve a page.
`csv_next(stream)` needs `native, stdin` and returns `ok(1)` with a ready
row or `ok(0)` at EOF. EOF and errors persist. The stream owns the
reader and may buffer bytes from later rows. Use one reader per input
stream. Avoid interleaving direct reads, manual feed calls or redirects.

### Detecting a delimiter

Load [sniff.oil](sniff.oil) after core, reader and stream. On a freshly
initialized reader, before setting a width, call
`csv_sniff(reader, start, size, final, candidates)` with a packed sample
and a NUL-free Oil `bytes` string of 1–255 legal separators. A success
returns the unique matching delimiter byte and configures the reader for
that delimiter. On failure the original delimiter remains selected. Both
outcomes leave the reader at offset zero. Feed the sample normally to
parse it. The sample and configured BOM mode are preserved.

The detector tries each candidate with the full parser. A match requires
at least two complete nonblank records of the same width, at least two
fields each and no conflicting complete record. Use `final = false` for a
prefix. An unfinished last record then contributes no width, though any
syntax error still rules out that candidate. Resource limits encountered
during a trial return errors 3 or 4. A sample cannot establish the format
of later input. Errors 15 and 16 allow callers to choose explicitly.

For stdin call `csv_sniff_stream(stream, candidates)` after `csv_attach`
and before `csv_next`. This can block until EOF or a full input page.
A full page is treated as a prefix. The stream keeps the sampled bytes,
so a caller can retry with fewer candidates or call `csv_next` without
losing input. A failed OS read makes the stream unusable.

### Creating or extending records

Load [builder.oil](builder.oil) after core and reader. Use a dedicated
initialized reader and call `csv_new_row(reader)` for an empty ready row.
This resets the reader and starts a single record with zero fields.
Alternatively extend a ready parsed or projected record in place. Input
width checks apply during parsing and ignore appended fields.

* `csv_add_packed(reader, start, size)` copies a packed span verbatim,
  including NUL. It can duplicate an existing field in the same record.
* `csv_add_text(reader, text)` copies a NUL-free Oil `bytes` value of at
  most 4096 bytes. For large strings prefer the linear packed operation.
* `csv_add_u64(reader, number)` writes the full unsigned decimal value.

Each add returns the new zero-based column index. A failed add leaves the
current record intact. Use the same reader accessors and writers as for
input rows. Finish a record before advancing or reusing the reader.

### Encoding and writing

[writer.oil](writer.oil) depends only on core. `csv_field_size(start,
size, separator, force)` returns the exact encoded byte length.
`csv_encode(start, size, separator, force, dest, capacity)` writes one
field into a separate packed span and returns the number of bytes used.
Use `force = true` to quote a field unconditionally. Minimal quoting
escapes a field containing a delimiter, double quote, LF or CR.

Add [rows.oil](rows.oil) after reader and writer. `csv_row_size(reader,
separator, crlf, force)` and `csv_encode_row(reader, separator, crlf,
force, dest, capacity)` measure and encode the current row including
the chosen line ending. `crlf` and `force` are booleans. An empty
singleton field is always quoted. Checked encoding leaves the destination
untouched on validation failure.

For buffered stdout, add [sink.oil](sink.oil). Call `csv_sink_init(sink,
separator, crlf, force, capacity)` with a page large enough for a whole
encoded record. A safe upper bound in bytes is twice the decoded byte
limit plus three times the field limit plus two. `csv_write(sink, reader)`
returns the encoded byte count and flushes earlier rows as needed.
Always call `csv_flush(sink)` at the end. Both calls need `native, stdout`.
After an OS write failure, subsequent calls return the error without
replaying a potentially written prefix.

For an output page smaller than a record, load [paged.oil](paged.oil)
after sink and use `csv_write_paged(sink, reader)`. It accepts any positive
page size and returns the encoded byte count, including the line ending.
Records that fit use the same path as `csv_write`. Oversized records can
flush multiple times, sending long spans directly from the reader. Even a
one-byte page works, though dense quotes on small pages need many writes.
Call `csv_flush` at the end. I/O errors remain sticky across both writers.

### Selecting fields

[columns.oil](columns.oil) and [project.oil](project.oil) each require
core and reader. While the header is ready, `csv_column(reader, name)`
looks up a NUL-free Oil `bytes` name of up to 4096 bytes. The equivalent
`csv_column_packed(reader, start, size)` accepts longer names and NUL.
Matching is exact, case-sensitive and includes empty names. Cache the
returned zero-based index before advancing.

`csv_project(source, columns, count, dest)` reads `count` indices from
consecutive **cells** starting at `columns` and gathers the selected
fields into a second initialized reader. It returns the total decoded
byte count. Output fields may repeat or appear in any order. Zero
indices produce a blank record. Invalid indices or excess size leave
the previous destination record intact.

### Binding a requested schema

Add [bind.oil](bind.oil) after columns to resolve many names at once.
Keep the source header and a row of requested names ready in two readers.
The latter can come from another CSV file or the row builder.

1. Reserve `csv_bind_space(csv_fields(header), csv_fields(names))` cells
   starting at `columns`. For a nonempty request this takes twice the sum
   of the two widths plus two cells. An empty request needs no storage.
2. Call `csv_bind(header, names, columns, capacity)`, with capacity in
   cells. The returned count is the width of the request. The first
   `count` cells contain indices in the requested order, including repeats.
   Keep them for `csv_project(source, columns, count, dest)` on each data
   row. Both readers and all remaining scratch cells are now reusable.
3. A missing or ambiguous requested name fails the call. Unrequested
   duplicates are harmless. The first `csv_fields(names)` output cells
   stay unchanged on failure. Scratch beyond them may be overwritten.

Binding indexes the decoded header once using a half-full hash table.
It compares full names on collisions, including long or binary names.
Linear probing can become quadratic with adversarial input.

### Error codes

| Code | Meaning |
| --- | --- |
| 1 | Invalid handle, span, configuration or conflicting storage |
| 2 | No matching row, field or parser state |
| 3 | Too many fields |
| 4 | Decoded record too large |
| 5 | Quote inside an unquoted field |
| 6 | Unexpected byte after a closing quote |
| 7 | EOF inside a quoted field |
| 8 | Insufficient encoding or binding capacity |
| 9 | Header name absent |
| 10 | Header name ambiguous |
| 11 | Literal name or field exceeds 4096 bytes |
| 12 | Projected field absent |
| 13 | Too few fields for configured width |
| 14 | Too many fields for configured width |
| 15 | No separator matched enough consistent nonblank records |
| 16 | Multiple distinct separators matched the sample |
| 256 + errno | Linux stream or sink I/O failure |

## Verification and profiling

Run [verify.sh](verify.sh) with Python 3 on Linux. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to include the other architecture.
The tests compare generated images across compiler hosts, exercise every
legal delimiter at each split of a binary record, and check byte-for-byte
output against Python's CSV module for 25 input and output delimiter
pairs. Other cases include one-byte pages, 33 MiB input, exact limits,
malformed quotes, failed writes to `/dev/full`, BOM and record width
errors, a 4096-field header reversal, full-range unsigned decimal output
and delimiter detection across a page split inside a quoted field.

To profile the converter from the example above, run
`python3 tests/speed.py --trials 31 "$d/convert"`. Supply a second binary
for a shuffled comparison. The [harness](tests/speed.py) checks the
output after each trial and reports median elapsed time and throughput.
It times local Oil CSV conversion only.
