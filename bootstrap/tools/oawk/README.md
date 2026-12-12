# Freestanding oawk

This AWK interpreter builds directly with a [native Oil seed](../../README.md).
The Linux executable needs only the kernel. It covers a subset of the
[general oawk CLI](../../../tools/oawk/main.oil) in pure Oil.

From the repository root with Bash on Linux x64, choose a new output filename.

```sh
./bootstrap/seeds/oil-linux-x64 build --must-use --strict-borrows \
  bootstrap/tools/oawk/{number,regex,records,engine,main}.oil -o ./oawk
printf 'art,blue,2\nink,green,3' | ./oawk -F, -v OFS=: print NR 2 1
printf 'a\t3\taction\nb\t7\n' | ./oawk -F '\t' print 1 2
```

On Linux ARM64 substitute `oil-linux-arm64`. On Apple silicon use
[`oil-macos-arm64`](../../targets/macos/README.md) with the same flags and sources.

## Records and fields

`print` accepts up to 64 selectors, including duplicates, in output order.
A field number starts at 1, optionally prefixed with `$`. Missing fields
print empty. Use 0 or omit selectors for the whole original record. `NR`
is the global record number, `FNR` restarts for each file, `NF` counts
fields, and `$NF` selects the last one. Select `FILENAME` for the active
input path, `ARGIND` for its one-based position (zero with no operands),
and `RT` for the normalized terminator or an empty string on an unterminated row.

The long forms of `-F` and `-v` are `--field-separator` and `--assign`.
Use `=` or a separate argument for the value. The command always uses
byte semantics and accepts `-b` or `--characters-as-bytes`.

Input defaults to stdin. To process multiple files, append `-- FILE ...`
after the selectors, for example `./oawk -F, sum 2 -- a.txt b.txt`.
With a quoted AWK program, append the paths directly after the program.
Use `-` anywhere among the filenames to read stdin. Processing a named
file preserves the original stdin position. Only the first `-` reads input.
Later occurrences still run file hooks. Input boundaries end unterminated
records. Totals carry across files. Use `-v NAME=VALUE` to set
a variable before `BEGIN`. Bare assignments in the file list apply at
their position, even between the last record and `END`. Prefix filenames
containing an equals sign with `./` to avoid assignment syntax.

The default field separator collapses spaces and tabs and ignores leading
and trailing whitespace. With a custom record separator, newlines inside
a record also separate fields in this mode. Use `-F,`, `-F ','` or
`-v FS=,` for a literal delimiter. Empty fields are retained. An empty
record always has zero fields. `-F ''` selects individual bytes.
A longer FS uses the [byte regex matcher](regex.oil), so `-F '(,|;|:)+'` splits on
runs of commas, semicolons and colons. Empty regex matches are skipped.

Assign `FPAT` to match fields instead of delimiters. For example,
`-v 'FPAT=[0-9]+'` selects digit runs. A pattern such as `[^,]*` retains
empty fields. Assigning `FS` switches back to delimiter mode. Changes apply
to the next record or a new assignment to `$0`. Inspect the active mode
with `PROCINFO["FS"]`. The default two-argument `split` still uses `FS`,
while `patsplit` defaults to `FPAT`. For record splitting, `FPAT` uses
the `IGNORECASE` value in effect when the pattern was assigned.
The byte matcher accepts up to 4,096
pattern bytes subject to its [regex limits](regex/README.md).

For fixed-width data, use `-v 'FIELDWIDTHS=3 1:5 *'` to read three
bytes, skip one byte, read five and take the remainder. A short final
field ends at the record boundary. Without a final `*`, extra bytes
remain in `$0` only. An empty layout selects zero fields. Layouts accept
up to 4,096 space- or tab-separated entries with positive 32-bit unsigned
widths and optional positive skips. The last assignment to `FIELDWIDTHS`,
`FPAT` or `FS` sets the mode. CSV mode takes precedence over all three.

`-v` also accepts `RS` (record separator), `OFS` (output field separator)
and `ORS` (output record separator). Their defaults are LF, space and LF.
Output separators support strings up to 256 bytes, including empty
strings. All four separators accept `\a`, `\b`, `\t`, `\n`, `\v`, `\f`, `\r`,
`\\`, octal escapes like `\0` and hex escapes like `\x2c`.
A final record requires no terminator.

Use `-v RS=` to read paragraphs. Blank lines delimit records, leading blank
lines are skipped and a single trailing newline is removed. An internal
newline also separates fields with a one-byte FS. Paragraph terminators
are bounded at 384 KiB.

