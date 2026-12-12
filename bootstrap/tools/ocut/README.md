# ocut

Select bytes, characters or fields from files and standard input with
a freestanding Linux executable.
From the repository root, choose a new output path and run

```sh
mkdir -p out
bootstrap/tools/ocut/build.sh out/ocut linux-x64
printf '2026-02-11 sale\n' | out/ocut -b 1-10
printf '42,apple,green\n' | out/ocut -d, -f2
bootstrap/tools/ocut/verify.sh
```

Use `linux-arm64` to cross-compile. The build uses the host Oil seed,
the packed UTF-8 codec and this directory's two Oil sources.
Verification builds both targets, checks the ELF files and compares
the native output and status with GNU cut. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to run comparisons for the other
target too.

## Inputs

Choose one of `-b`, `-c`, `-f` and `-F`. Supply up to 131,072 file operands
subject to Linux argument limits. Omit the files or use `-` for standard
input. File operands are processed in order. A second `-` continues at
the current stdin position. Use `--` before filenames beginning with
a dash. Options can appear among the operands before `--`. An open
or read error reports the path on stderr and sets exit status 1 while
allowing later operands to run.

`-b N`, `-b N-M`, `-b -M` and `-b N-` accept one-based inclusive
positions through 18446744073709551614. The value can be attached.
Input is binary, with LF ending each record. A final nonempty record
without LF receives one at the end of each input. Empty input produces
no records.

The input may span any number of reads. Records are limited to 16 MiB
excluding the terminator. Larger records and invalid options fail with
status 1. Output from earlier reads may already have been written.

## Lists and complements

`-b` and `--bytes` take a list of up to 65,536 ranges. Separate them
with a comma, space or tab. Overlaps and duplicates emit each byte once
in input order. `--complement` selects the gaps in that union.
For example, `ocut --complement -b2-4,8-` keeps bytes 1 and 5 through 7.
The list is sorted once in O(n log n) time. Space usage depends on the
number of ranges, independently of their largest position.

## Characters

`-c LIST` or `--characters=LIST` selects Unicode scalar values in UTF-8
locales. Each malformed byte counts as one position and retains its
original value. Combining marks count separately. With `-b`, add `-n`
or `--no-partial` to include a whole character when its final byte is
selected. For instance, in `aΩb` the two bytes of Ω occupy positions
2 and 3. `-nb2` emits an empty record and `-nb3` emits Ω.

The first nonempty value among `LC_ALL`, `LC_CTYPE` and `LANG` determines
the mode. UTF-8 and UTF8 codeset suffixes are recognized case-insensitively
without consulting system locale files. All other modes use one byte per
character. GNU versions before multibyte support may treat `-c` as byte
selection in every locale. GNU cut 9.12 can also differ when multiple
`-n` ranges split the same scalar. Here each range rounds its endpoints
independently and the output separator joins the nonempty spans.

## Fields

`-f LIST` or `--fields=LIST` numbers fields from 1, using the same list
and complement rules. The delimiter defaults to tab. Set it with
`-d BYTE` or `--delimiter=BYTE`. An empty argument means NUL. Empty and
trailing fields count, and output fields are joined with one delimiter.
An undelimited record passes through unchanged unless `-s` or
`--only-delimited` suppresses it. Delimited records where no fields match
still produce a record terminator.

Use `-w` or `--whitespace-delimited` to treat each run of spaces and
tabs as one delimiter. Leading and trailing runs create empty fields.
`--whitespace-delimited=trimmed` removes these runs before selection and
the `-s` check. At EOF, an unterminated record of only blanks then
emits a terminator only if field 1 is selected and `-s` is off. UTF-8 mode
also recognizes the horizontal blanks of C.UTF-8, excluding nonbreaking
spaces. Line breaks under `-z` remain data.

`-wf LIST` joins fields with a tab by default. `-F LIST` also splits on
runs of blanks and joins with a space. An explicit `-d` or `-O` overrides
the corresponding `-F` default in either order. `-w` conflicts with `-d`.

Quoting, escaped delimiters, using the record terminator itself as a
field delimiter, long option abbreviations and `POSIXLY_CORRECT` option
ordering are outside this subset.

The same record rules apply when a complement selects no fields.
GNU cut 9.12 can differ on `--complement -f1-` with undelimited or
unterminated input and with `-s`. Tests specify the expected bytes
directly for that case.

## Binary input and output

`-z` or `--zero-terminated` changes the record separator to NUL. LF then
becomes ordinary data. Use `-O STRING` or `--output-delimiter=STRING`
to join selected fields or ranges. The argument is literal, up to
128 KiB subject to Linux argument limits. An empty argument produces a
single NUL. By default byte ranges concatenate without separators.

```sh
printf 'ab,cd,ef\0uv,wx,yz\0' | out/ocut -zd, -f1,3 -O:
printf 'abcdef\n' | out/ocut -b1-2,3,5- --output-delimiter=' / '
```

Overlapping byte ranges merge before joining. Adjacent ranges remain
distinct, so the second command prints `ab / c / ef`. Output is buffered
in 8 MiB chunks and flushed after each input block. Expanded output can
exceed the input record limit.

## Execution

For one byte range or one literal-delimited field in the first 64 positions,
the scanner uses packed 64-byte masks to locate record and field boundaries. A single
selected span cannot enlarge a terminated record, so a complete input
block of up to 7 MiB fits the output window with room for word stores.
Only the selected bytes and terminator are written. Larger blocks,
long fields and general range lists use bounded span copies.
