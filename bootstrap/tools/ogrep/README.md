# Freestanding ogrep

Search an input stream or one file for a literal byte string. The Linux
x64 and ARM64 seeds build this version directly from Oil. It runs without
a C host, an external search executable or a shared library.

From this directory, on Linux x64, run

```sh
../../seeds/oil-linux-x64 build options.oil search.oil main.oil -o ./ogrep
printf 'one\nOil and oil\n' | ./ogrep -Fino --column oil
./ogrep -Fc 'fn ' search.oil
./ogrep --help
```

Use `oil-linux-arm64` on Linux ARM64. Output paths must be new. For a
cross-build, add `--target linux-arm64` or `--target linux-x64` after
the output path.

## Interface

`ogrep [OPTIONS] [--] LITERAL [FILE|-]` uses fixed strings by default.
Supply the pattern positionally or with `-e`. Combine short options or
use the corresponding long names, e.g. `-m2` or `--max-count=2`.
The default input is stdin. Matching lines preserve their original bytes,
including the spelling used by a case-insensitive match. The exit status
is 0 for selection, 1 for no selection, and 2 for invalid options,
unsupported inputs, limit violations or I/O errors.

| Controls | Effect |
| --- | --- |
| `-F`, `-e PATTERN`, `--` | Literal selection, explicit pattern, end options |
| `-i`, `-s`, `-S` | ASCII insensitive, sensitive, or smart case |
| `-w`, `-x`, `-v` | ASCII word, whole record, or inverted selection |
| `-n`, `-N`, `-b`, `--column` | Show or hide line numbers, byte offsets and byte columns |
| `-o`, `--trim`, `--passthru` | Non-overlapping hits, trim leading whitespace, or include nonmatching records |
| `-m N`, `-q` | Stop after N selected records or report only a status |
| `-A N`, `-B N`, `-C N` | Show N lines after, before or on both sides of each match |
| `--no-context-separator` | Omit the separator between disjoint groups |
| `--stop-on-nonmatch` | Stop at the first gap after a run of selected records |
| `-c`, `--count-matches`, `--include-zero` | Count records or hits, optionally displaying zero |
| `-H`, `-I`, `-0`, `-l`, `--files-without-match` | Label, hide label, separate with NUL, list matching or nonmatching input |
| `-a`, `--crlf`, `--null-data` | Treat binary input as text, recognize CRLF, or use NUL-delimited records |

The packed scanner checks case-sensitive, unanchored literals of 1–32
bytes. It locates candidate bytes or adjacent pairs and compares up to
four masked words. When candidates are frequent it switches to checking
64 starting positions at once. Subtracting the hit mask from the
delimiter mask marks each matching record once, including records with
multiple hits. A pending match and up to 31 bytes of unfinished input
carry across reads. The general matcher uses a Knuth–Morris–Pratt
failure table and a record index.

Count-only reads use up to 128 KiB. Simple line output reads up to
64 KiB, batches complete selected rows with their line numbers and
offsets, and flushes before reading again. The general reader uses
4 KiB blocks. It retains unfinished records and pending before-context
when it compacts the input window. Empty patterns, short reads, UTF-8
BOMs, final records without a newline and binary offsets have separate
test cases.

Plain line counting, quiet mode and listing support unbounded record lengths
when the literal is nonempty, case-sensitive and unanchored. For example,
`-Fc needle` and `-Fvc needle` never need to save a full record. The `-o`
and `--count-matches` count modes use the general reader, as does a
finite match limit combined with after-context.

An explicit `-A` or `-B` overrides `-C` for that direction, regardless of
argument order. Overlapping groups share their output rows. The history
ring holds up to 4,096 before-context records. During compaction their
contents plus the unfinished row must fit within 4,124,672 bytes. Longer
inputs work as long as each retained window fits. A finite `-m` still
allows hits in its last after-context window, without extending it again.
Some inverted combinations of `-m`, `-B` and `--stop-on-nonmatch` can
differ from ripgrep near that limit.

The literal limit is 8,192 bytes. The general reader supports records of at
most 4,000,000 bytes, excluding the LF or NUL terminator. Earlier output
may already have been written when a later record exceeds the bound.
There is no overall file-size limit. Option and literal setup uses the
seed's byte access by index and can be expensive on long arguments.
Word and case rules are ASCII. There is no transcoding, regex engine,
directory traversal or multi-file search. The timing of binary notices
and the first inverted run with `--stop-on-nonmatch` can differ from
ripgrep when blocks split differently. Use `-a` for
byte-preserving output or `--null-data` to split at NUL.

## Verification

Run `./verify.sh` with Bash, Python 3 and ripgrep installed. Both targets
are built and checked as ELF files. On Linux x64 set `QEMU_AARCH64` to
a user-mode emulator to run the ARM64 compiler and executable, and compare
both compilers' builds byte for byte. On ARM64 use `QEMU_X86_64`.

The test compares exact stdout and statuses with `rg --no-config -F`.
Diagnostic wording differs. Set `RG` to select a reference binary and
`OGREP_MIXED=2500` to extend the seeded combinations. The target is
ripgrep 16. For older releases the mixed cases avoid changed behavior
for NUL-delimited line anchors and inverted passthru at the match limit.
This implementation is separate from the [hosted CLI](../../../tools/ogrep)
measured in the published benchmarks.