With a longer RS, the byte regex matcher finds each nonempty terminator.
For example, `-v 'RS=\r?\n'` accepts both LF and CRLF. Partial matches are
retained between reads. A script can switch between byte, paragraph and
regex separators at record boundaries. The limit is 64 KiB per regex terminator
and up to 1,130,496 bytes of unresolved data including the record and lookahead.
Patterns accepting an empty string skip zero-length matches without dropping
text. GNU awk 5.4.1 can duplicate delimiters in this case.

Use `-k` or `--csv` for comma-delimited CSV. Quoted fields can include
commas, doubled quotes and embedded newlines. CRLF becomes LF, including
within quoted fields. The original record retains its quoting for `$0`.
This mode overrides FS and RS. Output still uses OFS and ORS.

Input can include embedded NULs. The reader accepts short pipe reads
and emits complete records before EOF. For projections of numbered
fields, the reader scans packed blocks of up to 64 KiB when all four
separators are single bytes and FS differs from RS. With a literal FS,
the scanner locates the field and record separators for all complete
rows in a 64-byte window together. It checks any filter before locating
the output fields. Longer records and whitespace splitting use a
row-by-row scan that stops looking for fields after the highest
selection. Output is batched in a 4 MiB buffer and flushed before the
next read.

Other projections use `read_cells` to read 4 KiB blocks and treat fields
as spans, copying incomplete records into a reusable buffer. Whole records
with unchanged separators are written in batches directly from the page.
The limit is 1,048,576
bytes per record excluding the separator. A selector can address at most
1,048,577 fields. Larger records or invalid arguments stop with
status 2 and a one-based diagnostic on stderr. Earlier records may
already have been printed. A syntax error stops the parser before input
processing with status 1, or status 2 if writing the diagnostic fails.

## Column totals

`sum` takes the same selectors as `print`, with at least one required.
Each column has an independent total. An empty input yields zeroes.

```sh
printf 'ink,2,4.25\npen,3,-1.50\n' | ./oawk -F, sum 2 3
# 5 2.75
```

Leading whitespace, signs, decimal fractions and an optional exponent are
accepted. Only the numeric prefix participates. Missing fields and text
without a numeric prefix contribute zero. Signed infinities and NaNs
trigger a diagnostic.

Totals use exact decimal arithmetic. Each significand, aligned operand
and running magnitude must fit 0 through 9,223,372,036,854,775,807.
An exponent has magnitude at most 18 and the scale after applying the
exponent can be at most 18 decimal places. Overflow or excess precision
stops the command with status 2 and a record number. No totals are
printed on a numeric failure.

Integral totals print exactly. Other totals use six significant digits,
rounding decimal ties to even. This can differ from GNU awk near rounding
boundaries, on cancellation and for integers beyond binary64 precision.

For a single numbered total with distinct one-byte FS and RS, the reader
uses `packed_read` for blocks up to 64 KiB. A mask marks separators across
64 bytes at a time. This lets the scanner locate several rows at once and
skip unrequested fields. The unfinished row carries over to the next
block. The record limit applies even to unselected bytes.

With the default FS, the scanner marks field starts where a space, tab,
newline or record boundary is followed by text. Runs of whitespace can
cross a mask boundary without creating empty fields.

With a literal FS, the first column starts at a known position. The scanner
checks up to eight digits in parallel and stops at the field or record separator.
For later columns, it counts delimiters within each row and skips rows
that lack the requested field. The scanner converts up to 16 unsigned
digits using two machine words. It also reads short signed decimals
and numeric prefixes directly from the input block. Longer values and
leading whitespace use the multi-column parser. All paths check for
overflow and retain exact decimal totals.

## AWK program syntax

The command parses each script before processing input. Use a quoted
program directly, `-e PROGRAM` (`--source`) or `-f PATH` (`--file`). Fragments
are joined in order, with a newline between them. Sources must contain
no NULs. Input files follow the options directly. Use `-f -` to supply
the script through stdin with separate data files, or `-E PATH`
(`--exec`) to treat every following argument as a filename.

```sh
printf 'a,b,c\n' | ./oawk -F, '{print NR, $3, $1, NF}'
printf 'ink,blue,12\npen,red,30' | ./oawk -F, '$3 >= 20 {print $2, $1}'
printf 'a,b,12\nx,y,30' | ./oawk -F, '{ s += $3 } END { print s }'
```

The [script engine](engine.oil) evaluates rules, conditions, loops, associative
arrays, field edits, arithmetic and string concatenation. It runs `BEGIN`,
`BEGINFILE`, per-record actions, `ENDFILE` and `END` in order. Use `next`,
`nextfile` or `exit` to end processing a record, a file or the input stream.
The input list uses `ARGC` and `ARGV`, including updates made in `BEGIN`.

Script operations include `printf`, string functions, regex matching
and substitution, and functions for numeric conversion and arithmetic.
The CLI uses byte offsets. User-defined functions, general redirection,
subprocesses and locale-sensitive Unicode processing are outside this subset.

Both `printf` and `sprintf` accept numbered arguments. For example,
`printf "%2$s %1$*3$.2f", amount, label, width` prints the label first and
uses the third argument as the width for the amount. Numbered conversions
can reuse an argument and evaluate it once. When using them, number every
conversion and every dynamic width or precision, as in `%3$*1$.*2$f`.

A script is limited to 4,096 bytes. Programs consisting of a selector
projection or a single lowercase variable sum followed by `END { print s }`
or `END { print s+0 }` use the optimized paths described above. A bare
uninitialized total prints empty on empty input. The general interpreter
uses [software binary64 arithmetic](number/README.md), so rounding can differ
between paths. Expression evaluation has separate storage bounds of 530,000
persistent cells for variables and arrays, and 400,000 scratch cells shared
by transient values. Scripts can exhaust either pool while processing a
record within the input size limit.

The packed projection scanner also handles a single rule that compares
a numbered field with a numeric literal and prints up to 64 numbered
fields. Either operand can come first. All six comparisons work, including
with signed and fractional literals. Output order, duplicates and original
field spellings are preserved. A field containing one to eight decimal
digits can be compared directly. Other fields go through the interpreter's
binary64 and string comparison rules. For example, `003` compares as a
number and `3kg` compares as text.

Use `$3+0`, `0+$3`, `$3-0` or `+$3` to force a numeric comparison.
In these forms `3kg` compares as 3, and a missing field or a field
without a numeric prefix compares as zero. Printing `$3` still preserves
the original bytes.

```sh
printf 'ink,blue,12kg\npen,red,3kg\n' | ./oawk -F, '$3+0 >= 10 {print $1,$3}'
# ink 12kg
```

This path requires distinct single-byte FS and RS and single-byte OFS and
ORS. The default whitespace splitting is supported. CSV mode, extra rules
or actions, other computed expressions, file-list assignments and non-separator
variable options keep the general interpreter.

For example, group a column total by another field with an associative array.

```sh
printf 'east,7\nwest,3\neast,2\n' | ./oawk -F, '{s[$1]+=$2} END {print s["east"],s["west"]}'
```

Use nested arrays to keep a separate set of keys for each group. For
example, total orders by region and item, then print each region's items
in alphabetical order.

```sh
printf 'west apple 2\neast plum 5\nwest apple 3\n' | ./oawk '
  { orders[$1][$2] += $3 }
  END {
    PROCINFO["sorted_in"] = "@ind_str_asc"
    for (region in orders)
      for (item in orders[region])
        print region, item, orders[region][item]
  }'
```

Each bracket pair selects one level. A comma inside brackets still
joins keys with `SUBSEP`. Use `item in orders[region]` to test membership,
`length(orders[region])` to count items and `delete orders[region]` to
remove the whole group. Subarrays can also hold the results of `split`,
`patsplit`, `match`, `asort` and `asorti`. Sorting nested values with
`asort` makes independent copies within the same workspace limits.

Two more examples process quoted CSV and a regex-delimited stream.

```sh
printf 'id,amount\n"a,b",42\nc,9\n' | ./oawk --csv 'NR>1 {printf "%s = %d\n",$1,$2}'
printf 'one---two--end' | ./oawk -v 'RS=--+' '{print NR, $0, length(RT)}'
```

## Verification

Run `bootstrap/tools/oawk/verify.sh` on Linux with a CSV-capable GNU awk,
Python 3, readelf and Bash. It enables `--must-use` and `--strict-borrows`
for the CLI, record edits, generated programs, number formatting and the
regex matcher.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to check both targets and
compare cross-compiled images with the other seed's output. The tests
compare stdout and status in the C locale, including generated records,
empty and missing fields, binary data, size boundaries and diagnostics.
